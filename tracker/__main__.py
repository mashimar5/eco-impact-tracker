"""Command line for the engine, for local use and cron:

    python -m tracker recompute              # every open ECO
    python -m tracker recompute ECO-1042     # one or more ECOs
    python -m tracker nightly [--json]       # recompute all and print the digest
    python -m tracker nightly --mark-sent    # ...and count it as sent, e.g. when cron mails the output
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import psycopg

from tracker.engine import recompute
from tracker.nightly import mark_digest_sent, run_nightly
from tracker.plm_client import PLMClient


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m tracker")
    sub = parser.add_subparsers(dest="command", required=True)
    rc = sub.add_parser("recompute", help="recompute impacts")
    rc.add_argument("ecos", nargs="*", help="ECO numbers (default: every open ECO)")
    nightly = sub.add_parser("nightly", help="recompute all and print the digest")
    nightly.add_argument("--json", action="store_true", help="print the digest as JSON")
    nightly.add_argument("--mark-sent", action="store_true",
                         help="count this digest as sent, so the next one starts from here")
    args = parser.parse_args()

    plm = PLMClient(os.environ["PLM_API_URL"], os.environ.get("PLM_API_KEY"))
    with psycopg.connect(os.environ["ERP_DATABASE_URL"], autocommit=True) as conn:
        if args.command == "recompute":
            run = recompute(conn, plm, args.ecos or None, run_type="manual")
            for e in run.ecos:
                status = f"ERROR {e.error}" if e.error else (
                    f"{e.new} new, {e.changed} changed, {e.voided} voided, {e.unchanged} unchanged")
                print(f"{e.eco_number}: {status}")
            return 1 if run.error else 0

        digest = run_nightly(conn, plm)
        print(json.dumps(digest, indent=2, default=str) if args.json else digest["text"], flush=True)
        if args.mark_sent:
            mark_digest_sent(conn, digest["run"]["run_id"])
        return 1 if digest["run"]["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
