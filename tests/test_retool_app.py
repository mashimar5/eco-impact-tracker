"""The Retool app's own SQL (retool/app/backend), run as the Retool database role.

The queries are read out of the TypeScript functions, so a change to one is tested as shipped.
Raw cursors take the $1, $2 placeholders exactly as Retool sends them.
"""

import re
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from tracker.engine import recompute

BACKEND = Path(__file__).resolve().parent.parent / "retool" / "app" / "backend"
SQL = re.compile(r"const sql = `(.*?)`", re.S)


def queries() -> dict[str, str]:
    found = {}
    for path in BACKEND.glob("*/*.ts"):
        match = SQL.search(path.read_text())
        if match:
            found[path.stem] = match.group(1)
    return found


def run(conn, name: str, *params):
    with psycopg.RawCursor(conn, row_factory=dict_row) as cur:
        return cur.execute(queries()[name], params).fetchall()


@pytest.fixture
def computed(tracker_conn, plm):
    recompute(tracker_conn, plm)


def test_every_query_has_a_test():
    assert set(queries()) == {"listEcos", "listImpacts", "listDispositionOptions", "listAudit", "applyDisposition"}


def test_read_queries(retool_conn, computed):
    ecos = run(retool_conn, "listEcos")
    assert [e["eco_number"] for e in ecos] == ["ECO-1041", "ECO-1042", "ECO-1043", "ECO-1044", "ECO-1045"]
    assert all(isinstance(e["total_exposure"], float) and isinstance(e["impacts_open"], int) for e in ecos)

    impacts = run(retool_conn, "listImpacts", "ECO-1042")
    assert len(impacts) == 12
    assert impacts[0]["impact_type"] == "inventory"          # grouped: inventory first

    options = run(retool_conn, "listDispositionOptions")
    assert [o["code"] for o in options if o["impact_type"] == "po_line"] == ["let_run", "amend", "cancel"]


def test_write_then_audit(retool_conn, computed):
    ids = [i["impact_id"] for i in run(retool_conn, "listImpacts", "ECO-1043") if i["impact_type"] == "inventory"]
    literal = "{" + ",".join(map(str, ids)) + "}"            # what applyDisposition.ts builds

    written = run(retool_conn, "applyDisposition", literal, "use_up",
                  "Effectivity is months out; consume normally.", "analyst@example.com")
    assert [w["impact_id"] for w in written] == sorted(ids) and len(ids) == 3

    audit = run(retool_conn, "listAudit", "ECO-1043")
    assert audit[0]["changed_by"] == "analyst@example.com"


def test_actor_comes_from_the_session():
    """The page must never be able to say who made a decision."""
    source = (BACKEND / "impacts" / "applyDisposition.ts").read_text()
    assert "req.user.email" in source
    assert not re.search(r"req\.params\b[^\n]*\b(actor|email|user|decided_by)\b", source)
