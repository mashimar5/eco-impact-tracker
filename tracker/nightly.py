"""The nightly job: recompute every open ECO, then report what changed.

The digest has three sections:
  - impacts surfaced since the last digest that was sent, e.g. a PO raised this week for a revision
    an open ECO is obsoleting
  - ECOs that were cleared and have open items again, over the same period
  - ECOs still carrying open items, largest undecided exposure first

Building a digest does not mean anyone received it. Whoever sends it calls mark_digest_sent()
afterwards, and only then does the next digest start from there. If the email fails, the next one
covers the same ground again: news can be repeated, but not lost.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from html import escape

from psycopg import Connection
from psycopg.rows import dict_row

from tracker.engine import RunResult, recompute
from tracker.plm_client import PLMClient


def run_nightly(conn: Connection, plm: PLMClient) -> dict:
    # The last run people were told about: anything first seen after it is news. Compared by run ID,
    # not by clock, because impacts found during a run are stamped after that run started.
    baseline = conn.execute(
        """SELECT run_id, finished_at FROM app.recompute_runs
           WHERE (run_type = 'nightly' AND digest_sent_at IS NOT NULL)
              OR (run_type = 'seed' AND finished_at IS NOT NULL)
           ORDER BY run_id DESC LIMIT 1"""
    ).fetchone()
    cleared = [r[0] for r in conn.execute(
        "SELECT eco_number FROM app.v_eco_summary WHERE impacts_total > 0 AND impacts_open = 0 ORDER BY 1"
    ).fetchall()]
    run = recompute(conn, plm, None, run_type="nightly", cleared_before=cleared)
    return build_digest(conn, run, baseline)


def mark_digest_sent(conn: Connection, run_id: int) -> datetime | None:
    """Record that a nightly run's digest went out. Returns when, or None if there is no such run.

    Safe to repeat: the first time is kept.
    """
    row = conn.execute(
        """UPDATE app.recompute_runs SET digest_sent_at = coalesce(digest_sent_at, clock_timestamp())
           WHERE run_id = %s AND run_type = 'nightly' AND finished_at IS NOT NULL
           RETURNING digest_sent_at""",
        (run_id,),
    ).fetchone()
    return row[0] if row else None


def build_digest(conn: Connection, run: RunResult, baseline: tuple[int, datetime] | None) -> dict:
    # If nothing was ever sent, everything is news.
    since_run_id = baseline[0] if baseline else 0
    with conn.cursor(row_factory=dict_row) as cur:
        new_impacts = cur.execute(
            """SELECT i.eco_number, e.title AS eco_title, i.impact_id, i.impact_type, i.impact_type_label,
                      i.reference_id, i.part_number, i.revision, i.quantity, i.exposure_value,
                      i.counts_toward_exposure, i.context, i.status, i.first_seen_at
               FROM app.v_impacts i JOIN app.tracked_ecos e USING (eco_number)
               WHERE i.first_seen_run_id > %s AND i.status <> 'void'
               ORDER BY i.eco_number, i.impact_type, i.reference_id""",
            (since_run_id,),
        ).fetchall()

        # Cleared when this run, or an earlier one nobody heard about, started. Open again now.
        reopened = cur.execute(
            """SELECT s.eco_number, s.title, s.impacts_open
               FROM app.v_eco_summary s
               WHERE s.is_active AND s.impacts_open > 0
                 AND EXISTS (SELECT 1 FROM app.recompute_runs r
                             WHERE r.run_id > %s AND r.run_type = 'nightly'
                               AND s.eco_number = ANY (r.cleared_before))
               ORDER BY s.eco_number""",
            (since_run_id,),
        ).fetchall()

        open_ecos = cur.execute(
            """SELECT eco_number, title, plm_status, effectivity_type, effectivity_value,
                      impacts_open, impacts_total, open_exposure, total_exposure, oldest_open_since
               FROM app.v_eco_summary
               WHERE is_active AND impacts_open > 0
               ORDER BY open_exposure DESC, eco_number"""
        ).fetchall()

    now = datetime.now(timezone.utc)
    for eco in open_ecos:
        since = eco.pop("oldest_open_since")
        eco["days_open"] = (now - since).days if since else 0

    digest = {
        "generated_at": now.isoformat(),
        "since": baseline[1].isoformat() if baseline else None,
        "run": run.as_dict(),
        "new_impacts": [_jsonable(r) for r in new_impacts],
        "reopened_ecos": reopened,
        "open_ecos": [_jsonable(r) for r in open_ecos],
    }
    digest["subject"] = (
        f"ECO impact digest {now:%Y-%m-%d}: {len(new_impacts)} new impact(s), "
        f"{len(reopened)} reopened, {len(open_ecos)} ECO(s) with open items"
    )
    digest["has_news"] = bool(new_impacts or reopened)
    digest["text"] = render_text(digest)
    digest["html"] = render_html(digest)
    return digest


def _jsonable(row: dict) -> dict:
    out = {}
    for k, v in row.items():
        if isinstance(v, Decimal):
            out[k] = float(v)
        elif isinstance(v, datetime):
            out[k] = v.isoformat()
        elif hasattr(v, "isoformat"):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out


def _money(v) -> str:
    return f"${float(v):,.0f}"


def _qty(v) -> str:
    v = float(v)
    return f"{v:,.0f}" if v == int(v) else f"{v:,.2f}"


def render_text(d: dict) -> str:
    lines = [d["subject"], ""]
    run = d["run"]
    lines.append(
        f"Recomputed {len(run['ecos'])} open ECO(s): {run['impacts_new']} new, "
        f"{run['impacts_changed']} changed, {run['impacts_voided']} voided."
    )
    if run["error"]:
        lines.append(f"ERRORS: {run['error']}")

    if d["reopened_ecos"]:
        lines += ["", "REOPENED: cleared earlier, open items again"]
        for e in d["reopened_ecos"]:
            lines.append(f"  {e['eco_number']}  {e['title']}  ({e['impacts_open']} open)")

    lines += ["", f"NEW IMPACTS ({len(d['new_impacts'])})"]
    if not d["new_impacts"]:
        lines.append("  none")
    for i in d["new_impacts"]:
        value = _money(i["exposure_value"]) + ("" if i["counts_toward_exposure"] else " demand")
        lines.append(
            f"  {i['eco_number']}  {i['impact_type_label']:<10} {i['reference_id']:<14} "
            f"{i['part_number']} rev {i['revision']}  qty {_qty(i['quantity'])}  {value}  {i['context']}"
        )

    lines += ["", f"ECOS WITH OPEN ITEMS ({len(d['open_ecos'])})"]
    for e in d["open_ecos"]:
        lines.append(
            f"  {e['eco_number']}  {e['impacts_open']}/{e['impacts_total']} open  "
            f"{_money(e['open_exposure'])} undecided of {_money(e['total_exposure'])}  "
            f"oldest {e['days_open']}d  {e['title']}"
        )
    return "\n".join(lines)


def render_html(d: dict) -> str:
    th = 'style="text-align:left;padding:4px 10px;border-bottom:1px solid #ccc"'
    td = 'style="padding:4px 10px;border-bottom:1px solid #eee"'
    tdr = 'style="padding:4px 10px;border-bottom:1px solid #eee;text-align:right"'

    def table(headers: list[str], rows: list[list[str]], right: set[int]) -> str:
        head = "".join(f"<th {th}>{escape(h)}</th>" for h in headers)
        body = "".join(
            "<tr>" + "".join(f"<td {tdr if i in right else td}>{escape(str(c))}</td>" for i, c in enumerate(r)) + "</tr>"
            for r in rows
        )
        return f'<table style="border-collapse:collapse;font:13px sans-serif">{"<tr>" + head + "</tr>"}{body}</table>'

    run = d["run"]
    parts = [
        f'<h2 style="font:600 16px sans-serif">{escape(d["subject"])}</h2>',
        f'<p style="font:13px sans-serif">Recomputed {len(run["ecos"])} open ECO(s): '
        f'{run["impacts_new"]} new, {run["impacts_changed"]} changed, {run["impacts_voided"]} voided.</p>',
    ]
    if run["error"]:
        parts.append(f'<p style="font:13px sans-serif;color:#b00">Errors: {escape(run["error"])}</p>')
    if d["reopened_ecos"]:
        parts.append('<h3 style="font:600 14px sans-serif">Reopened</h3>')
        parts.append(table(["ECO", "Title", "Open"],
                           [[e["eco_number"], e["title"], e["impacts_open"]] for e in d["reopened_ecos"]], {2}))
    parts.append(f'<h3 style="font:600 14px sans-serif">New impacts ({len(d["new_impacts"])})</h3>')
    if d["new_impacts"]:
        parts.append(table(
            ["ECO", "Type", "Reference", "Part", "Rev", "Qty", "Value", "Context"],
            [[i["eco_number"], i["impact_type_label"], i["reference_id"], i["part_number"], i["revision"],
              _qty(i["quantity"]), _money(i["exposure_value"]), i["context"]] for i in d["new_impacts"]],
            {5, 6},
        ))
    else:
        parts.append('<p style="font:13px sans-serif">None.</p>')
    parts.append(f'<h3 style="font:600 14px sans-serif">ECOs with open items ({len(d["open_ecos"])})</h3>')
    parts.append(table(
        ["ECO", "Title", "Open", "Undecided $", "Total $", "Oldest (days)"],
        [[e["eco_number"], e["title"], f'{e["impacts_open"]}/{e["impacts_total"]}', _money(e["open_exposure"]),
          _money(e["total_exposure"]), e["days_open"]] for e in d["open_ecos"]],
        {2, 3, 4, 5},
    ))
    return "\n".join(parts)
