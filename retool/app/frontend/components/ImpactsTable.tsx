import { Badge } from '../lib/shadcn/badge'
import { Button } from '../lib/shadcn/button'
import { Checkbox } from '../lib/shadcn/checkbox'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '../lib/shadcn/table'
import { ToggleGroup, ToggleGroupItem } from '../lib/shadcn/toggle-group'
import { cn } from '../lib/shadcn/utils'
import { day, IMPACT_TYPE_LABEL, money, plural, quantity, when } from '../utils/format'
import type { Impact, ImpactType } from '../types'

export type TypeFilter = 'all' | ImpactType
export type StatusFilter = 'all' | 'open' | 'dispositioned'

type Props = {
  impacts: Impact[]
  typeFilter: TypeFilter
  statusFilter: StatusFilter
  onTypeFilter: (f: TypeFilter) => void
  onStatusFilter: (f: StatusFilter) => void
  selected: Set<number>
  onSelectedChange: (ids: Set<number>) => void
  onDecide: () => void
}

export function visibleImpacts(impacts: Impact[], type: TypeFilter, status: StatusFilter): Impact[] {
  return impacts.filter(
    (i) => (type === 'all' || i.impact_type === type) && (status === 'all' || i.status === status),
  )
}

export function ImpactsTable(props: Props) {
  const { impacts, typeFilter, statusFilter, selected, onSelectedChange } = props
  const rows = visibleImpacts(impacts, typeFilter, statusFilter)
  const selectable = rows.filter((r) => r.status !== 'void')
  const chosen = impacts.filter((i) => selected.has(i.impact_id))
  const chosenTypes = new Set(chosen.map((i) => i.impact_type))
  const allChecked = selectable.length > 0 && selectable.every((r) => selected.has(r.impact_id))
  const someChecked = selectable.some((r) => selected.has(r.impact_id))

  const toggle = (id: number, on: boolean) => {
    const next = new Set(selected)
    if (on) next.add(id)
    else next.delete(id)
    onSelectedChange(next)
  }
  const toggleAll = (on: boolean) => {
    const next = new Set(selected)
    for (const r of selectable) {
      if (on) next.add(r.impact_id)
      else next.delete(r.impact_id)
    }
    onSelectedChange(next)
  }

  const counts = (t: TypeFilter) => impacts.filter((i) => i.status !== 'void' && (t === 'all' || i.impact_type === t)).length

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <ToggleGroup
          type="single"
          size="sm"
          variant="outline"
          value={typeFilter}
          onValueChange={(v) => v && props.onTypeFilter(v as TypeFilter)}
          aria-label="Impact type"
        >
          <ToggleGroupItem value="all">All ({counts('all')})</ToggleGroupItem>
          <ToggleGroupItem value="inventory">Inventory ({counts('inventory')})</ToggleGroupItem>
          <ToggleGroupItem value="po_line">PO lines ({counts('po_line')})</ToggleGroupItem>
          <ToggleGroupItem value="work_order">Work orders ({counts('work_order')})</ToggleGroupItem>
        </ToggleGroup>
        <ToggleGroup
          type="single"
          size="sm"
          variant="outline"
          value={statusFilter}
          onValueChange={(v) => v && props.onStatusFilter(v as StatusFilter)}
          aria-label="Status"
        >
          <ToggleGroupItem value="open">Open</ToggleGroupItem>
          <ToggleGroupItem value="dispositioned">Decided</ToggleGroupItem>
          <ToggleGroupItem value="all">All</ToggleGroupItem>
        </ToggleGroup>
        <div className="ml-auto flex items-center gap-3">
          {chosenTypes.size > 1 && (
            <span className="text-xs text-destructive">Pick impacts of one type to decide together</span>
          )}
          <Button size="sm" disabled={chosen.length === 0 || chosenTypes.size > 1} onClick={props.onDecide}>
            {chosen.length === 0 ? 'Record decision' : `Record decision (${chosen.length})`}
          </Button>
        </div>
      </div>

      <div className="rounded-lg border bg-card">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-10">
                <Checkbox
                  aria-label="Select all shown"
                  checked={allChecked ? true : someChecked ? 'indeterminate' : false}
                  onCheckedChange={(v) => toggleAll(v === true)}
                  disabled={selectable.length === 0}
                />
              </TableHead>
              <TableHead>Type</TableHead>
              <TableHead>Reference</TableHead>
              <TableHead>Part / rev</TableHead>
              <TableHead>Context</TableHead>
              <TableHead className="text-right">Qty</TableHead>
              <TableHead className="text-right">Exposure</TableHead>
              <TableHead>Decision</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.length === 0 && (
              <TableRow>
                <TableCell colSpan={8} className="py-8 text-center text-sm text-muted-foreground">
                  {impacts.length === 0 ? 'Nothing in ERP is affected by this change.' : 'No impacts match these filters.'}
                </TableCell>
              </TableRow>
            )}
            {rows.map((r) => (
              <TableRow
                key={r.impact_id}
                data-state={selected.has(r.impact_id) ? 'selected' : undefined}
                className={cn(r.status === 'void' && 'opacity-50')}
              >
                <TableCell>
                  <Checkbox
                    aria-label={`Select ${r.reference_id}`}
                    checked={selected.has(r.impact_id)}
                    onCheckedChange={(v) => toggle(r.impact_id, v === true)}
                    disabled={r.status === 'void'}
                  />
                </TableCell>
                <TableCell className="whitespace-nowrap text-sm">{IMPACT_TYPE_LABEL[r.impact_type]}</TableCell>
                <TableCell className="whitespace-nowrap font-mono text-xs">{r.reference_id}</TableCell>
                <TableCell className="whitespace-nowrap font-mono text-xs">
                  {r.part_number} <span className="text-muted-foreground">rev {r.revision}</span>
                </TableCell>
                <TableCell className="max-w-72 text-xs text-muted-foreground">
                  {r.context}
                  <div className="text-[11px]">first seen {day(r.first_seen_at)}</div>
                </TableCell>
                <TableCell className="text-right tabular-nums text-sm">{quantity(r.quantity)}</TableCell>
                <TableCell className="text-right tabular-nums text-sm">
                  {r.counts_toward_exposure ? (
                    money(r.exposure_value)
                  ) : (
                    <span className="text-muted-foreground" title="Build demand: material already counted as inventory or PO exposure">
                      {money(r.exposure_value)}*
                    </span>
                  )}
                </TableCell>
                <TableCell className="min-w-56 text-sm">
                  <DecisionCell impact={r} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {rows.some((r) => !r.counts_toward_exposure) && (
        <p className="text-xs text-muted-foreground">
          * Work orders show build demand, which is not added to exposure: the material they consume is already counted
          as inventory or open PO lines.
        </p>
      )}
      {chosen.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {plural(chosen.length, 'impact')} selected
          {chosen.length > rows.filter((r) => selected.has(r.impact_id)).length ? ', some hidden by the filters' : ''}.
        </p>
      )}
    </div>
  )
}

function DecisionCell({ impact }: { impact: Impact }) {
  if (impact.status === 'void') {
    return <Badge variant="outline">No longer in ERP</Badge>
  }
  if (!impact.disposition) {
    return <Badge variant="warning">Needs a decision</Badge>
  }
  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Badge variant="success" className="whitespace-nowrap">{impact.disposition_label}</Badge>
        <span className="text-xs text-muted-foreground">
          {impact.decided_by} · {when(impact.decided_at)}
        </span>
      </div>
      {impact.notes && <p className="line-clamp-2 text-xs text-muted-foreground" title={impact.notes}>{impact.notes}</p>}
    </div>
  )
}
