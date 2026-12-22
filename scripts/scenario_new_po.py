"""Demo scenario: a buyer raises a PO for a revision that an ECO has already obsoleted.

ECO-1044 moved header 410-0021 from rev A to rev B and was cleared last week. This script places a
new order for 2,500 pcs of rev A, as happens when a buyer reorders from an old requisition. Then
run the nightly job: it surfaces the new PO line and reports ECO-1044 as reopened.

Run with `make scenario-new-po`.
"""

from __future__ import annotations

import argparse
import os
from datetime import date, timedelta

import psycopg

from scripts.bootstrap_db import db_url


def raise_po(erp_admin_url: str, today: date) -> str:
    with psycopg.connect(erp_admin_url) as conn:
        n = conn.execute(
            "SELECT coalesce(max(substring(po_number FROM 4)::int), 24100) + 1 FROM erp.purchase_orders"
        ).fetchone()[0]
        po = f"PO-{n}"
        conn.execute(
            "INSERT INTO erp.purchase_orders VALUES (%s, 'Kestrel Interconnect', 'open', %s)", (po, today)
        )
        conn.execute(
            """INSERT INTO erp.po_lines (po_number, line_number, part_number, revision, quantity,
                                         unit_price, promised_date, status)
               VALUES (%s, 1, '410-0021', 'A', 2500, 1.38, %s, 'open')""",
            (po, today + timedelta(days=30)),
        )
    return po


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--erp-db", default="erp")
    args = parser.parse_args()
    po = raise_po(db_url(os.environ["ADMIN_DATABASE_URL"], args.erp_db), date.today())
    print(f"Raised {po}/1: 2,500 pcs of 410-0021 rev A (obsoleted by ECO-1044). Now run the nightly job.")


if __name__ == "__main__":
    main()
