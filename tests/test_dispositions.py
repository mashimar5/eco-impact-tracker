"""Write-back through app.apply_disposition(), and the audit trail it leaves."""

import psycopg
import pytest

from tracker.engine import recompute


@pytest.fixture
def computed(tracker_conn, plm):
    recompute(tracker_conn, plm)


def ids(conn, eco, impact_type):
    return [r[0] for r in conn.execute(
        "SELECT impact_id FROM app.v_impacts WHERE eco_number = %s AND impact_type = %s ORDER BY impact_id",
        (eco, impact_type),
    ).fetchall()]


def apply(conn, impact_ids, disposition, note="Reviewed.", actor="analyst@example.com"):
    return conn.execute("SELECT * FROM app.apply_disposition(%s, %s, %s, %s)",
                        (impact_ids, disposition, note, actor)).fetchall()


def cleared(conn, eco):
    return conn.execute("SELECT cleared FROM app.v_eco_summary WHERE eco_number = %s", (eco,)).fetchone()[0]


def test_eco_clears_when_every_impact_has_a_disposition(retool_conn, computed):
    eco = "ECO-1043"
    apply(retool_conn, ids(retool_conn, eco, "inventory"), "use_up", "Consume before effectivity.")
    apply(retool_conn, ids(retool_conn, eco, "work_order"), "proceed")
    assert not cleared(retool_conn, eco)
    apply(retool_conn, ids(retool_conn, eco, "po_line"), "let_run")
    assert cleared(retool_conn, eco)


def test_disposition_must_suit_the_impact_type(retool_conn, computed):
    po_lines = ids(retool_conn, "ECO-1042", "po_line")
    with pytest.raises(psycopg.errors.RaiseException, match="not a valid disposition for po_line"):
        apply(retool_conn, po_lines, "scrap")


def test_mixed_batch_is_all_or_nothing(retool_conn, computed):
    batch = ids(retool_conn, "ECO-1042", "inventory")[:1] + ids(retool_conn, "ECO-1042", "po_line")[:1]
    with pytest.raises(psycopg.errors.RaiseException):
        apply(retool_conn, batch, "scrap")          # valid for inventory, not for the PO line
    n = retool_conn.execute("SELECT count(*) FROM app.v_impacts WHERE impact_id = ANY (%s) AND disposition IS NOT NULL",
                            (batch,)).fetchone()[0]
    assert n == 0


def test_a_note_is_required(retool_conn, computed):
    with pytest.raises(psycopg.errors.RaiseException, match="note is required"):
        apply(retool_conn, ids(retool_conn, "ECO-1042", "inventory")[:1], "scrap", note="   ")


def test_void_impacts_cannot_be_dispositioned(tracker_conn, retool_conn, erp_admin, plm, computed):
    erp_admin.execute("UPDATE erp.inventory SET quantity_on_hand = 0 WHERE part_number = '510-0042' AND revision = 'A'")
    recompute(tracker_conn, plm, ["ECO-1041"])
    void = [r[0] for r in retool_conn.execute(
        "SELECT impact_id FROM app.v_impacts WHERE eco_number = 'ECO-1041' AND status = 'void'").fetchall()]
    assert len(void) == 2
    with pytest.raises(psycopg.errors.RaiseException, match="no longer exist"):
        apply(retool_conn, void, "use_up")


def test_changing_a_decision_is_audited_field_by_field(retool_conn, computed):
    [po] = ids(retool_conn, "ECO-1044", "po_line")[:1]
    apply(retool_conn, [po], "let_run", "Rev A is fine.", "buyer@example.com")
    apply(retool_conn, [po], "amend", "Supplier can do rev B at no cost.", "materials@example.com")

    rows = retool_conn.execute(
        """SELECT entity, field, old_value, new_value, changed_by FROM app.v_audit
           WHERE impact_id = %s AND changed_by <> 'system:recompute' ORDER BY audit_id""",
        (po,),
    ).fetchall()
    assert rows == [
        ("disposition", "disposition", None, "let_run", "buyer@example.com"),
        ("disposition", "notes", None, "Rev A is fine.", "buyer@example.com"),
        ("eco_impact", "status", "open", "dispositioned", "buyer@example.com"),
        ("disposition", "disposition", "let_run", "amend", "materials@example.com"),
        ("disposition", "notes", "Rev A is fine.", "Supplier can do rev B at no cost.", "materials@example.com"),
    ]


def test_retool_role_can_only_write_through_the_function(retool_conn, computed):
    [impact] = ids(retool_conn, "ECO-1042", "inventory")[:1]
    for statement in [
        "UPDATE app.eco_impacts SET status = 'dispositioned'",
        "INSERT INTO app.dispositions VALUES (1, 'scrap', 'x', 'x', now())",
        "UPDATE app.audit_log SET new_value = 'x'",
        "DELETE FROM app.audit_log",
        "UPDATE erp.inventory SET quantity_on_hand = 0",
    ]:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            retool_conn.execute(statement)
    # ...while the views and the function work
    assert retool_conn.execute("SELECT count(*) FROM app.v_impacts").fetchone()[0] > 0
    apply(retool_conn, [impact], "scrap")


def test_tracker_role_cannot_write_decisions_or_audit(tracker_conn, computed):
    for statement in [
        "INSERT INTO app.dispositions VALUES (1, 'scrap', 'x', 'x', now())",
        "INSERT INTO app.audit_log (entity, entity_id, field, changed_by) VALUES ('x', '1', 'x', 'x')",
    ]:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            tracker_conn.execute(statement)


def test_audit_log_is_append_only_even_for_its_owner(erp_admin, computed):
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        erp_admin.execute("UPDATE app.audit_log SET new_value = 'tampered'")
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        erp_admin.execute("DELETE FROM app.audit_log")
