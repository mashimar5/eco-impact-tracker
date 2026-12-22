"""First recompute of every open ECO, then the decision history the demo needs.

  - ECO-1044 was fully dispositioned last week. A buyer first let the PO lines run; two days
    later materials changed that to "amend", so the audit log shows a decision being changed.
  - ECO-1042 has one decision so far: scrap the two housings that failed qualification.

Decisions go through app.apply_disposition(), the same path Retool uses. The timestamps are then
moved back to last week so the history reads naturally. That step runs as the tables' owner
(ADMIN_DATABASE_URL) with their triggers off, because it rewrites audit_log, which is otherwise
append-only.

Needs the PLM service running. Run with `make seed`.
"""

from __future__ import annotations

import argparse
import os
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import psycopg

from scripts.bootstrap_db import db_url, triggers_disabled
from tracker.engine import recompute
from tracker.plm_client import PLMClient

SITE_TZ = ZoneInfo("America/Los_Angeles")   # the Fremont site's working hours

# (eco, impact type, reference or None for all of that type, day offset, local time, who, disposition, note)
EVENTS = [
    ("ECO-1044", "po_line", None, -9, "15:20", "p.nakamura@example.com", "let_run",
     "Rev A is still acceptable per the ECO. Letting the open lines run to avoid a supplier change fee."),
    ("ECO-1044", "inventory", None, -9, "15:45", "j.alvarez@example.com", "use_as_is",
     "Rev A meets requirements for all current applications (see ECO). Consume normally, no segregation."),
    ("ECO-1044", "work_order", None, -8, "09:05", "m.chen@example.com", "proceed",
     "No build impact: rev A and rev B headers are interchangeable."),
    ("ECO-1044", "po_line", None, -7, "11:30", "j.alvarez@example.com", "amend",
     "Supplier confirmed rev B plating at the same price and lead time. Amend both lines so new receipts are rev B."),
    ("ECO-1042", "inventory", "FRM-MRB-01", -5, "10:10", "j.alvarez@example.com", "scrap",
     "The two housings that failed IP67 qualification. Wall too thin to re-machine. Scrap via MRB."),
]


def seed(erp_admin_url: str, plm: PLMClient, as_of: date) -> None:
    now = datetime.now(timezone.utc)

    def at(offset: int, hhmm: str) -> datetime:
        h, m = map(int, hhmm.split(":"))
        return min(datetime.combine(as_of + timedelta(days=offset), time(h, m), tzinfo=SITE_TZ),
                   now - timedelta(hours=1))

    with psycopg.connect(erp_admin_url, autocommit=True) as conn:
        run = recompute(conn, plm, None, run_type="seed")
        if run.error:
            raise SystemExit(f"Recompute failed: {run.error}")
        seed_audit_max = conn.execute("SELECT coalesce(max(audit_id), 0) FROM app.audit_log").fetchone()[0]

        stamps = []
        for eco, impact_type, ref, offset, hhmm, actor, disposition, note in EVENTS:
            ids = [r[0] for r in conn.execute(
                """SELECT impact_id FROM app.eco_impacts
                   WHERE eco_number = %s AND impact_type = %s AND (%s::text IS NULL OR reference_id = %s)
                   ORDER BY impact_id""",
                (eco, impact_type, ref, ref),
            ).fetchall()]
            if not ids:
                raise SystemExit(f"No {impact_type} impacts on {eco} to seed")
            with conn.transaction():
                lo = conn.execute("SELECT coalesce(max(audit_id), 0) FROM app.audit_log").fetchone()[0]
                conn.execute("SELECT * FROM app.apply_disposition(%s, %s, %s, %s)", (ids, disposition, note, actor))
                hi = conn.execute("SELECT coalesce(max(audit_id), 0) FROM app.audit_log").fetchone()[0]
            stamps.append((lo, hi, at(offset, hhmm), ids))

        # Each impact was first seen by the nightly run after its ECO was released (or drafted).
        first_seen = {
            e["eco_number"]: at((date.fromisoformat(e["released_date"] or e["created_date"]) - as_of).days + 1, "02:15")
            for e in plm.list_ecos()
        }

        with triggers_disabled(conn, "app.eco_impacts", "app.dispositions", "app.audit_log"):
            for eco, ts in first_seen.items():
                conn.execute("UPDATE app.eco_impacts SET first_seen_at = %s WHERE eco_number = %s", (ts, eco))
            conn.execute(
                """UPDATE app.audit_log a SET changed_at = i.first_seen_at
                   FROM app.eco_impacts i
                   WHERE a.audit_id <= %s AND a.entity = 'eco_impact' AND a.entity_id = i.impact_id::text""",
                (seed_audit_max,),
            )
            for lo, hi, ts, ids in stamps:
                conn.execute("UPDATE app.audit_log SET changed_at = %s WHERE audit_id > %s AND audit_id <= %s",
                             (ts, lo, hi))
                conn.execute("UPDATE app.dispositions SET decided_at = %s WHERE impact_id = ANY (%s)", (ts, ids))

    print(f"Seed run {run.run_id}: {run.new} impacts across {len(run.ecos)} open ECOs; "
          f"{len(EVENTS)} historical decisions recorded")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    parser.add_argument("--erp-db", default="erp")
    args = parser.parse_args()
    plm = PLMClient(os.environ["PLM_API_URL"], os.environ.get("PLM_API_KEY"))
    seed(db_url(os.environ["ADMIN_DATABASE_URL"], args.erp_db), plm, args.as_of)


if __name__ == "__main__":
    main()
