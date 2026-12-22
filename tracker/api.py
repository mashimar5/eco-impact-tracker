"""Tracker service: the endpoints Retool calls for anything that needs both systems.

Reads and dispositions do not come through here. Retool reads the app.v_* views and writes
through app.apply_disposition() directly. This service exists for the work that needs PLM and
ERP together: recomputing impacts.

Run with:  uvicorn tracker.api:app --port 8000
"""

from __future__ import annotations

import os
import secrets
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import APIKeyHeader
from psycopg_pool import ConnectionPool

from tracker.engine import recompute
from tracker.nightly import mark_digest_sent, run_nightly
from tracker.plm_client import PLMClient


class _State:
    pool: ConnectionPool | None = None
    plm: PLMClient | None = None
    api_key: str | None = None


state = _State()


def configure(database_url: str, plm: PLMClient, api_key: str | None) -> None:
    """Wire up the database and PLM client. Called at startup, and by tests."""
    if state.pool is not None:
        state.pool.close()
    # check: hosted Postgres drops idle connections when it goes to sleep; replace dead ones on checkout
    state.pool = ConnectionPool(database_url, min_size=1, max_size=4, kwargs={"autocommit": True},
                                check=ConnectionPool.check_connection, open=True)
    state.plm = plm
    state.api_key = api_key


@asynccontextmanager
async def lifespan(_app: FastAPI):
    owned = state.pool is None    # tests configure the service themselves and keep ownership
    if owned:
        configure(
            os.environ["ERP_DATABASE_URL"],
            PLMClient(os.environ["PLM_API_URL"], os.environ.get("PLM_API_KEY")),
            os.environ.get("TRACKER_API_KEY"),
        )
    yield
    if owned and state.pool is not None:
        state.pool.close()
        state.pool = None


_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_key(key: str | None = Security(_key_header)) -> None:
    if state.api_key and not (key and secrets.compare_digest(key, state.api_key)):
        raise HTTPException(401, "Missing or invalid X-API-Key")


Auth = Annotated[None, Depends(require_key)]

app = FastAPI(
    title="ECO Impact Tracker",
    description="Recomputes ECO impacts from PLM and ERP, and runs the nightly digest.",
    version="1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health() -> dict:
    with state.pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@app.post("/ecos/{eco_number}/recompute")
def recompute_eco(_: Auth, eco_number: str) -> dict:
    """Recompute one ECO now (the Recompute button in Retool)."""
    with state.pool.connection() as conn:
        run = recompute(conn, state.plm, [eco_number], run_type="manual")
    result = run.ecos[0]
    if result.error_kind == "not_found":
        raise HTTPException(404, result.error)
    if result.error_kind == "plm_unavailable":
        raise HTTPException(502, result.error)
    if result.error:
        raise HTTPException(500, result.error)
    return run.as_dict()


@app.post("/recompute")
def recompute_all(_: Auth) -> dict:
    """Recompute every open ECO in PLM."""
    with state.pool.connection() as conn:
        run = recompute(conn, state.plm, None, run_type="manual")
    if run.error and not run.ecos:
        raise HTTPException(502, run.error)
    return run.as_dict()


@app.post("/jobs/nightly")
def nightly(_: Auth) -> dict:
    """Recompute every open ECO and return the digest of everything since the last one sent.

    Called by the Retool workflow, which calls /jobs/nightly/{run_id}/sent once the email is out.
    """
    with state.pool.connection() as conn:
        digest = run_nightly(conn, state.plm)
    if digest["run"]["error"] and not digest["run"]["ecos"]:
        raise HTTPException(502, digest["run"]["error"])
    return digest


@app.post("/jobs/nightly/{run_id}/sent")
def nightly_sent(_: Auth, run_id: int) -> dict:
    """Record that a run's digest was emailed. Until then, the next digest repeats its news."""
    with state.pool.connection() as conn:
        sent_at = mark_digest_sent(conn, run_id)
    if sent_at is None:
        raise HTTPException(404, f"No finished nightly run {run_id}")
    return {"run_id": run_id, "digest_sent_at": sent_at.isoformat()}
