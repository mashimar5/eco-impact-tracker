import { useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import { Alert, AlertDescription, AlertTitle } from '../lib/shadcn/alert'
import { Spinner } from '../lib/shadcn/spinner'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../lib/shadcn/tabs'
import { useListAudit } from '../hooks/backend/audit'
import { useListEcos, useRecomputeEco } from '../hooks/backend/ecos'
import { useApplyDisposition, useListDispositionOptions, useListImpacts } from '../hooks/backend/impacts'
import { useCurrentUser } from '../hooks/useCurrentUser'
import { AuditTable } from '../components/AuditTable'
import { DispositionDialog } from '../components/DispositionDialog'
import { EcoDetail } from '../components/EcoDetail'
import { EcoList } from '../components/EcoList'
import { ImpactsTable, type StatusFilter, type TypeFilter } from '../components/ImpactsTable'
import { plural } from '../utils/format'
import type { AuditEntry, DispositionOption, EcoSummary, Impact, RecomputeResult } from '../types'

// Decisions are made from these rows, so never show a cached copy.
const FRESH = { skipCache: true }

// One ECO's rows, kept together with its number so they can never appear under another ECO.
type EcoRows = { ecoNumber: string; impacts: Impact[]; audit: AuditEntry[] }

const reason = (e: unknown) => (e instanceof Error ? e.message : String(e))

export function Home() {
  const { user } = useCurrentUser()
  const ecosQuery = useListEcos()
  const optionsQuery = useListDispositionOptions()
  const impactsQuery = useListImpacts()
  const auditQuery = useListAudit()
  const apply = useApplyDisposition()
  const recompute = useRecomputeEco()

  const ecos = (ecosQuery.data ?? []) as EcoSummary[]
  const options = (optionsQuery.data ?? []) as DispositionOption[]

  const [ecoNumber, setEcoNumber] = useState<string | null>(null)
  const [rows, setRows] = useState<EcoRows | null>(null)
  const [rowsError, setRowsError] = useState<string | null>(null)
  const latestLoad = useRef(0)
  const onScreen = useRef<string | null>(null)
  const [tab, setTab] = useState('impacts')
  const [typeFilter, setTypeFilter] = useState<TypeFilter>('all')
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [dialogOpen, setDialogOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [recomputeError, setRecomputeError] = useState<{ ecoNumber: string; message: string } | null>(null)

  const loadRows = async (forEco: string) => {
    const load = ++latestLoad.current
    setRowsError(null)
    try {
      const [impacts, audit] = await Promise.all([
        impactsQuery.trigger({ ecoNumber: forEco }, FRESH),
        auditQuery.trigger({ ecoNumber: forEco }, FRESH),
      ])
      if (load !== latestLoad.current) return // a newer load has replaced this one
      if (!Array.isArray(impacts) || !Array.isArray(audit)) throw new Error('The database did not answer. Try again.')
      setRows({ ecoNumber: forEco, impacts, audit })
    } catch (e) {
      if (load === latestLoad.current) setRowsError(reason(e))
    }
  }

  useEffect(() => {
    ecosQuery.trigger(undefined, FRESH)
    optionsQuery.trigger()
    // Load once on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Start on the ECO with the most undecided money, the one an analyst would open first.
  useEffect(() => {
    if (ecoNumber === null && ecos.length > 0) {
      const first = [...ecos].sort((a, b) => b.open_exposure - a.open_exposure)[0]
      if (first) setEcoNumber(first.eco_number)
    }
  }, [ecos, ecoNumber])

  useEffect(() => {
    onScreen.current = ecoNumber
    if (!ecoNumber) return
    setSelected(new Set())
    loadRows(ecoNumber)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ecoNumber])

  const eco = ecos.find((e) => e.eco_number === ecoNumber) ?? null
  const shown = rows?.ecoNumber === ecoNumber ? rows : null
  const impacts = useMemo(() => shown?.impacts ?? [], [shown])
  const chosen = useMemo(() => impacts.filter((i) => selected.has(i.impact_id)), [impacts, selected])

  const refresh = () => {
    ecosQuery.trigger(undefined, FRESH)
    if (onScreen.current) loadRows(onScreen.current)
  }

  const save = async (disposition: string, notes: string) => {
    setSaving(true)
    setSaveError(null)
    try {
      const result = await apply.trigger(
        { impactIds: chosen.map((i) => i.impact_id), disposition, notes },
        FRESH,
      )
      if (!Array.isArray(result) || result.length === 0) {
        throw new Error('The decision was not saved. Try again.')
      }
      const label = options.find((o) => o.code === disposition)?.label ?? disposition
      toast.success(`Recorded "${label}" for ${plural(result.length, 'impact')}`)
      setDialogOpen(false)
      setSelected(new Set())
      refresh()
    } catch (e) {
      setSaveError(reason(e))
    } finally {
      setSaving(false)
    }
  }

  const runRecompute = async () => {
    if (!ecoNumber) return
    setRecomputeError(null)
    try {
      const run = (await recompute.trigger({ ecoNumber }, FRESH)) as RecomputeResult | undefined
      if (!run) throw new Error('The tracker did not answer.')
      const changes = run.impacts_new + run.impacts_changed + run.impacts_voided
      toast.success(
        changes === 0
          ? `${ecoNumber} is up to date: nothing changed in PLM or ERP`
          : `${ecoNumber}: ${run.impacts_new} new, ${run.impacts_changed} changed, ${run.impacts_voided} gone from ERP`,
      )
      refresh()
    } catch (e) {
      setRecomputeError({ ecoNumber, message: reason(e) })
    }
  }

  return (
    <div className="min-h-screen bg-background">
      <header className="border-b bg-card">
        <div className="mx-auto flex max-w-[1400px] items-center justify-between gap-4 px-6 py-4">
          <div>
            <h1 className="text-lg font-semibold">ECO Impact Tracker</h1>
            <p className="text-sm text-muted-foreground">
              What each engineering change puts at risk in ERP, and what was decided about it.
            </p>
          </div>
          {user && <span className="text-sm text-muted-foreground">{user.fullName || user.email}</span>}
        </div>
      </header>

      <main className="mx-auto grid max-w-[1400px] grid-cols-1 gap-6 px-6 py-6 lg:grid-cols-[300px_1fr]">
        <aside className="flex flex-col gap-3">
          <h2 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Active ECOs</h2>
          {ecosQuery.error && (
            <Alert variant="destructive">
              <AlertTitle>Could not load ECOs</AlertTitle>
              <AlertDescription>{ecosQuery.error}</AlertDescription>
            </Alert>
          )}
          {ecosQuery.loading && ecos.length === 0 ? (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <Spinner /> Loading…
            </div>
          ) : (
            <EcoList ecos={ecos} selected={ecoNumber} onSelect={setEcoNumber} />
          )}
        </aside>

        <div className="flex min-w-0 flex-col gap-6">
          {eco ? (
            <>
              <EcoDetail eco={eco} recomputing={recompute.loading} onRecompute={runRecompute} />
              {recomputeError?.ecoNumber === eco.eco_number && (
                <Alert variant="destructive">
                  <AlertTitle>Could not recompute {eco.eco_number}</AlertTitle>
                  <AlertDescription>
                    The numbers below are from the last sync and may be out of date. {recompute.error ?? recomputeError.message}
                  </AlertDescription>
                </Alert>
              )}
              {eco.plm_status === 'draft' && (
                <Alert>
                  <AlertTitle>Draft ECO</AlertTitle>
                  <AlertDescription>
                    These impacts are a preview: the change can still be revised before it is released in PLM.
                  </AlertDescription>
                </Alert>
              )}
              <Tabs value={tab} onValueChange={setTab}>
                <TabsList>
                  <TabsTrigger value="impacts">Impacts</TabsTrigger>
                  <TabsTrigger value="history">History{shown ? ` (${shown.audit.length})` : ''}</TabsTrigger>
                </TabsList>
                <TabsContent value="impacts" className="mt-4">
                  {!shown || rowsError ? (
                    <RowsPending error={rowsError && (impactsQuery.error ?? auditQuery.error ?? rowsError)} />
                  ) : (
                    <ImpactsTable
                      impacts={impacts}
                      typeFilter={typeFilter}
                      statusFilter={statusFilter}
                      onTypeFilter={setTypeFilter}
                      onStatusFilter={setStatusFilter}
                      selected={selected}
                      onSelectedChange={setSelected}
                      onDecide={() => {
                        setSaveError(null)
                        setDialogOpen(true)
                      }}
                    />
                  )}
                </TabsContent>
                <TabsContent value="history" className="mt-4">
                  {!shown || rowsError ? (
                    <RowsPending error={rowsError && (impactsQuery.error ?? auditQuery.error ?? rowsError)} />
                  ) : (
                    <AuditTable entries={shown.audit} options={options} />
                  )}
                </TabsContent>
              </Tabs>
              <DispositionDialog
                open={dialogOpen}
                ecoNumber={eco.eco_number}
                impacts={chosen}
                options={options}
                saving={saving}
                error={saveError && (apply.error ?? saveError)}
                onCancel={() => setDialogOpen(false)}
                onSave={save}
              />
            </>
          ) : (
            !ecosQuery.loading && (
              <p className="text-sm text-muted-foreground">No active ECOs. Run the tracker's recompute to load them.</p>
            )
          )}
        </div>
      </main>
    </div>
  )
}

function RowsPending({ error }: { error: string | null }) {
  if (error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Could not load this ECO</AlertTitle>
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    )
  }
  return (
    <div className="flex items-center gap-2 py-8 text-sm text-muted-foreground">
      <Spinner /> Loading…
    </div>
  )
}
