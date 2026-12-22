"""The impact engine: what it finds, how it values it, and how it reconciles across runs."""

from decimal import Decimal

import psycopg
import pytest

from tests.conftest import PLM_DB, role_url
from tracker.engine import recompute


def impacts(conn, eco):
    return {
        (r[0], r[1], r[2]): {"qty": r[3], "value": r[4], "status": r[5], "id": r[6]}
        for r in conn.execute(
            """SELECT impact_type, reference_id, part_number, quantity, exposure_value, status, impact_id
               FROM app.eco_impacts WHERE eco_number = %s""",
            (eco,),
        ).fetchall()
    }


def summary(conn, eco):
    cols = ["inventory_exposure", "po_exposure", "total_exposure", "open_exposure",
            "builds_affected", "impacts_open", "impacts_total", "cleared"]
    row = conn.execute(f"SELECT {', '.join(cols)} FROM app.v_eco_summary WHERE eco_number = %s", (eco,)).fetchone()
    return dict(zip(cols, row))


def test_housing_eco_finds_40k_of_rev_b_stock(tracker_conn, plm):
    run = recompute(tracker_conn, plm, ["ECO-1042"])
    assert run.error is None

    found = impacts(tracker_conn, "ECO-1042")
    housing_stock = {k: v for k, v in found.items() if k[0] == "inventory" and k[2] == "500-0003"}
    assert {k[1] for k in housing_stock} == {"FRM-STK-C02", "RNO-STK-C01", "FRM-MRB-01"}   # not the rev C bin
    assert sum(v["value"] for v in housing_stock.values()) == Decimal("40180.00")

    s = summary(tracker_conn, "ECO-1042")
    assert s["inventory_exposure"] == Decimal("42400.00")        # housings + O-rings
    assert s["po_exposure"] == Decimal("41105.00")               # rev B housings + rev A O-rings on order
    assert s["total_exposure"] == s["inventory_exposure"] + s["po_exposure"]   # builds not double-counted
    assert s["builds_affected"] == 4                             # WO-5101, WO-5102 x housing, O-ring


def test_three_assembly_eco_reaches_work_orders_at_every_level(tracker_conn, plm):
    recompute(tracker_conn, plm, ["ECO-1045"])
    found = impacts(tracker_conn, "ECO-1045")
    wos = {k[1]: v for k, v in found.items() if k[0] == "work_order"}
    assert set(wos) == {"WO-5101", "WO-5102", "WO-5103", "WO-5104", "WO-5105",
                        "WO-5106", "WO-5107", "WO-5108", "WO-5109", "WO-5110"}
    assert "WO-5095" not in wos and "WO-5097" not in wos          # complete / closed
    assert wos["WO-5101"]["qty"] == 20 * 5                        # 20 pods x 5 converters per pod
    assert wos["WO-5107"]["qty"] == 50 * 2                        # 50 power PCBAs x 2

    pos = {k[1] for k in found if k[0] == "po_line"}
    assert pos == {"PO-24119/1", "PO-24135/1"}                    # the cancelled line is ignored


def test_recompute_is_idempotent(tracker_conn, plm):
    first = recompute(tracker_conn, plm)
    before = impacts(tracker_conn, "ECO-1045")
    audit_rows = tracker_conn.execute("SELECT count(*) FROM app.audit_log").fetchone()[0]

    second = recompute(tracker_conn, plm)
    assert first.new > 0
    assert (second.new, second.changed, second.voided) == (0, 0, 0)
    assert impacts(tracker_conn, "ECO-1045") == before
    assert tracker_conn.execute("SELECT count(*) FROM app.audit_log").fetchone()[0] == audit_rows


def test_only_open_ecos_are_computed(tracker_conn, plm):
    run = recompute(tracker_conn, plm)
    assert sorted(e.eco_number for e in run.ecos) == ["ECO-1041", "ECO-1042", "ECO-1043", "ECO-1044", "ECO-1045"]


def test_erp_quantity_change_updates_impact_and_is_audited(tracker_conn, erp_admin, plm):
    recompute(tracker_conn, plm, ["ECO-1043"])
    erp_admin.execute("""UPDATE erp.inventory SET quantity_on_hand = 100
                         WHERE part_number = '540-0031' AND revision = 'A' AND location = 'FRM-STK-D01'""")
    run = recompute(tracker_conn, plm, ["ECO-1043"])
    assert (run.new, run.changed) == (0, 1)

    impact = impacts(tracker_conn, "ECO-1043")[("inventory", "FRM-STK-D01", "540-0031")]
    assert impact["qty"] == 100
    audit = tracker_conn.execute(
        """SELECT old_value, new_value, changed_by FROM app.audit_log
           WHERE entity = 'eco_impact' AND entity_id = %s AND field = 'quantity' ORDER BY audit_id""",
        (str(impact["id"]),),
    ).fetchall()
    assert audit[-1] == ("160.000", "100.000", "system:recompute")


def test_open_impact_that_vanishes_is_voided_and_comes_back(tracker_conn, erp_admin, plm):
    recompute(tracker_conn, plm, ["ECO-1043"])
    key = ("inventory", "RNO-STK-D01", "540-0031")
    original_id = impacts(tracker_conn, "ECO-1043")[key]["id"]

    erp_admin.execute("UPDATE erp.inventory SET quantity_on_hand = 0 WHERE location = 'RNO-STK-D01' AND part_number = '540-0031'")
    assert recompute(tracker_conn, plm, ["ECO-1043"]).voided == 1
    assert impacts(tracker_conn, "ECO-1043")[key]["status"] == "void"
    assert summary(tracker_conn, "ECO-1043")["inventory_exposure"] == Decimal("13752.00") - Decimal("3056.00")

    erp_admin.execute("UPDATE erp.inventory SET quantity_on_hand = 80 WHERE location = 'RNO-STK-D01' AND part_number = '540-0031'")
    recompute(tracker_conn, plm, ["ECO-1043"])
    back = impacts(tracker_conn, "ECO-1043")[key]
    assert (back["status"], back["id"]) == ("open", original_id)   # same impact, not a new one


def test_dispositioned_impact_that_vanishes_keeps_its_decision(tracker_conn, retool_conn, erp_admin, plm):
    recompute(tracker_conn, plm, ["ECO-1042"])
    po_id = impacts(tracker_conn, "ECO-1042")[("po_line", "PO-24117/1", "500-0003")]["id"]
    retool_conn.execute("SELECT * FROM app.apply_disposition(%s, 'cancel', 'Cancel, rev B is scrap.', 'a@example.com')",
                        ([po_id],))

    # The buyer carries out the decision: the PO line is cancelled in ERP.
    erp_admin.execute("UPDATE erp.po_lines SET status = 'cancelled' WHERE po_number = 'PO-24117'")
    run = recompute(tracker_conn, plm, ["ECO-1042"])
    assert run.voided == 0
    assert impacts(tracker_conn, "ECO-1042")[("po_line", "PO-24117/1", "500-0003")]["status"] == "dispositioned"


def test_unknown_eco_is_reported_not_raised(tracker_conn, plm):
    run = recompute(tracker_conn, plm, ["ECO-9999"])
    assert run.ecos[0].error_kind == "not_found"
    assert run.error is not None


def test_tracker_role_cannot_connect_to_plm_database(admin_url, databases):
    # The integration is real: the engine has no route to PLM data except the HTTP API.
    with pytest.raises(psycopg.OperationalError, match="permission denied"):
        psycopg.connect(role_url(admin_url, PLM_DB, "eco_tracker"))
