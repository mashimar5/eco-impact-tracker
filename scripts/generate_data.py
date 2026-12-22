"""Generate synthetic PLM and ERP data and load it into the plm and erp databases.

The product is a sensor pod: one top-level assembly, three subassemblies, three PCBAs and
40 components (three BOM levels, 47 parts). Everything the ECO stories depend on is written out
by hand below. Everything else (background stock, POs) is random, from a fixed seed, so every run
produces the same data relative to the --as-of date.

Replaces all source data and clears the app tables. Run with `make data`.
"""

from __future__ import annotations

import argparse
import os
import random
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

import psycopg

from scripts.bootstrap_db import db_url, triggers_disabled

D = Decimal

# --------------------------------------------------------------------------------------------
# PLM: parts. (part_number, description, current_revision, lifecycle_state, standard cost)
# --------------------------------------------------------------------------------------------

ASSEMBLIES = [
    ("100-0001", "SENSOR POD ASSY", "C", "production", "4850.00"),
    ("200-0010", "COMPUTE MODULE ASSY", "B", "production", "1420.00"),
    ("200-0020", "POWER DISTRIBUTION ASSY", "A", "production", "385.00"),
    ("200-0030", "CAMERA HEAD ASSY", "B", "production", "612.00"),
    ("300-0011", "PCBA, MAIN COMPUTE", "C", "production", "1095.00"),
    ("300-0021", "PCBA, POWER DISTRIBUTION", "B", "production", "214.00"),
    ("300-0031", "PCBA, CAMERA INTERFACE", "A", "production", "168.00"),
]

COMPONENTS = [
    ("410-0021", "CONN, HEADER 2X10 2.54MM AU", "B", "production", "1.42"),
    ("410-0034", "CONN, M12 8-POS PANEL MOUNT", "A", "production", "18.75"),
    ("410-0052", "CONN, USB-C RECEPTACLE", "B", "production", "0.96"),
    ("410-0088", "CONN, BOARD-TO-BOARD 40-POS", "A", "production", "3.10"),
    ("420-0115", "IC, CAN-FD TRANSCEIVER", "B", "production", "2.35"),
    ("420-0131", "IC, ETHERNET PHY 100BASE-T1", "A", "production", "6.80"),
    ("420-0144", "IC, MCU 32-BIT 512KB", "B", "production", "7.45"),
    ("420-0156", "IC, EEPROM 256KB I2C", "A", "production", "0.62"),
    ("420-0170", "MODULE, COMPUTE SOM 16GB", "B", "production", "640.00"),
    ("420-0185", "IC, GMSL2 SERIALIZER", "A", "production", "11.90"),
    ("430-0207", "CONV, DC-DC 12V-5V 6A", "B", "production", "22.90"),
    ("430-0212", "REG, LDO 3.3V 1A", "A", "production", "0.48"),
    ("430-0225", "IC, EFUSE 24V 10A", "A", "production", "3.85"),
    ("430-0238", "DIODE, TVS 33V 600W", "A", "production", "0.41"),
    ("440-0301", "CAP, CER 10UF 25V X7R 0805", "A", "production", "0.06"),
    ("440-0302", "CAP, CER 0.1UF 50V X7R 0402", "A", "production", "0.01"),
    ("440-0315", "CAP, ALUM POLY 220UF 35V", "B", "production", "0.88"),
    ("450-0401", "RES, 10K 1% 0402", "A", "production", "0.004"),
    ("450-0402", "RES, 0.005 OHM 1% 2512", "A", "production", "0.32"),
    ("460-0510", "IND, 4.7UH 8A SHIELDED", "A", "production", "0.74"),
    ("470-0601", "XTAL, 25MHZ 10PPM", "A", "production", "0.29"),
    ("480-0702", "MODULE, IMAGE SENSOR 8MP", "B", "production", "212.00"),
    ("480-0715", "LENS, M12 6MM F2.0", "A", "production", "38.50"),
    ("490-0801", "CABLE ASSY, FAKRA 0.5M", "A", "production", "14.20"),
    ("490-0812", "CABLE ASSY, POWER 18AWG 0.3M", "A", "production", "6.90"),
    ("500-0003", "HOUSING, SENSOR POD, MACHINED AL", "C", "production", "1148.00"),
    ("500-0011", "COVER, REAR, MACHINED AL", "B", "production", "236.00"),
    ("500-0024", "HEATSINK, COMPUTE", "A", "production", "64.00"),
    ("510-0042", "BRACKET, CAMERA MOUNT", "A", "production", "21.40"),
    ("510-0055", "BRACKET, PCBA MOUNT", "A", "production", "4.80"),
    ("515-0050", "WINDOW, CAMERA, AR COATED", "A", "production", "17.60"),
    ("520-0007", "O-RING, HOUSING SEAL, FKM", "B", "production", "1.85"),
    ("520-0018", "GASKET, CAMERA WINDOW", "A", "production", "2.30"),
    ("530-0101", "SCREW, M3X8 SHCS A2", "A", "production", "0.05"),
    ("530-0102", "SCREW, M4X12 SHCS A2", "A", "production", "0.09"),
    ("530-0120", "STANDOFF, M3X10 HEX", "A", "production", "0.22"),
    ("540-0031", "FAN, 40MM 12V BLOWER", "B", "production", "34.90"),
    ("550-0200", "PAD, THERMAL 1.5MM", "A", "production", "3.10"),
    ("560-0300", "LABEL, PRODUCT ID", "A", "production", "0.35"),
    ("570-0401", "VENT, EPTFE MEMBRANE", "A", "production", "2.75"),
]

PARTS = ASSEMBLIES + COMPONENTS
PART_INDEX = {p[0]: p for p in PARTS}

# --------------------------------------------------------------------------------------------
# PLM: BOMs. parent -> (revision, {child: qty}). Current revisions, plus one historical BOM.
# --------------------------------------------------------------------------------------------

BOMS = [
    ("100-0001", "C", {
        "200-0010": 1, "200-0020": 1, "200-0030": 2,          # two camera heads per pod
        "500-0003": 1, "500-0011": 1, "520-0007": 1, "530-0102": 8,
        "410-0034": 2, "490-0801": 2, "560-0300": 1, "570-0401": 1,
    }),
    ("200-0010", "B", {
        "300-0011": 1, "420-0170": 1, "500-0024": 1, "540-0031": 2,
        "550-0200": 2, "510-0055": 2, "530-0101": 4, "530-0120": 4,
    }),
    ("200-0020", "A", {
        "300-0021": 1, "490-0812": 2, "510-0055": 1, "530-0101": 4, "530-0120": 4,
    }),
    ("200-0030", "B", {
        "300-0031": 1, "480-0702": 1, "480-0715": 1, "510-0042": 1,
        "515-0050": 1, "520-0018": 1, "530-0101": 4,
    }),
    ("300-0011", "C", {
        "410-0021": 2, "410-0052": 1, "410-0088": 1, "420-0115": 2, "420-0131": 1,
        "420-0144": 1, "420-0156": 1, "430-0207": 1, "430-0212": 2, "440-0301": 24,
        "440-0302": 60, "450-0401": 40, "460-0510": 2, "470-0601": 1,
    }),
    # Rev B of the main PCBA, superseded by ECO-1039. Kept for history; where-used must ignore it
    # (it used two DC-DC converters, rev C uses one).
    ("300-0011", "B", {
        "410-0021": 2, "410-0088": 1, "420-0115": 1, "420-0131": 1, "420-0144": 1,
        "420-0156": 1, "430-0207": 2, "430-0212": 2, "440-0301": 24, "440-0302": 56,
        "450-0401": 38, "460-0510": 2, "470-0601": 1,
    }),
    ("300-0021", "B", {
        "410-0021": 1, "420-0144": 1, "430-0207": 2, "430-0225": 2, "430-0238": 4,
        "440-0301": 12, "440-0302": 20, "440-0315": 4, "450-0401": 16, "450-0402": 2,
        "460-0510": 2,
    }),
    ("300-0031", "A", {
        "410-0088": 1, "420-0185": 1, "430-0207": 1, "430-0212": 1, "440-0301": 8,
        "440-0302": 16, "450-0401": 12,
    }),
]

ENGINEERS = ["r.okafor@example.com", "s.lindqvist@example.com", "t.brennan@example.com"]

SUPPLIERS = {
    "Apex Precision Machining": ("500", "510"),
    "Northgate Electronics Supply": ("420", "440", "450", "460", "470"),
    "Kestrel Interconnect": ("410", "490"),
    "Bluewater Power Components": ("430",),
    "Harbor Fastener Co.": ("530",),
    "Lumen Optics": ("480", "515"),
    "Silverline Thermal": ("540", "550", "570"),
    "Coastal Seals & Gaskets": ("520",),
    "Printwell Labels": ("560",),
}


def supplier_for(part_number: str) -> str:
    for supplier, prefixes in SUPPLIERS.items():
        if part_number.startswith(prefixes):
            return supplier
    raise ValueError(f"no supplier for {part_number}")


def money(value: Decimal | str | float, places: str = "0.0001") -> Decimal:
    return D(str(value)).quantize(D(places), rounding=ROUND_HALF_UP)


@dataclass
class Dataset:
    as_of: date
    ecos: list[dict] = field(default_factory=list)
    affected: list[tuple] = field(default_factory=list)
    inventory: list[tuple] = field(default_factory=list)
    purchase_orders: list[tuple] = field(default_factory=list)
    po_lines: list[tuple] = field(default_factory=list)
    work_orders: list[tuple] = field(default_factory=list)


def build(as_of: date, seed: int = 1042) -> Dataset:
    rng = random.Random(seed)
    ds = Dataset(as_of=as_of)

    def day(offset: int) -> date:
        return as_of + timedelta(days=offset)

    # ----------------------------------------------------------------------------------------
    # ECOs and the stories they tell
    # ----------------------------------------------------------------------------------------
    def eco(number, title, status, originator, created, released, eff_type, eff_value, description, items):
        ds.ecos.append(dict(
            eco_number=number, title=title, status=status, originator=originator,
            created_date=day(created), released_date=day(released) if released is not None else None,
            effectivity_type=eff_type, effectivity_value=eff_value, description=description,
        ))
        for part, from_rev, to_rev in items:
            ds.affected.append((number, part, from_rev, to_rev, "revise"))

    eco("ECO-1039", "Main compute PCBA: add USB-C service port", "closed", ENGINEERS[0],
        -120, -100, "date", day(-90).isoformat(),
        "Adds a USB-C receptacle for field service access. Implemented and closed.",
        [("300-0011", "B", "C")])

    eco("ECO-1041", "Camera bracket: increase thickness 2.0 to 2.5 mm", "draft", ENGINEERS[1],
        -4, None, "date", day(45).isoformat(),
        "Vibration testing showed the 2.0 mm bracket at 82% of its fatigue limit. 2.5 mm restores "
        "margin. Drop-in replacement. Draft: under review, effectivity is proposed.",
        [("510-0042", "A", "B")])

    eco("ECO-1042", "Housing seal groove redesign: rev B failed IP67 qualification", "released", ENGINEERS[2],
        -12, -6, "date", day(-6).isoformat(),
        "Rev B housings failed IP67 immersion testing: the O-ring groove is 0.15 mm too shallow and "
        "the seal does not compress fully. Rev C deepens the groove and moves to a thicker O-ring "
        "(520-0007 rev B). Rev B housings cannot be re-machined: the wall is too thin to recut. "
        "Effective immediately.",
        [("500-0003", "B", "C"), ("520-0007", "A", "B")])

    eco("ECO-1043", "Compute fan: switch to low-noise blower (cost-down)", "released", ENGINEERS[0],
        -30, -21, "date", day(165).isoformat(),
        "Rev B blower is 4 dBA quieter and $3.30 cheaper. Same mounting, connector and airflow. "
        "Rev A is fully functional. Effectivity set ~6 months out to consume existing stock.",
        [("540-0031", "A", "B")])

    eco("ECO-1044", "Header 2x10: increase gold plating to 30 microinches", "released", ENGINEERS[1],
        -25, -16, "date", day(-14).isoformat(),
        "Raises contact plating from 15 to 30 microinches for wear margin on service connectors. "
        "Rev A meets requirements for all current applications.",
        [("410-0021", "A", "B")])

    eco("ECO-1045", "DC-DC converter 12V-5V: vendor end-of-life, qualify second source", "released",
        ENGINEERS[2], -9, -3, "serial", "SP-01250",
        "The rev A converter's manufacturer has issued an end-of-life notice (last-time buy open "
        "for 60 days). Rev B is a pin-compatible second source, qualified on all three PCBAs. "
        "Cut-in at sensor pod serial SP-01250.",
        [("430-0207", "A", "B")])

    # ----------------------------------------------------------------------------------------
    # Inventory: the stories, written out
    # ----------------------------------------------------------------------------------------
    story_inventory = [
        # ECO-1042: about $40K of rev B housings with nowhere to go
        ("500-0003", "B", "FRM-STK-C02", 22, "1148.00"),
        ("500-0003", "B", "RNO-STK-C01", 11, "1148.00"),
        ("500-0003", "B", "FRM-MRB-01", 2, "1148.00"),       # the two that failed qualification
        ("500-0003", "C", "FRM-STK-C03", 4, "1148.00"),      # first articles at the new rev
        ("520-0007", "A", "FRM-STK-B11", 700, "1.85"),
        ("520-0007", "A", "RNO-STK-B07", 500, "1.85"),
        ("520-0007", "B", "FRM-STK-B12", 300, "1.92"),
        # ECO-1043: rev A fans, about 4 months of demand, effectivity 5+ months out
        ("540-0031", "A", "FRM-STK-D01", 160, "38.20"),
        ("540-0031", "A", "FRM-STK-D02", 120, "38.20"),
        ("540-0031", "A", "RNO-STK-D01", 80, "38.20"),
        # ECO-1044: cleared last week
        ("410-0021", "A", "FRM-STK-E05", 1800, "1.38"),
        ("410-0021", "A", "RNO-STK-E02", 900, "1.38"),
        ("410-0021", "B", "FRM-STK-E06", 2000, "1.42"),
        # ECO-1045: EOL converter
        ("430-0207", "A", "FRM-STK-E14", 420, "24.60"),
        ("430-0207", "A", "RNO-STK-E09", 180, "24.60"),
        ("430-0207", "B", "FRM-STK-E15", 150, "22.90"),
        # ECO-1041 (draft)
        ("510-0042", "A", "FRM-STK-F03", 85, "21.40"),
        ("510-0042", "A", "RNO-STK-F01", 40, "21.40"),
    ]
    story_parts = {row[0] for row in story_inventory}
    for part, rev, loc, qty, cost in story_inventory:
        ds.inventory.append((part, rev, loc, D(qty), money(cost)))

    # Background stock: every other part at its current revision in 2-5 bins per site, and some
    # leftover stock at a prior revision (not covered by any open ECO).
    bins = [f"{aisle}{n:02d}" for aisle in "ABCDEFGH" for n in range(1, 21)]
    for part, _desc, rev, _state, cost in PARTS:
        if part in story_parts:
            continue
        std = D(cost)
        for site in ("FRM", "RNO"):
            for b in rng.sample(bins, rng.randint(2, 5)):
                ds.inventory.append((part, rev, f"{site}-STK-{b}", stock_qty(rng, std),
                                     money(std * D(str(rng.uniform(0.96, 1.04))))))
        if rev > "A" and rng.random() < 0.4:
            prior = chr(ord(rev) - 1)
            site = rng.choice(("FRM", "RNO"))
            ds.inventory.append((part, prior, f"{site}-MRB-0{rng.randint(2, 4)}",
                                 stock_qty(rng, std, scale=0.2), money(std)))

    # ----------------------------------------------------------------------------------------
    # Purchase orders
    # ----------------------------------------------------------------------------------------
    def po(number, supplier, ordered, lines, status="open"):
        ds.purchase_orders.append((number, supplier, status, day(ordered)))
        created = datetime.combine(day(ordered), time(16, 0), tzinfo=timezone.utc)
        for i, (part, rev, qty, price, due, line_status) in enumerate(lines, start=1):
            ds.po_lines.append((number, i, part, rev, D(qty), money(price), day(due), line_status, created))

    story_pos = [
        # ECO-1042: rev B housings still on order
        ("PO-24117", "Apex Precision Machining", -20, [("500-0003", "B", 20, "1148.00", 12, "open")]),
        ("PO-24131", "Apex Precision Machining", -9, [("500-0003", "B", 15, "1148.00", 30, "open"),
                                                       ("500-0011", "B", 15, "236.00", 30, "open")]),
        ("PO-24140", "Apex Precision Machining", -5, [("500-0003", "C", 10, "1148.00", 25, "open")]),
        ("PO-24122", "Coastal Seals & Gaskets", -18, [("520-0007", "A", 500, "1.85", 5, "open")]),
        # ECO-1043: two near-term lines to let run, one due after effectivity to amend
        ("PO-24108", "Silverline Thermal", -40, [("540-0031", "A", 100, "37.60", 21, "open"),
                                                 ("540-0031", "A", 100, "37.60", 60, "open"),
                                                 ("540-0031", "A", 150, "37.60", 200, "open")]),
        # ECO-1044
        ("PO-24112", "Kestrel Interconnect", -30, [("410-0034", "A", 200, "18.75", 10, "open"),
                                                   ("410-0021", "A", 3000, "1.38", 10, "open")]),
        ("PO-24126", "Kestrel Interconnect", -15, [("410-0021", "A", 2000, "1.38", 35, "open")]),
        # ECO-1045: one regular order, one last-time buy placed after the EOL notice
        ("PO-24119", "Bluewater Power Components", -22, [("430-0207", "A", 500, "24.60", 8, "open"),
                                                         ("430-0225", "A", 400, "3.85", 8, "open")]),
        ("PO-24135", "Bluewater Power Components", -7, [("430-0207", "A", 1000, "24.10", 45, "open")]),
        # ECO-1041 (draft)
        ("PO-24138", "Apex Precision Machining", -6, [("510-0055", "A", 300, "4.80", 28, "open"),
                                                      ("510-0042", "A", 120, "21.40", 28, "open")]),
    ]
    for number, supplier, ordered, lines in story_pos:
        po(number, supplier, ordered, lines)

    # Background POs: open lines for other parts at current revisions, plus some history.
    background = [p for p in COMPONENTS if p[0] not in story_parts]
    used = {n for n, *_ in story_pos}
    numbers = (f"PO-{n}" for n in range(24100, 24200) if f"PO-{n}" not in used)
    open_lines_target = 50 - sum(1 for line in ds.po_lines if line[7] == "open")
    while open_lines_target > 0:
        supplier = rng.choice(list(SUPPLIERS))
        candidates = [p for p in background if supplier_for(p[0]) == supplier]
        if not candidates:
            continue
        n_lines = min(open_lines_target, rng.randint(1, 3), len(candidates))
        ordered = -rng.randint(3, 60)
        lines = []
        for part, _desc, rev, _state, cost in rng.sample(candidates, n_lines):
            std = D(cost)
            lines.append((part, rev, order_qty(rng, std), money(std * D(str(rng.uniform(0.97, 1.03)))),
                          ordered + rng.randint(20, 70), "open"))
        po(next(numbers), supplier, ordered, lines)
        open_lines_target -= n_lines

    # History that the engine must ignore: received and cancelled lines on obsolete revisions,
    # and a closed PO.
    po(next(numbers), "Apex Precision Machining", -45,
       [("500-0003", "B", 10, "1148.00", -10, "received")], status="closed")
    po(next(numbers), "Silverline Thermal", -50,
       [("540-0031", "A", 200, "37.60", -5, "received"), ("550-0200", "A", 500, "3.10", -5, "received")],
       status="closed")
    po(next(numbers), "Bluewater Power Components", -35,
       [("430-0207", "A", 300, "24.60", 20, "cancelled"), ("430-0212", "A", 2000, "0.48", 20, "open")])

    # ----------------------------------------------------------------------------------------
    # Work orders: 10 open across every level of the BOM, 2 finished
    # ----------------------------------------------------------------------------------------
    for wo, part, qty, start, status in [
        ("WO-5095", "100-0001", 20, -35, "complete"),
        ("WO-5097", "300-0021", 50, -28, "closed"),
        ("WO-5101", "100-0001", 20, -4, "in_process"),
        ("WO-5102", "100-0001", 25, 21, "planned"),
        ("WO-5103", "200-0010", 30, 3, "released"),
        ("WO-5104", "200-0020", 30, 10, "planned"),
        ("WO-5105", "200-0030", 40, -2, "in_process"),
        ("WO-5106", "300-0011", 50, 7, "planned"),
        ("WO-5107", "300-0021", 50, -1, "in_process"),
        ("WO-5108", "300-0031", 60, 14, "planned"),
        ("WO-5109", "300-0011", 50, 35, "planned"),
        ("WO-5110", "200-0030", 40, 28, "planned"),
    ]:
        ds.work_orders.append((wo, part, qty, day(start), status))

    return ds


def stock_qty(rng: random.Random, std: Decimal, scale: float = 1.0) -> Decimal:
    if std < D("0.10"):
        q = rng.randint(2, 20) * 1000
    elif std < D("5"):
        q = rng.randint(1, 20) * 100
    elif std < D("50"):
        q = rng.randint(2, 40) * 10
    elif std < D("300"):
        q = rng.randint(5, 60)
    else:
        q = rng.randint(2, 18)
    return D(max(1, int(q * scale)))


def order_qty(rng: random.Random, std: Decimal) -> Decimal:
    if std < D("0.10"):
        return D(rng.choice([5000, 10000, 20000]))
    if std < D("5"):
        return D(rng.choice([500, 1000, 2000]))
    if std < D("50"):
        return D(rng.choice([100, 200, 300]))
    return D(rng.choice([10, 20, 40]))


# --------------------------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------------------------

def load(admin_url: str, plm_db: str, erp_db: str, ds: Dataset) -> None:
    with psycopg.connect(db_url(admin_url, plm_db)) as conn:
        conn.execute("TRUNCATE eco_affected_items, ecos, bom_lines, parts")
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO parts VALUES (%s, %s, %s, %s, %s)", PARTS)
            cur.executemany(
                "INSERT INTO bom_lines VALUES (%s, %s, %s, %s)",
                [(parent, rev, child, qty) for parent, rev, lines in BOMS for child, qty in lines.items()],
            )
            cur.executemany(
                """INSERT INTO ecos VALUES (%(eco_number)s, %(title)s, %(status)s, %(originator)s,
                   %(created_date)s, %(released_date)s, %(effectivity_type)s, %(effectivity_value)s,
                   %(description)s)""",
                ds.ecos,
            )
            cur.executemany("INSERT INTO eco_affected_items VALUES (%s, %s, %s, %s, %s)", ds.affected)

    with psycopg.connect(db_url(admin_url, erp_db)) as conn:
        # A reload clears the audit log, so the append-only trigger is off for this one statement.
        with triggers_disabled(conn, "app.audit_log"):
            conn.execute(
                """TRUNCATE app.audit_log, app.dispositions, app.eco_impacts, app.tracked_ecos,
                            app.recompute_runs RESTART IDENTITY"""
            )
        conn.execute("TRUNCATE erp.po_lines, erp.purchase_orders, erp.inventory, erp.work_orders")
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO erp.inventory VALUES (%s, %s, %s, %s, %s)", ds.inventory)
            cur.executemany("INSERT INTO erp.purchase_orders VALUES (%s, %s, %s, %s)", ds.purchase_orders)
            cur.executemany("INSERT INTO erp.po_lines VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)", ds.po_lines)
            cur.executemany("INSERT INTO erp.work_orders VALUES (%s, %s, %s, %s, %s)", ds.work_orders)


def describe(ds: Dataset) -> str:
    open_lines = sum(1 for line in ds.po_lines if line[7] == "open")
    open_wos = sum(1 for wo in ds.work_orders if wo[4] in ("planned", "released", "in_process"))
    bom_lines = sum(len(lines) for _, _, lines in BOMS)
    return (
        f"PLM: {len(PARTS)} parts, {bom_lines} BOM lines, {len(ds.ecos)} ECOs\n"
        f"ERP: {len(ds.inventory)} inventory records, {len(ds.purchase_orders)} POs "
        f"({open_lines} open lines of {len(ds.po_lines)}), {len(ds.work_orders)} work orders ({open_wos} open)"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today(),
                        help="the 'today' the stories are written relative to (default: today)")
    parser.add_argument("--plm-db", default="plm")
    parser.add_argument("--erp-db", default="erp")
    args = parser.parse_args()

    ds = build(args.as_of)
    load(os.environ["ADMIN_DATABASE_URL"], args.plm_db, args.erp_db, ds)
    print(describe(ds))


if __name__ == "__main__":
    main()
