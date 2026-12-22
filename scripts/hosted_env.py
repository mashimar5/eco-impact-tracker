"""Fill in .env for a hosted Postgres (such as Neon) that Retool's cloud can reach.

Takes the owner connection string from .env: ADMIN_DATABASE_URL if it is set, otherwise the
DATABASE_URL_UNPOOLED or DATABASE_URL that `neon deploy` / `neon env pull` writes there. Then:
  - generates strong passwords for the three service roles and both API keys, replacing the
    local defaults from .env.example (values already changed from those defaults are kept);
  - derives PLM_DATABASE_URL and ERP_DATABASE_URL for the service roles from the admin URL,
    switching a Neon pooled host (ep-...-pooler) to its direct host, since the setup scripts and
    the tracker's advisory locks want a direct connection.

Run `make db` afterwards to create the roles with these passwords. Prints variable names only,
never their values. Run with `make env-hosted`.
"""

from __future__ import annotations

import secrets
import sys
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict, make_conninfo

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"
EXAMPLE = ROOT / ".env.example"

GENERATED = ["ECO_PLM_PASSWORD", "ECO_TRACKER_PASSWORD", "ECO_RETOOL_PASSWORD", "PLM_API_KEY", "TRACKER_API_KEY"]
ORDER = ["ADMIN_DATABASE_URL", "PLM_DATABASE_URL", "PLM_API_KEY", "ERP_DATABASE_URL", "PLM_API_URL",
         "TRACKER_API_KEY", "ECO_PLM_PASSWORD", "ECO_TRACKER_PASSWORD", "ECO_RETOOL_PASSWORD"]


def read_env(path: Path) -> dict[str, str]:
    values = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]      # Make would treat the quotes as part of the value
                values[key.strip()] = value
    return values


def direct_host(url: str) -> str:
    host = conninfo_to_dict(url).get("host") or ""
    return make_conninfo(url, host=host.replace("-pooler.", ".", 1)) if "-pooler." in host else url


def main() -> None:
    defaults = read_env(EXAMPLE)
    env = read_env(ENV)
    admin = env.get("ADMIN_DATABASE_URL", "")
    if not admin or admin == defaults.get("ADMIN_DATABASE_URL"):
        admin = env.get("DATABASE_URL_UNPOOLED") or env.get("DATABASE_URL") or ""
    if not admin:
        sys.exit("No hosted connection string in .env. Run `neon env pull`, or set ADMIN_DATABASE_URL.")

    changed = []
    admin = direct_host(admin)
    if admin != env.get("ADMIN_DATABASE_URL"):
        env["ADMIN_DATABASE_URL"] = admin
        changed.append("ADMIN_DATABASE_URL")
    for key in GENERATED:
        if env.get(key) in (None, "", defaults.get(key)):
            env[key] = secrets.token_urlsafe(24)
            changed.append(key)
    for key, db, role in (("PLM_DATABASE_URL", "plm", "ECO_PLM_PASSWORD"),
                          ("ERP_DATABASE_URL", "erp", "ECO_TRACKER_PASSWORD")):
        user = "eco_plm" if db == "plm" else "eco_tracker"
        url = make_conninfo(admin, dbname=db, user=user, password=env[role])
        if env.get(key) != url:
            env[key] = url
            changed.append(key)
    env.setdefault("PLM_API_URL", defaults.get("PLM_API_URL", "http://localhost:8001"))

    lines = ["# Hosted settings, written by scripts/hosted_env.py. Secrets: never commit this file.",
             "# Tests never use ADMIN_DATABASE_URL unless it points at this machine; set",
             "# TEST_ADMIN_DATABASE_URL to a local Postgres to run them."]
    lines += [f"{key}={env[key]}" for key in ORDER if key in env]
    lines += [f"{key}={value}" for key, value in env.items() if key not in ORDER]
    ENV.write_text("\n".join(lines) + "\n")
    ENV.chmod(0o600)
    print("Updated .env: " + (", ".join(changed) if changed else "nothing to change"))


if __name__ == "__main__":
    main()
