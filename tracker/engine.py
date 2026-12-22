"""The impact engine: joins PLM (over HTTP) with ERP (over SQL) and reconciles app.eco_impacts.

For each ECO:
  1. Read the ECO and its affected items from PLM, and the where-used of each affected part.
  2. In ERP, find stock and open PO lines at the superseded revision, and open work orders for
     every assembly that consumes the part.
  3. Reconcile against the impacts already stored: insert new ones, update changed ones, void open
     ones that no longer exist in ERP. Impact IDs and dispositions survive every recompute.

All PLM reads happen before the database transaction opens, so a slow PLM never holds locks.
Connections passed in must be in autocommit mode; the engine manages its own transactions.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from tracker.plm_client import PLMClient, PLMError, PLMNotFound, PLMUnavailable

log = logging.getLogger(__name__)

OPEN_ECO_STATUSES = ("draft", "in_review", "released")
OPEN_WO_STATUSES = ("planned", "released", "in_process")
SYSTEM_ACTOR = "system:recompute"


@dataclass
class Impact:
    impact_type: str          # inventory | po_line | work_order
    reference_id: str
    part_number: str
    revision: str
    quantity: Decimal
    unit_cost: Decimal
    detail: dict

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.impact_type, self.reference_id, self.part_number)


@dataclass
class PlmSnapshot:
    """Everything the engine needs from PLM for one ECO."""
    eco: dict                                   # header + affected_items
    where_used: dict[str, list[dict]]           # affected part -> consuming assemblies


@dataclass
class EcoResult:
    eco_number: str
    new: int = 0
    changed: int = 0
    voided: int = 0
    unchanged: int = 0
    error: str | None = None
    error_kind: str | None = None               # not_found | plm_unavailable | error


@dataclass
class RunResult:
    run_id: int
    run_type: str
    started_at: datetime
    finished_at: datetime | None = None
    ecos: list[EcoResult] = field(default_factory=list)
    error: str | None = None

    @property
    def new(self) -> int:
        return sum(e.new for e in self.ecos)

    @property
    def changed(self) -> int:
        return sum(e.changed for e in self.ecos)

    @property
    def voided(self) -> int:
        return sum(e.voided for e in self.ecos)

    def as_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "run_type": self.run_type,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "impacts_new": self.new,
            "impacts_changed": self.changed,
            "impacts_voided": self.voided,
            "error": self.error,
            "ecos": [asdict(e) for e in self.ecos],
        }


# ---------------------------------------------------------------------------------------------
# PLM side
# ---------------------------------------------------------------------------------------------

def fetch_plm_snapshot(plm: PLMClient, eco_number: str) -> PlmSnapshot:
    eco = plm.get_eco(eco_number)
    where_used = {
        item["part_number"]: plm.where_used(item["part_number"])
        for item in eco["affected_items"]
        if item["change_type"] == "revise"
    }
    return PlmSnapshot(eco=eco, where_used=where_used)


# ---------------------------------------------------------------------------------------------
# ERP side
# ---------------------------------------------------------------------------------------------

INVENTORY_SQL = """
    SELECT location, quantity_on_hand, unit_cost
    FROM erp.inventory
    WHERE part_number = %s AND revision = %s AND quantity_on_hand > 0
    ORDER BY location
"""

PO_LINES_SQL = """
    SELECT l.po_number, l.line_number, l.quantity, l.unit_price, l.promised_date, l.created_at,
           p.supplier, p.order_date
    FROM erp.po_lines l
    JOIN erp.purchase_orders p ON p.po_number = l.po_number
    WHERE l.part_number = %s AND l.revision = %s
      AND l.status = 'open' AND p.status = 'open'
    ORDER BY l.po_number, l.line_number
"""

WORK_ORDERS_SQL = """
    SELECT wo_number, parent_part, quantity, planned_start, status
    FROM erp.work_orders
    WHERE parent_part = ANY (%s) AND status = ANY (%s)
    ORDER BY wo_number
"""


def find_impacts(conn: Connection, snapshot: PlmSnapshot) -> list[Impact]:
    impacts: list[Impact] = []
    with conn.cursor(row_factory=dict_row) as cur:
        for item in snapshot.eco["affected_items"]:
            if item["change_type"] != "revise":
                continue
            part, rev = item["part_number"], item["from_revision"]

            for row in cur.execute(INVENTORY_SQL, (part, rev)).fetchall():
                impacts.append(Impact(
                    "inventory", row["location"], part, rev, row["quantity_on_hand"], row["unit_cost"],
                    {"location": row["location"], "site": row["location"].split("-")[0]},
                ))

            for row in cur.execute(PO_LINES_SQL, (part, rev)).fetchall():
                impacts.append(Impact(
                    "po_line", f"{row['po_number']}/{row['line_number']}", part, rev,
                    row["quantity"], row["unit_price"],
                    {
                        "po_number": row["po_number"],
                        "line_number": row["line_number"],
                        "supplier": row["supplier"],
                        "order_date": row["order_date"].isoformat(),
                        "promised_date": row["promised_date"].isoformat(),
                        "line_created_at": row["created_at"].isoformat(),
                    },
                ))

            assemblies = {a["part_number"]: a for a in snapshot.where_used.get(part, [])}
            if not assemblies:
                continue
            standard_cost = Decimal(str(item["unit_cost"]))
            rows = cur.execute(WORK_ORDERS_SQL, (list(assemblies), list(OPEN_WO_STATUSES))).fetchall()
            for row in rows:
                assembly = assemblies[row["parent_part"]]
                qty_per = Decimal(str(assembly["qty_per"]))
                impacts.append(Impact(
                    "work_order", row["wo_number"], part, rev, row["quantity"] * qty_per, standard_cost,
                    {
                        "assembly": assembly["part_number"],
                        "assembly_description": assembly["description"],
                        "assembly_revision": assembly["revision"],
                        "level": assembly["level"],
                        "qty_per": float(qty_per),
                        "wo_quantity": row["quantity"],
                        "wo_status": row["status"],
                        "planned_start": row["planned_start"].isoformat(),
                        "paths": assembly["paths"],
                    },
                ))
    return impacts


# ---------------------------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------------------------

def upsert_eco_header(conn: Connection, eco: dict) -> None:
    affected = [
        {k: item[k] for k in ("part_number", "description", "from_revision", "to_revision")}
        for item in eco.get("affected_items", [])
    ]
    conn.execute(
        """
        INSERT INTO app.tracked_ecos (eco_number, title, plm_status, originator, effectivity_type,
                                      effectivity_value, released_date, description, affected_items,
                                      last_synced_at)
        VALUES (%(eco_number)s, %(title)s, %(status)s, %(originator)s, %(effectivity_type)s,
                %(effectivity_value)s, %(released_date)s, %(description)s, %(affected)s, now())
        ON CONFLICT (eco_number) DO UPDATE SET
            title = excluded.title, plm_status = excluded.plm_status, originator = excluded.originator,
            effectivity_type = excluded.effectivity_type, effectivity_value = excluded.effectivity_value,
            released_date = excluded.released_date, description = excluded.description,
            affected_items = excluded.affected_items, last_synced_at = excluded.last_synced_at
        """,
        {**eco, "affected": Jsonb(affected)},
    )


def reconcile(conn: Connection, eco_number: str, impacts: list[Impact], run_id: int) -> EcoResult:
    result = EcoResult(eco_number)
    with conn.cursor(row_factory=dict_row) as cur:
        existing = {
            (r["impact_type"], r["reference_id"], r["part_number"]): r
            for r in cur.execute(
                """SELECT impact_id, impact_type, reference_id, part_number, quantity, unit_cost, status
                   FROM app.eco_impacts WHERE eco_number = %s""",
                (eco_number,),
            ).fetchall()
        }

        for imp in impacts:
            old = existing.get(imp.key)
            if old is None:
                cur.execute(
                    """INSERT INTO app.eco_impacts (eco_number, impact_type, reference_id, part_number,
                           revision, quantity, unit_cost, detail, first_seen_run_id, last_seen_run_id)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (eco_number, imp.impact_type, imp.reference_id, imp.part_number, imp.revision,
                     imp.quantity, imp.unit_cost, Jsonb(imp.detail), run_id, run_id),
                )
                result.new += 1
                continue

            material = (
                old["quantity"] != imp.quantity
                or old["unit_cost"] != imp.unit_cost
                or old["status"] == "void"
            )
            cur.execute(
                """UPDATE app.eco_impacts
                   SET revision = %s, quantity = %s, unit_cost = %s, detail = %s,
                       status = CASE WHEN status = 'void' THEN 'open' ELSE status END,
                       last_seen_at = now(), last_seen_run_id = %s
                   WHERE impact_id = %s""",
                (imp.revision, imp.quantity, imp.unit_cost, Jsonb(imp.detail), run_id, old["impact_id"]),
            )
            if material:
                result.changed += 1
            else:
                result.unchanged += 1

        found = {imp.key for imp in impacts}
        gone = [r["impact_id"] for k, r in existing.items() if k not in found and r["status"] == "open"]
        if gone:
            cur.execute("UPDATE app.eco_impacts SET status = 'void' WHERE impact_id = ANY (%s)", (gone,))
        result.voided = len(gone)
    return result


def recompute_one(conn: Connection, plm: PLMClient, eco_number: str, run_id: int) -> EcoResult:
    try:
        snapshot = fetch_plm_snapshot(plm, eco_number)
    except PLMNotFound as exc:
        return EcoResult(eco_number, error=str(exc), error_kind="not_found")
    except PLMUnavailable as exc:
        return EcoResult(eco_number, error=str(exc), error_kind="plm_unavailable")
    except PLMError as exc:
        return EcoResult(eco_number, error=str(exc), error_kind="error")

    try:
        with conn.transaction():
            # One recompute per ECO at a time; a second caller waits rather than double-inserting.
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('eco_recompute:' || %s))", (eco_number,))
            conn.execute("SELECT set_config('app.actor', %s, true)", (SYSTEM_ACTOR,))
            upsert_eco_header(conn, snapshot.eco)
            impacts = find_impacts(conn, snapshot)
            return reconcile(conn, eco_number, impacts, run_id)
    except Exception as exc:  # one bad ECO must not stop the nightly run
        log.exception("recompute failed for %s", eco_number)
        return EcoResult(eco_number, error=str(exc), error_kind="error")


def recompute(
    conn: Connection,
    plm: PLMClient,
    eco_numbers: list[str] | None = None,
    run_type: str = "manual",
    cleared_before: list[str] | None = None,
) -> RunResult:
    """Recompute the given ECOs, or every open ECO in PLM when eco_numbers is None.

    cleared_before (nightly runs) is saved with the run before any work starts, so a run that is
    cut short still leaves a record of which ECOs it could have reopened.
    """
    with conn.transaction():
        row = conn.execute(
            """INSERT INTO app.recompute_runs (run_type, cleared_before) VALUES (%s, %s)
               RETURNING run_id, started_at""",
            (run_type, cleared_before or []),
        ).fetchone()
    run = RunResult(run_id=row[0], run_type=run_type, started_at=row[1])

    try:
        targets = eco_numbers if eco_numbers is not None else _open_ecos(conn, plm)
        for eco_number in targets:
            run.ecos.append(recompute_one(conn, plm, eco_number, run.run_id))
    except PLMError as exc:
        run.error = str(exc)

    errors = [f"{e.eco_number}: {e.error}" for e in run.ecos if e.error]
    if errors and run.error is None:
        run.error = "; ".join(errors)
    with conn.transaction():
        run.finished_at = conn.execute(
            """UPDATE app.recompute_runs
               SET finished_at = clock_timestamp(), eco_numbers = %s, impacts_new = %s,
                   impacts_changed = %s, impacts_voided = %s, error = %s
               WHERE run_id = %s RETURNING finished_at""",
            ([e.eco_number for e in run.ecos], run.new, run.changed, run.voided, run.error, run.run_id),
        ).fetchone()[0]
    return run


def _open_ecos(conn: Connection, plm: PLMClient) -> list[str]:
    """Open ECO numbers from PLM. Also records closures of ECOs we were tracking."""
    ecos = plm.list_ecos()
    tracked = {r[0] for r in conn.execute("SELECT eco_number FROM app.tracked_ecos").fetchall()}
    with conn.transaction():
        for eco in ecos:
            if eco["eco_number"] in tracked and eco["status"] not in OPEN_ECO_STATUSES:
                conn.execute(
                    "UPDATE app.tracked_ecos SET plm_status = %s, last_synced_at = now() WHERE eco_number = %s",
                    (eco["status"], eco["eco_number"]),
                )
    return [e["eco_number"] for e in ecos if e["status"] in OPEN_ECO_STATUSES]
