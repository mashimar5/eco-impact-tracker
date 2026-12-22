"""Create the plm and erp databases, the three service roles, and apply every schema file.

Destructive: drops and recreates both databases. ADMIN_DATABASE_URL must be able to create
databases and roles: a local superuser, or a hosted Postgres's owner role (Neon's neondb_owner).
The admin role ends up owning every table, which the setup scripts rely on. Run with `make db`.
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parent.parent
PLM_SQL = sorted((ROOT / "db" / "plm").glob("*.sql"))
ERP_SQL = sorted((ROOT / "db" / "erp").glob("*.sql"))

# role -> (environment variable with its password, local-dev default matching .env.example)
ROLES = {
    "eco_plm": ("ECO_PLM_PASSWORD", "plm-dev-password"),
    "eco_tracker": ("ECO_TRACKER_PASSWORD", "tracker-dev-password"),
    "eco_retool": ("ECO_RETOOL_PASSWORD", "retool-dev-password"),
}


def db_url(admin_url: str, dbname: str) -> str:
    """The admin connection string pointed at another database."""
    return make_conninfo(admin_url, dbname=dbname)


@contextmanager
def triggers_disabled(conn: psycopg.Connection, *tables: str) -> Iterator[None]:
    """Run a block with the tables' own triggers switched off, for setup scripts only.

    Needs table ownership, not superuser, so it works on hosted Postgres. ALTER TABLE is
    transactional: the triggers are back on before commit, and no other session sees them off.
    """
    names = [sql.Identifier(*table.split(".")) for table in tables]
    with conn.transaction():
        for name in names:
            conn.execute(sql.SQL("ALTER TABLE {} DISABLE TRIGGER USER").format(name))
        yield
        for name in names:
            conn.execute(sql.SQL("ALTER TABLE {} ENABLE TRIGGER USER").format(name))


def ensure_roles(admin_url: str, passwords: dict[str, str]) -> None:
    with psycopg.connect(admin_url, autocommit=True) as conn:
        for role, password in passwords.items():
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            verb = "ALTER" if exists else "CREATE"
            # Role names are fixed identifiers; the password is a literal, which DDL cannot bind.
            conn.execute(
                sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
                    sql.SQL(verb), sql.Identifier(role), sql.Literal(password)
                )
            )


def recreate_database(admin_url: str, dbname: str) -> None:
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(dbname)))
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))


def apply_files(url: str, files: list[Path]) -> None:
    with psycopg.connect(url, autocommit=True) as conn:
        for path in files:
            conn.execute(path.read_text())


def bootstrap(admin_url: str, plm_db: str, erp_db: str, passwords: dict[str, str]) -> None:
    ensure_roles(admin_url, passwords)
    recreate_database(admin_url, plm_db)
    recreate_database(admin_url, erp_db)
    apply_files(db_url(admin_url, plm_db), PLM_SQL)
    apply_files(db_url(admin_url, erp_db), ERP_SQL)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plm-db", default="plm")
    parser.add_argument("--erp-db", default="erp")
    args = parser.parse_args()

    admin_url = os.environ["ADMIN_DATABASE_URL"]
    passwords = {role: os.environ.get(var, default) for role, (var, default) in ROLES.items()}
    bootstrap(admin_url, args.plm_db, args.erp_db, passwords)
    print(f"Created databases {args.plm_db} and {args.erp_db}; roles {', '.join(ROLES)}")


if __name__ == "__main__":
    main()
