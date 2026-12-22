# Retool: app and nightly workflow

Retool is the UI and the scheduler. It holds no business logic. The app reads three views and one
lookup table, writes through one database function, and calls one endpoint. The workflow runs the
nightly check, emails the digest and tells the tracker it was sent.

The app is code: React and TypeScript in [`app/`](app/), checked and pushed with the
[Retool CLI](https://docs.retool.com/build/apps/guides/create/cli).

## 1. Resources

| Name | Type | Settings |
|---|---|---|
| `eco_erp` | PostgreSQL | Database `erp`, user `eco_retool`, SSL on. Password: `ECO_RETOOL_PASSWORD`. This role can read the `app.v_*` views and `app.disposition_options`, and run `app.apply_disposition()`. It cannot write any table. |
| `eco_tracker_api` | REST API | Base URL: the tracker's public address. Header `X-API-Key`: `TRACKER_API_KEY`. |
| `digest_email` | SMTP | The mailbox that sends the digest. For Gmail: `smtp.gmail.com`, port 465, and an app password. Used only by the workflow. |

Secrets are typed into Retool by a person and never appear in the code. The app does not call the
PLM service: PLM data reaches Retool through the tracker, so the integration lives in one place.

On Neon, use the pooled host (`ep-...-pooler...`). It keeps client connections open when the free
database goes to sleep.

## 2. The app: "ECO Impact Tracker"

```
┌───────────────────────────────────────────────────────────────────────────────────────┐
│ ECO Impact Tracker                                                       Signed-in user│
├──────────────────────────┬────────────────────────────────────────────────────────────┤
│ ACTIVE ECOS              │ ECO-1042  11 open                 [Recompute from PLM+ERP] │
│ ECO-1041  Draft          │ title, description, effectivity, 500-0003 B→C ...          │
│ ECO-1042  11 open        │ ┌──────────┐┌───────────┐┌───────────────┐┌─────────────┐  │
│ ECO-1043  9 open         │ │ Total    ││ Still     ││ Builds        ││ Oldest open │  │
│ ECO-1044  Cleared        │ │ exposure ││ undecided ││ affected      ││ impact      │  │
│ ECO-1045  14 open        │ └──────────┘└───────────┘└───────────────┘└─────────────┘  │
│                          │ [Impacts] [History]                                        │
│                          │ type filter · status filter          [Record decision (2)] │
│                          │ ☐ Inventory  FRM-STK-C02  500-0003 rev B  22  $25,256      │
│                          │ ☐ PO line    PO-24117/1   500-0003 rev B  20  $22,960      │
└──────────────────────────┴────────────────────────────────────────────────────────────┘
```

It opens on the ECO with the most undecided money.

Live at <https://mashimaro--eco-impact-tracker.retool.app>. It asks for a Retool sign-in, and only
people with access to it in the Retool organization can open it.

| Server function | Does |
|---|---|
| [`listEcos`](app/backend/ecos/listEcos.ts) | Active ECOs with their exposure roll-up |
| [`listImpacts`](app/backend/impacts/listImpacts.ts) | Every impact on one ECO |
| [`listDispositionOptions`](app/backend/impacts/listDispositionOptions.ts) | The decisions allowed for each impact type |
| [`listAudit`](app/backend/audit/listAudit.ts) | Who changed what on one ECO, newest first |
| [`applyDisposition`](app/backend/impacts/applyDisposition.ts) | **Write.** Records one decision for one or more impacts |
| [`recomputeEco`](app/backend/ecos/recomputeEco.ts) | Calls the tracker's `POST /ecos/{n}/recompute` |

- **The actor comes from the session.** `applyDisposition` takes the name for the audit trail from
  the signed-in Retool user on the server. The page cannot supply it.
- **Retool does not see `applyDisposition` as a write.** Its analyzer reads
  `SELECT ... FROM app.apply_disposition(...)` as a read, so it does not ask for approval before
  publishing. The protection is in the database: the role's grants, and the function's own checks.
- **Rows always belong to the ECO in the heading.** The page keeps an ECO's impacts and history
  together with its number and ignores replies that arrive late, so nobody can decide on another
  ECO's rows. [`Home.test.tsx`](app/frontend/pages/Home.test.tsx) covers this.
- **The SQL is tested as shipped.** [`tests/test_retool_app.py`](../tests/test_retool_app.py) reads
  the queries out of these files and runs them as the `eco_retool` role.

### Changing it

```bash
cd retool/app
pnpm install
pnpm exec vitest run --project frontend   # screen tests
retool check                       # types, rules and a production build
retool push --wait -m "What changed"   # private preview link
retool publish --identifier eco-impact-tracker   # live for your organization
```

These commands need a checkout linked to Retool. Cloning this repository gives you the app's source
to read, without the files Retool generates (its UI components, hooks and build settings), so the
app does not build or run its screen tests from a plain clone.

On the machine where the app was built, `retool/app` is both: its files are tracked here, and it
keeps its own `.git` linked to Retool. Commit in both places after a change.

### What an analyst does

1. Open ECO-1042. On freshly seeded data it shows $83,505 total exposure, with 11 of 12 impacts open.
2. Filter to Inventory, select the two open rev B housing bins and choose **Record decision** →
   Scrap. Note: "Rev B failed IP67; wall too thin to re-machine."
3. Filter to PO lines: cancel the rev B housing lines, amend the O-ring line.
4. Filter to Work orders: hold WO-5101 (in process with rev B housings) and proceed with WO-5102
   (it starts after the rev C parts arrive).
5. The ECO shows **Cleared**. The History tab lists every decision under the user's email.

## 3. The workflow: "ECO impact nightly"

Built in Retool's workflow editor; the CLI does not cover workflows.

| Block | Type | Configuration |
|---|---|---|
| `startTrigger` | Schedule | Every day at 2:00 AM, Pacific time |
| `runNightly` | Resource query, `eco_tracker_api` | `POST /jobs/nightly`. Timeout 120,000 ms, 0 retries. |
| `shouldSend` | Branch | `runNightly.data.has_news \|\| runNightly.data.open_ecos.length > 0` |
| `sendDigest` | Resource query, `digest_email` | To: the change analysts' list. Subject: `{{ runNightly.data.subject }}`. HTML body: `{{ runNightly.data.html }}` |
| `markSent` | Resource query, `eco_tracker_api` | After `sendDigest`: `POST /jobs/nightly/{{ runNightly.data.run.run_id }}/sent`. 3 retries, 5 seconds apart. |
| `alertFailure` | Resource query, `digest_email`, set as the global error handler | Same recipients. Says the check did not finish and includes `workflowContext.currentRun.error`. |

- **Timeout.** A run over Neon and ngrok takes about 7 seconds, close to Retool's 10-second default.
- **Nothing is lost if an email fails.** The digest covers everything since the last one that was
  sent, and `markSent` is what records that. If any step before it fails, run the workflow again, or
  wait for the next night: the same news is still in the digest. If only `markSent` fails, the next
  digest repeats some news.
- **Retries.** `markSent` is safe to repeat, so it retries. `runNightly` does not: a failure should
  reach a person through `alertFailure`.
- **Email.** Retool's built-in email leaves the Free plan on January 1, 2027, so the digest goes
  through an SMTP resource instead.
- **Failures.** A failed nightly run is itself news, so `alertFailure` emails about it. In Retool,
  *Add global error handler* turns the block you pick into the handler; it does not add a new one.

The schedule only fires once its switch is on and the workflow is published.

What the digest contains:

```
ECO impact digest 2026-12-20: 1 new impact(s), 1 reopened, 5 ECO(s) with open items

Recomputed 5 open ECO(s): 1 new, 0 changed, 0 voided.

REOPENED: cleared earlier, open items again
  ECO-1044  Header 2x10: increase gold plating to 30 microinches  (1 open)

NEW IMPACTS (1)
  ECO-1044  PO line    PO-24141/1     410-0021 rev A  qty 2,500  $3,450  Kestrel Interconnect · due 2027-01-19

ECOS WITH OPEN ITEMS (5)
  ECO-1042  11/12 open  $81,209 undecided of $83,505  oldest 5d  Housing seal groove redesign: rev B failed IP67 qualification
  ...
```

The tracker also exposes `python -m tracker nightly`, so the job can run from cron or CI without
Retool. Add `--mark-sent` when something delivers the output, such as cron's own email.

A database created before `markSent` existed needs
[`db/erp/004_digest_delivery.sql`](../db/erp/004_digest_delivery.sql) applied once. It only adds two
columns. `make db` already includes it.
