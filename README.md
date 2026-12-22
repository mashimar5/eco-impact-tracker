# ECO Impact Tracker

When an engineering change order (ECO) moves a part from one revision to the next, this tool finds
everything the change touches in ERP (stock on the shelf, open purchase orders, planned builds), puts a
dollar figure on it, and records what the team decided to do about each item, with an audit trail of
who decided what and when.

It replaces a spreadsheet that a change analyst rebuilds by hand for every ECO.

![ECO-1042 in the app: $83,505 total exposure, $43,325 still undecided, and a table of affected inventory with a decision, note and author on each decided row](screenshots/1-impacts.png)

*ECO-1042, partway through review: 3 of its 12 impacts have a decision. The data is synthetic, and a
personal email address is blurred in these screenshots.*

---

## The problem

An ECO is a controlled change to a product's definition: part `500-0003` moves from rev B to rev C
because rev B failed IP67 qualification. Making that change in PLM takes minutes. The hard part is
working out what the change breaks everywhere else:

- How much rev B is on the shelf, and what do we do with it?
- Are there open purchase orders for rev B? Cancel them, amend them, or let them run?
- Which assemblies use this part, and which planned builds are affected?
- What is the total dollar exposure?

### Before: the spreadsheet

At most hardware companies the answer lives in a spreadsheet like this one, rebuilt for each ECO:

1. Export the ECO's affected items from PLM.
2. Run a where-used report in PLM. Repeat it for each parent, because the report is one level deep.
3. Export on-hand inventory, open PO lines and the work order schedule from ERP.
4. Join them in Excel with `VLOOKUP` on part number and revision.
5. Email buyers, planners and the materials manager for a decision on each row, and type their
   answers into a "Disposition" column.
6. Do it all again next week, because the exports are stale.

| Part     | Rev | Type | Ref            | Qty | Value     | Disposition       | Who / when        |
|----------|-----|------|----------------|----:|----------:|-------------------|-------------------|
| 500-0003 | B   | INV  | FRM-STK-C02    |  22 | 25,256.00 | scrap             | per Dana, email 3/4 |
| 500-0003 | B   | PO   | PO-24117 ln 1  |  20 | 22,960.00 | cancel?? check w/ buyer |             |
| 500-0003 | B   | WO   | WO-5101        |  20 |           | proceed           | (verbal)          |

What goes wrong with it:

- **It is a snapshot.** A buyer raises a PO for rev B the day after the export and nobody notices
  until the parts arrive.
- **Where-used is manual.** A part three levels down in the BOM gets missed, and so do the builds
  that consume it.
- **Decisions have no history.** "Scrap" was overwritten with "rework" at some point. By whom? Why?
- **"Done" is a judgement call.** Nobody can say for certain that every row has a decision.

### After: this tool

1. The analyst opens an ECO and sees every impact in one table, grouped by type (inventory, PO line,
   work order), with total dollar exposure at the top.
2. Impacts are computed from live data. Affected items and the multi-level where-used come from
   PLM's API; stock, POs and work orders come from ERP.
3. For each impact (or a batch of them) the analyst picks a disposition from a list that depends on
   the type, and writes a note:
   - Inventory: use as is, use up, rework, scrap, return to vendor
   - PO lines: let run, amend to new revision, cancel
   - Work orders: proceed, hold, reschedule
4. Each decision is written back to the database and recorded in the audit log, field by field:
   old value, new value, who, when.
5. An ECO is **cleared** when every impact has a disposition.
6. Every night, impacts are recomputed for all open ECOs. A digest lists anything newly surfaced
   (for example, a PO raised this week for a revision an open ECO is obsoleting), ECOs that were
   cleared but have reopened, and ECOs still carrying open items.

| Recording a decision | The audit trail it leaves |
|---|---|
| ![Decision form for two purchase order lines, with Cancel chosen and a required reason filled in](screenshots/2-record-decision.png) | ![History tab listing each changed field with when, who, old value and new value](screenshots/3-history.png) |
| One decision covers several impacts of the same type. Save stays locked until there is a reason. | One row for each changed field, written by database triggers. |

| A decision that was changed | The nightly workflow |
|---|---|
| ![History of ECO-1044, where two purchase order lines went from Let run to Amend to new revision, with both reasons kept](screenshots/4-changed-decision.png) | ![Retool workflow: 2 AM trigger, nightly check, send condition, digest email, mark as sent, and a separate failure alert](screenshots/5-nightly-workflow.png) |
| ECO-1044: "Let run" became "Amend to new revision", and both reasons are kept. | Runs the check at 2 AM, emails the digest, then confirms it was sent. A failure sends an alert. |

---

## Architecture

```
            ┌───────────────────────────┐
            │  PLM service (FastAPI)    │   source 1: parts, BOMs, ECOs
            │  database: plm            │   reachable only over HTTP + API key
            └────────────┬──────────────┘
                         │ REST: /ecos, /ecos/{n}/affected-items,
                         │       /parts/{pn}/where-used  (recursive CTE)
            ┌────────────▼──────────────┐
            │  Tracker service (FastAPI)│   impact engine: PLM API + ERP SQL
            │  POST /ecos/{n}/recompute │   → upserts app.eco_impacts
            │  POST /jobs/nightly       │   → recompute all + digest
            │  POST /jobs/nightly/      │
            │       {run_id}/sent       │   → digest delivered
            └────────────┬──────────────┘
                         │ SQL
            ┌────────────▼──────────────┐
            │  Postgres database: erp   │
            │   schema erp  (source 2: inventory, POs, work orders; read-only to the app)
            │   schema app  (eco_impacts, dispositions, audit_log, views, apply_disposition())
            └────────────▲──────────────┘
                         │ SQL (views + one function)        REST (recompute, nightly)
            ┌────────────┴──────────────┐            ┌──────────────────────────┐
            │  Retool app               │            │  Retool Workflow (02:00) │
            │  ECO list, impact table,  │            │  POST /jobs/nightly →    │
            │  decision dialog, history │            │  email digest → mark sent│
            └───────────────────────────┘            └──────────────────────────┘
```

### How the four requirements are met

| Requirement | How |
|---|---|
| **Integration across two separate systems** | PLM and ERP are separate Postgres databases. Postgres cannot join across databases, and the tracker's database role is not allowed to connect to `plm` (a test checks this). Everything it knows about parts, BOMs and ECOs comes over HTTP from the PLM service, which needs an API key. The join happens in the engine, as it would against Arena or Windchill. |
| **Write-back** | Analysts write dispositions from Retool through one database function, `app.apply_disposition()`. It checks the disposition is valid for the impact type, requires a note, upserts the decision and updates the impact's status, all in one transaction. It accepts one impact or a batch. |
| **Audit trail** | Row triggers on `eco_impacts` and `dispositions` write one `audit_log` row for each changed field (old value, new value, who, when). Because this happens in the database, the UI cannot skip it. The Retool role has `EXECUTE` on the function and `SELECT` on the views, and no `INSERT`, `UPDATE` or `DELETE` on any table. `audit_log` is append-only. Changes made by the nightly recompute are logged as `system:recompute`. |
| **A clear manual "before"** | See [Before: the spreadsheet](#before-the-spreadsheet). |

### The core computation

Given an ECO that moves part P from rev A to rev B, the engine ([`tracker/engine.py`](tracker/engine.py)) does this:

1. Calls `GET /ecos/{n}/affected-items` on the PLM service.
2. Finds ERP inventory of P at rev A. Each bin is an **inventory impact**, valued at
   `quantity × unit_cost`.
3. Finds open PO lines for P at rev A. Each is a **PO impact**, valued at `quantity × unit_price`.
4. Calls `GET /parts/{P}/where-used` on the PLM service. This is a recursive CTE over `bom_lines`
   that walks up to the top-level assembly, following only each parent's *current* revision and
   multiplying quantity-per along every path.
5. Finds open work orders (planned, released, in process) for any of those assemblies. Each is a
   **build impact**, valued at `WO qty × extended qty-per × standard cost`.
6. Upserts every impact by its natural key `(eco, type, reference, part)`. New ones open, changed
   ones update, and open ones that no longer exist in ERP are voided. All of this is logged.

The where-used query, from [`plm_service/main.py`](plm_service/main.py):

```sql
WITH RECURSIVE where_used AS (
    SELECT b.parent_part, b.parent_revision, 1 AS level,
           b.quantity::numeric AS qty_per,
           ARRAY[b.child_part, b.parent_part] AS path
    FROM bom_lines b
    JOIN parts p ON p.part_number = b.parent_part
                AND p.current_revision = b.parent_revision      -- current BOMs only
    WHERE b.child_part = %(part)s
  UNION ALL
    SELECT b.parent_part, b.parent_revision, w.level + 1,
           w.qty_per * b.quantity,                              -- extended quantity
           w.path || b.parent_part
    FROM where_used w
    JOIN bom_lines b ON b.child_part = w.parent_part
    JOIN parts p ON p.part_number = b.parent_part
                AND p.current_revision = b.parent_revision
    WHERE w.level < %(max_depth)s
      AND NOT b.parent_part = ANY(w.path)                       -- cycle guard
)
SELECT ... GROUP BY parent_part ...   -- one row per assembly, qty summed across paths
```

---

## The demo data

The data is synthetic and generated by [`scripts/generate_data.py`](scripts/generate_data.py) from a
fixed seed. It is shaped like a real product: a sensor pod with one top-level assembly, three
subassemblies, three PCBAs and 40 components. That makes three BOM levels and 47 parts. Part numbers
follow a class scheme (`1xx` top level, `2xx` subassembly, `3xx` PCBA, `4xx` electrical, `5xx`
mechanical) and revisions run A to C. There are 304 inventory records across two sites (Fremont
`FRM`, Reno `RNO`), 51 open PO lines, and 12 work orders, 10 of them open. The data also contains
things the engine must ignore: a superseded PCBA revision's BOM, received and cancelled PO lines,
finished work orders, and an ECO that is already closed.

Each of the five ECOs tells a small story:

| ECO | Status | Change | What the analyst sees |
|---|---|---|---|
| **ECO-1041** | draft | Camera bracket `510-0042` A→B: thicker for vibration margin | A preview of impacts before release. |
| **ECO-1042** | released, effective now | Housing `500-0003` B→C and O-ring `520-0007` A→B: rev B failed IP67 qualification | **About $40K of rev B housings on the shelf with no rework path: scrap.** Open POs for rev B to cancel or amend, and an in-process build to hold. |
| **ECO-1043** | released, effective in 6 months | Fan `540-0031` A→B: quieter, cheaper, interchangeable | Large rev A stock and open POs, but the effectivity date is far out and rev A works. **The obvious answer is use up and let run**, except for the one PO line promised after the effectivity date, which should be amended. |
| **ECO-1044** | released, **cleared** | Header `410-0021` A→B: plating spec | Every impact was dispositioned last week, and the audit log shows one decision being changed. Run the "new PO" scenario and the nightly job reopens it. |
| **ECO-1045** | released, serial effectivity | DC-DC converter `430-0207` A→B: vendor end-of-life | **The part is used in three different PCBAs**, one in each subassembly. Where-used fans out through all three branches to the top level, so it surfaces work orders at every level. |

---

## Design decisions

- **Build exposure is shown but not added to the total.** A work order that consumes rev A parts
  draws on the same inventory and POs that are already counted. Adding the two together would count
  the same dollars twice. The ECO's total exposure is inventory plus open POs, and build demand is
  reported beside it.
- **The audit trail lives in the database.** Putting it in Retool event handlers would mean every new
  write path has to remember to log. Triggers plus a locked-down role make it impossible to forget.
- **Impacts are reconciled, not regenerated.** Recomputing never deletes. An impact keeps its ID and
  its disposition across nightly runs. If an open impact vanishes from ERP (the stock was consumed,
  the PO was closed), it becomes `void`. If a dispositioned one vanishes, it stays dispositioned,
  because usually that means the decision was carried out.
- **The engine is Python, not Retool JavaScript.** The "Recompute" button and the nightly workflow
  call the same endpoint, so there is one implementation, and it has tests.
- **Where-used follows current revisions only.** Old revisions of a parent assembly keep their BOM
  lines for history, but nobody builds them any more. The tests check this.
- **The ECO header is cached.** The engine keeps a snapshot of each ECO header (title, status,
  effectivity) in `app.tracked_ecos` when it syncs. The summary view is then plain SQL, and every
  computation records what PLM said at the time.
- **Failures are contained and visible.** PLM is read before any database transaction opens, so
  a slow PLM never holds locks. One ECO failing does not stop the nightly run. If PLM is down,
  the endpoint returns 502 with the reason and the run is recorded as failed. The workflow's
  error handler turns that into an email.
- **"New" means new since the last digest that was sent.** Finishing the nightly check and
  delivering its email are separate steps, and either can fail. The workflow confirms delivery
  afterwards, and only then does the next digest start from that point. If an email fails, its news
  is in the next digest: it can be repeated, but not lost.

## Deliberately out of scope

- Approval routing or multi-step workflow on dispositions
- Creating ECOs (they originate in PLM)
- BOMs deeper than three levels (the CTE handles any depth; the data does not go deeper)
- Authentication beyond what Retool provides (the services use a shared API key)
- Charts and visualizations
- Acting on a disposition in ERP, such as actually cancelling the PO. The tool records the decision;
  the buyer executes it.

---

## Running it locally

Requires Postgres 14+ and Python 3.11+ (or Docker; see below).

```bash
cp .env.example .env              # edit PG connection settings if needed
make install                      # Python venv + dependencies (uses uv)
make db                           # create the plm and erp databases, roles, schemas
make data                         # generate synthetic PLM + ERP data
make plm                          # terminal 1: PLM service on :8001
make tracker                      # terminal 2: tracker service on :8000
make seed                         # first recompute + decision history (needs the PLM service up)
make test                         # 39 tests, in throwaway databases on a local Postgres
```

Then try the integration end to end:

```bash
# recompute one ECO
curl -s -X POST localhost:8000/ecos/ECO-1042/recompute -H "X-API-Key: dev-tracker-key"

# a buyer raises a PO for an obsoleted revision...
make scenario-new-po

# ...and the nightly job catches it and reopens ECO-1044
curl -s -X POST localhost:8000/jobs/nightly -H "X-API-Key: dev-tracker-key" | jq -r .text
```

The services document themselves at `localhost:8001/docs` (PLM) and `localhost:8000/docs`
(tracker).

`docker compose up` runs Postgres (on port 55432), both services and the setup and seed steps
together. Every `up` starts from fresh data.

## Running it with Retool

Retool runs in the cloud, so it needs a database and an API it can reach. This setup uses Neon for
Postgres and ngrok for the tracker API; both have free plans.

```bash
neon link                         # choose your Neon project
neon env pull                     # writes its connection string to .env
make env-hosted                   # strong role passwords and API keys, saved in .env
make db && make data              # creates plm and erp on Neon. Drops them first if they exist.
make plm                          # terminal 1
make tracker                      # terminal 2
make tunnel                       # terminal 3: public address for the tracker (ngrok)
make seed
```

Then create the three Retool resources and push the app, as described in
[`retool/README.md`](retool/README.md). The tracker is reachable only while the services and the
tunnel are running, so Recompute and the nightly workflow need this machine awake.

`make test` never touches a hosted database: it resets role passwords to the local defaults, so it
only runs against Postgres on this machine (`TEST_ADMIN_DATABASE_URL`).

The app is React and TypeScript in [`retool/app/`](retool/app/), and a test runs its SQL as the
Retool database role. Retool holds no business logic of its own: the app reads views, writes
through one function and calls one endpoint. The workflow runs the nightly check, emails the digest
and tells the tracker it was sent.

## Repository layout

```
db/plm/            PLM database schema and grants
db/erp/            ERP schema; app schema (impacts, dispositions, audit trigger, views,
                   apply_disposition); grants for the tracker and Retool roles
plm_service/       FastAPI stand-in for PLM: parts, BOMs, where-used, ECOs
tracker/           impact engine, PLM client, nightly digest, FastAPI service, CLI
scripts/           database bootstrap, hosted settings, synthetic data, demo seed and scenario
retool/            app/ is the Retool app's code; README covers setup and the workflow
screenshots/       images used in this README
tests/             where-used, engine reconciliation, dispositions and audit, role
                   permissions, nightly digest, the Retool app's SQL
```

## What I'd add next

- Recognise when a disposition goes stale: flag a "scrap 35 units" decision when the quantity has
  since grown to 50.
- Push decided PO actions to ERP as change requests rather than leaving them for the buyer to key in.
- Use effectivity in the calculation: for a serial cut-in, only work orders building units past the
  cut-in serial need rev B.
