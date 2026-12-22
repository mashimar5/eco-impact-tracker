"""The nightly job and the tracker's HTTP API, run over the seeded demo history."""

import pytest
from fastapi.testclient import TestClient

from scripts.scenario_new_po import raise_po
from scripts.seed_demo import seed
from tests.conftest import ERP_DB, role_url
from tracker import api
from tracker.engine import recompute_one
from tracker.nightly import mark_digest_sent, run_nightly


@pytest.fixture
def seeded(fresh, erp_admin_url, plm, as_of):
    seed(erp_admin_url, plm, as_of)


def test_seed_leaves_eco_1044_cleared_with_history(tracker_conn, seeded):
    cleared, total = tracker_conn.execute(
        "SELECT cleared, impacts_total FROM app.v_eco_summary WHERE eco_number = 'ECO-1044'").fetchone()
    assert cleared and total == 11
    changes = tracker_conn.execute(
        """SELECT old_value, new_value FROM app.v_audit
           WHERE eco_number = 'ECO-1044' AND field = 'disposition' AND old_value IS NOT NULL""").fetchall()
    assert set(changes) == {("let_run", "amend")}


def test_quiet_night_reports_nothing_new(tracker_conn, plm, seeded):
    digest = run_nightly(tracker_conn, plm)
    assert digest["new_impacts"] == []
    assert digest["reopened_ecos"] == []
    assert not digest["has_news"]
    assert [e["eco_number"] for e in digest["open_ecos"]][0] == "ECO-1042"   # biggest undecided exposure


def test_new_po_for_obsoleted_revision_is_flagged_and_reopens_eco(tracker_conn, erp_admin_url, plm, seeded, as_of):
    po = raise_po(erp_admin_url, as_of)
    digest = run_nightly(tracker_conn, plm)

    assert [(i["eco_number"], i["reference_id"], i["part_number"], i["revision"]) for i in digest["new_impacts"]] == [
        ("ECO-1044", f"{po}/1", "410-0021", "A"),
    ]
    assert [e["eco_number"] for e in digest["reopened_ecos"]] == ["ECO-1044"]
    assert digest["has_news"]
    assert f"{po}/1" in digest["text"] and f"{po}/1" in digest["html"]

    # Once that digest is sent it is no longer new, but the ECO stays open until someone decides.
    mark_digest_sent(tracker_conn, digest["run"]["run_id"])
    again = run_nightly(tracker_conn, plm)
    assert again["new_impacts"] == [] and again["reopened_ecos"] == []
    assert "ECO-1044" in [e["eco_number"] for e in again["open_ecos"]]


def test_unsent_digest_is_carried_into_the_next_one(tracker_conn, erp_admin_url, plm, seeded, as_of):
    """The check can finish and the email still fail. The next digest must repeat that news."""
    quiet = run_nightly(tracker_conn, plm)
    mark_digest_sent(tracker_conn, quiet["run"]["run_id"])

    po = raise_po(erp_admin_url, as_of)
    unsent = run_nightly(tracker_conn, plm)      # finds the PO, but its digest is never sent
    retry = run_nightly(tracker_conn, plm)
    assert retry["run"]["impacts_new"] == 0      # this run found nothing itself
    assert [i["reference_id"] for i in retry["new_impacts"]] == [f"{po}/1"]
    assert retry["reopened_ecos"] == unsent["reopened_ecos"]
    assert [e["eco_number"] for e in retry["reopened_ecos"]] == ["ECO-1044"]
    assert retry["has_news"] and retry["since"] == quiet["run"]["finished_at"]

    mark_digest_sent(tracker_conn, retry["run"]["run_id"])
    after = run_nightly(tracker_conn, plm)
    assert after["new_impacts"] == [] and after["reopened_ecos"] == [] and not after["has_news"]


def test_eco_decided_before_the_next_digest_is_not_reported_as_reopened(
        tracker_conn, retool_conn, erp_admin_url, plm, seeded, as_of):
    raise_po(erp_admin_url, as_of)
    unsent = run_nightly(tracker_conn, plm)
    ids = [i["impact_id"] for i in unsent["new_impacts"]]
    retool_conn.execute("SELECT * FROM app.apply_disposition(%s, 'cancel', 'Ordered in error', 'a@example.com')", (ids,))

    digest = run_nightly(tracker_conn, plm)
    assert digest["reopened_ecos"] == []
    assert [i["status"] for i in digest["new_impacts"]] == ["dispositioned"]    # still news: nobody was told


def test_run_that_dies_partway_does_not_hide_what_it_found(
        tracker_conn, erp_admin_url, plm, seeded, as_of, monkeypatch):
    po = raise_po(erp_admin_url, as_of)

    def dies_after_1044(conn, plm_client, eco_number, run_id):
        recompute_one(conn, plm_client, eco_number, run_id)
        if eco_number == "ECO-1044":
            raise RuntimeError("the laptop went to sleep")

    with monkeypatch.context() as m:
        m.setattr("tracker.engine.recompute_one", dies_after_1044)
        with pytest.raises(RuntimeError):
            run_nightly(tracker_conn, plm)      # the impact is saved, but the run never finishes

    digest = run_nightly(tracker_conn, plm)
    assert [i["reference_id"] for i in digest["new_impacts"]] == [f"{po}/1"]
    assert [e["eco_number"] for e in digest["reopened_ecos"]] == ["ECO-1044"]


def test_only_finished_nightly_runs_can_be_marked_sent(tracker_conn, plm, seeded):
    seed_run = tracker_conn.execute("SELECT run_id FROM app.recompute_runs WHERE run_type = 'seed'").fetchone()[0]
    assert mark_digest_sent(tracker_conn, seed_run) is None
    assert mark_digest_sent(tracker_conn, 999_999) is None


@pytest.fixture
def tracker_http(admin_url, plm, fresh):
    api.configure(role_url(admin_url, ERP_DB, "eco_tracker"), plm, "test-tracker-key")
    with TestClient(api.app) as client:
        yield client
    api.state.pool.close()
    api.state.pool = None


def test_tracker_api(tracker_http):
    key = {"X-API-Key": "test-tracker-key"}
    assert tracker_http.post("/ecos/ECO-1042/recompute").status_code == 401

    r = tracker_http.post("/ecos/ECO-1042/recompute", headers=key)
    assert r.status_code == 200
    assert r.json()["impacts_new"] == 12

    assert tracker_http.post("/ecos/ECO-9999/recompute", headers=key).status_code == 404

    r = tracker_http.post("/jobs/nightly", headers=key)
    assert r.status_code == 200
    body = r.json()
    assert {"subject", "text", "html", "new_impacts", "reopened_ecos", "open_ecos", "has_news"} <= set(body)


def test_marking_a_digest_sent_over_http(tracker_http):
    key = {"X-API-Key": "test-tracker-key"}
    run_id = tracker_http.post("/jobs/nightly", headers=key).json()["run"]["run_id"]

    assert tracker_http.post(f"/jobs/nightly/{run_id}/sent").status_code == 401
    assert tracker_http.post("/jobs/nightly/999999/sent", headers=key).status_code == 404

    first = tracker_http.post(f"/jobs/nightly/{run_id}/sent", headers=key)
    assert first.status_code == 200 and first.json()["run_id"] == run_id
    # Retool may retry this call, so a repeat keeps the first time.
    assert tracker_http.post(f"/jobs/nightly/{run_id}/sent", headers=key).json() == first.json()


def test_nightly_survives_dropped_connections(tracker_http, plm, erp_admin):
    """Hosted Postgres closes idle connections when it goes to sleep. The 02:00 run is the first
    call after hours of quiet, so both services must replace dead connections, not fail on them."""
    key = {"X-API-Key": "test-tracker-key"}
    assert tracker_http.post("/jobs/nightly", headers=key).status_code == 200    # both pools are warm

    killed = erp_admin.execute(
        """SELECT usename, pg_terminate_backend(pid, 5000) FROM pg_stat_activity
           WHERE usename IN ('eco_plm', 'eco_tracker')""").fetchall()
    assert {role for role, _ in killed} == {"eco_plm", "eco_tracker"} and all(ok for _, ok in killed)

    r = tracker_http.post("/jobs/nightly", headers=key)
    assert r.status_code == 200 and not r.json()["run"]["error"]
