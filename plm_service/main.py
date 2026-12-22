"""PLM service: a small REST API standing in for a PLM system (Arena, Windchill, Teamcenter).

It serves parts, BOMs, where-used and ECOs from its own database. It shares no code and no
database with the tracker; the tracker sees PLM only through this API.

Run with:  uvicorn plm_service.main:app --port 8001
"""

from __future__ import annotations

import os
import secrets
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Security
from fastapi.security import APIKeyHeader
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

# ---------------------------------------------------------------------------------------------
# Plumbing
# ---------------------------------------------------------------------------------------------

pool: ConnectionPool | None = None


def configure(database_url: str, api_key: str | None) -> None:
    """Point the service at a database. Called at startup, and by tests."""
    global pool, _api_key
    if pool is not None:
        pool.close()
    # check: hosted Postgres drops idle connections when it goes to sleep; replace dead ones on checkout
    pool = ConnectionPool(database_url, min_size=1, max_size=5, kwargs={"row_factory": dict_row},
                          check=ConnectionPool.check_connection, open=True)
    _api_key = api_key


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global pool
    owned = pool is None          # tests configure the pool themselves and keep ownership of it
    if owned:
        configure(os.environ["PLM_DATABASE_URL"], os.environ.get("PLM_API_KEY"))
    yield
    if owned and pool is not None:
        pool.close()
        pool = None


_api_key: str | None = None
_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_key(key: str | None = Security(_key_header)) -> None:
    if _api_key and not (key and secrets.compare_digest(key, _api_key)):
        raise HTTPException(401, "Missing or invalid X-API-Key")


def fetch_all(query: str, params: dict | tuple = ()) -> list[dict]:
    assert pool is not None
    with pool.connection() as conn:
        return conn.execute(query, params).fetchall()


def fetch_one(query: str, params: dict | tuple = ()) -> dict | None:
    rows = fetch_all(query, params)
    return rows[0] if rows else None


app = FastAPI(
    title="PLM Service",
    description="Stand-in PLM system: parts, BOMs, where-used and engineering change orders.",
    version="1.0",
    lifespan=lifespan,
)
Auth = Annotated[None, Depends(require_key)]

# ---------------------------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------------------------

EcoStatus = Literal["draft", "in_review", "released", "closed", "cancelled"]


class Part(BaseModel):
    part_number: str
    description: str
    current_revision: str
    lifecycle_state: str
    unit_cost: float


class BomLine(BaseModel):
    child_part: str
    description: str
    child_revision: str
    quantity: float


class Bom(BaseModel):
    part_number: str
    revision: str
    lines: list[BomLine]


class WhereUsedAssembly(BaseModel):
    part_number: str
    revision: str
    description: str
    level: int
    qty_per: float
    """Total quantity of the queried part in one of this assembly, summed over every path."""
    is_top_level: bool
    paths: list[str]


class WhereUsed(BaseModel):
    part_number: str
    max_depth: int
    assemblies: list[WhereUsedAssembly]


class AffectedItem(BaseModel):
    part_number: str
    description: str
    from_revision: str
    to_revision: str
    change_type: str
    current_revision: str
    unit_cost: float


class Eco(BaseModel):
    eco_number: str
    title: str
    status: EcoStatus
    originator: str
    created_date: date
    released_date: date | None
    effectivity_type: Literal["date", "serial"]
    effectivity_value: str
    description: str


class EcoDetail(Eco):
    affected_items: list[AffectedItem]


# ---------------------------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------------------------


@app.get("/health")
def health() -> dict:
    fetch_one("SELECT 1 AS ok")
    return {"status": "ok"}


@app.get("/parts", response_model=list[Part])
def list_parts(_: Auth, q: str | None = None, lifecycle_state: str | None = None) -> list[dict]:
    return fetch_all(
        """SELECT * FROM parts
           WHERE (%(q)s::text IS NULL OR part_number ILIKE '%%' || %(q)s || '%%'
                                      OR description ILIKE '%%' || %(q)s || '%%')
             AND (%(state)s::text IS NULL OR lifecycle_state = %(state)s)
           ORDER BY part_number""",
        {"q": q, "state": lifecycle_state},
    )


@app.get("/parts/{part_number}", response_model=Part)
def get_part(_: Auth, part_number: str) -> dict:
    part = fetch_one("SELECT * FROM parts WHERE part_number = %s", (part_number,))
    if part is None:
        raise HTTPException(404, f"Part {part_number} not found")
    return part


@app.get("/parts/{part_number}/bom", response_model=Bom)
def get_bom(_: Auth, part_number: str, revision: str | None = None) -> dict:
    """Single-level BOM. Defaults to the part's current revision."""
    part = get_part(None, part_number)
    rev = revision or part["current_revision"]
    lines = fetch_all(
        """SELECT b.child_part, c.description, c.current_revision AS child_revision, b.quantity
           FROM bom_lines b JOIN parts c ON c.part_number = b.child_part
           WHERE b.parent_part = %s AND b.parent_revision = %s
           ORDER BY b.child_part""",
        (part_number, rev),
    )
    return {"part_number": part_number, "revision": rev, "lines": lines}


# Walks up the BOM from a part to every assembly that consumes it, directly or through
# subassemblies. Only each parent's current revision counts: superseded revisions keep their
# BOM lines for history, but nothing is built to them. qty_per is extended (multiplied) along
# each path, then summed per assembly, so an assembly that contains the part through two
# subassemblies reports the total.
WHERE_USED_SQL = """
WITH RECURSIVE where_used AS (
    SELECT b.parent_part,
           b.parent_revision,
           1                                AS level,
           b.quantity::numeric              AS qty_per,
           ARRAY[b.child_part, b.parent_part] AS path
    FROM bom_lines b
    JOIN parts p ON p.part_number = b.parent_part
                AND p.current_revision = b.parent_revision
    WHERE b.child_part = %(part)s

    UNION ALL

    SELECT b.parent_part,
           b.parent_revision,
           w.level + 1,
           w.qty_per * b.quantity,
           w.path || b.parent_part
    FROM where_used w
    JOIN bom_lines b ON b.child_part = w.parent_part
    JOIN parts p ON p.part_number = b.parent_part
                AND p.current_revision = b.parent_revision
    WHERE w.level < %(max_depth)s
      AND NOT b.parent_part = ANY (w.path)          -- cycle guard
)
SELECT w.parent_part                                            AS part_number,
       w.parent_revision                                        AS revision,
       p.description,
       min(w.level)                                             AS level,
       sum(w.qty_per)                                           AS qty_per,
       NOT EXISTS (
           SELECT 1 FROM bom_lines up
           JOIN parts pp ON pp.part_number = up.parent_part
                        AND pp.current_revision = up.parent_revision
           WHERE up.child_part = w.parent_part
       )                                                        AS is_top_level,
       array_agg(array_to_string(w.path, ' > ') ORDER BY w.level, w.path) AS paths
FROM where_used w
JOIN parts p ON p.part_number = w.parent_part
GROUP BY w.parent_part, w.parent_revision, p.description
ORDER BY level, part_number
"""


@app.get("/parts/{part_number}/where-used", response_model=WhereUsed)
def where_used(_: Auth, part_number: str, max_depth: int = Query(10, ge=1, le=25)) -> dict:
    get_part(None, part_number)
    rows = fetch_all(WHERE_USED_SQL, {"part": part_number, "max_depth": max_depth})
    return {"part_number": part_number, "max_depth": max_depth, "assemblies": rows}


@app.get("/ecos", response_model=list[Eco])
def list_ecos(_: Auth, status: Annotated[list[EcoStatus] | None, Query()] = None) -> list[dict]:
    """All ECOs, optionally filtered: /ecos?status=draft&status=released"""
    return fetch_all(
        "SELECT * FROM ecos WHERE %(s)s::text[] IS NULL OR status = ANY (%(s)s) ORDER BY eco_number",
        {"s": status},
    )


def _affected_items(eco_number: str) -> list[dict]:
    return fetch_all(
        """SELECT a.part_number, p.description, a.from_revision, a.to_revision, a.change_type,
                  p.current_revision, p.unit_cost
           FROM eco_affected_items a JOIN parts p USING (part_number)
           WHERE a.eco_number = %s ORDER BY a.part_number""",
        (eco_number,),
    )


@app.get("/ecos/{eco_number}", response_model=EcoDetail)
def get_eco(_: Auth, eco_number: str) -> dict:
    eco = fetch_one("SELECT * FROM ecos WHERE eco_number = %s", (eco_number,))
    if eco is None:
        raise HTTPException(404, f"ECO {eco_number} not found")
    return {**eco, "affected_items": _affected_items(eco_number)}


@app.get("/ecos/{eco_number}/affected-items", response_model=list[AffectedItem])
def get_affected_items(_: Auth, eco_number: str) -> list[dict]:
    if fetch_one("SELECT 1 FROM ecos WHERE eco_number = %s", (eco_number,)) is None:
        raise HTTPException(404, f"ECO {eco_number} not found")
    return _affected_items(eco_number)
