"""Test fixtures. Tests run against real Postgres, in two scratch databases created for the run.

Set TEST_ADMIN_DATABASE_URL to a local Postgres superuser connection. ADMIN_DATABASE_URL is used
instead only when it points at this machine: setup resets the service roles' passwords to the
local defaults, which must never happen to a hosted database.
The PLM service runs in-process behind FastAPI's TestClient. The tracker still reaches it only
through PLMClient, over the same HTTP interface it uses in production.
"""

from __future__ import annotations

import os
import warnings
from datetime import date

import psycopg
import pytest

warnings.filterwarnings("ignore", message=".*httpx2.*")

from fastapi.testclient import TestClient  # noqa: E402
from psycopg.conninfo import conninfo_to_dict, make_conninfo  # noqa: E402

from plm_service import main as plm_main  # noqa: E402
from scripts.bootstrap_db import ROLES, bootstrap, db_url  # noqa: E402
from scripts.generate_data import build, load  # noqa: E402
from tracker.plm_client import PLMClient  # noqa: E402

PLM_DB = "eco_test_plm"
ERP_DB = "eco_test_erp"
PLM_KEY = "test-plm-key"
PASSWORDS = {role: default for role, (_var, default) in ROLES.items()}


def _is_local(url: str) -> bool:
    if not url:
        return False
    host = conninfo_to_dict(url).get("host") or "localhost"
    return host in ("localhost", "127.0.0.1", "::1") or host.startswith("/")


def role_url(admin_url: str, dbname: str, role: str) -> str:
    return make_conninfo(admin_url, dbname=dbname, user=role, password=PASSWORDS[role])


@pytest.fixture(scope="session")
def admin_url() -> str:
    url = os.environ.get("TEST_ADMIN_DATABASE_URL")
    if not url and _is_local(os.environ.get("ADMIN_DATABASE_URL", "")):
        url = os.environ["ADMIN_DATABASE_URL"]
    if not url:
        pytest.skip("set TEST_ADMIN_DATABASE_URL to a local Postgres superuser connection")
    try:
        psycopg.connect(url, connect_timeout=3).close()
    except psycopg.OperationalError as exc:
        pytest.skip(f"Postgres not reachable: {exc}")
    return url


@pytest.fixture(scope="session")
def databases(admin_url):
    bootstrap(admin_url, PLM_DB, ERP_DB, PASSWORDS)
    plm_main.configure(role_url(admin_url, PLM_DB, "eco_plm"), PLM_KEY)
    yield
    if plm_main.pool is not None:
        plm_main.pool.close()
        plm_main.pool = None


@pytest.fixture
def as_of() -> date:
    return date.today()


@pytest.fixture
def fresh(admin_url, databases, as_of):
    """Reload the source data and empty the app tables before each test."""
    load(admin_url, PLM_DB, ERP_DB, build(as_of))


@pytest.fixture
def plm_http(databases):
    with TestClient(plm_main.app) as client:
        yield client


@pytest.fixture
def plm(plm_http) -> PLMClient:
    return PLMClient(http=plm_http, api_key=PLM_KEY)


@pytest.fixture
def tracker_conn(admin_url, fresh):
    """The engine's own role, so the tests prove its grants are enough."""
    with psycopg.connect(role_url(admin_url, ERP_DB, "eco_tracker"), autocommit=True) as conn:
        yield conn


@pytest.fixture
def retool_conn(admin_url, fresh):
    with psycopg.connect(role_url(admin_url, ERP_DB, "eco_retool"), autocommit=True) as conn:
        yield conn


@pytest.fixture
def erp_admin(admin_url, fresh):
    with psycopg.connect(db_url(admin_url, ERP_DB), autocommit=True) as conn:
        yield conn


@pytest.fixture
def erp_admin_url(admin_url) -> str:
    return db_url(admin_url, ERP_DB)


