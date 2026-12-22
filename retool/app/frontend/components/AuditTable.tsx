import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '../lib/shadcn/table'
import { IMPACT_TYPE_LABEL, quantity, unitCost, when } from '../utils/format'
import type { AuditEntry, DispositionOption } from '../types'

const FIELD_LABEL: Record<string, string> = {
  disposition: 'Decision',
  notes: 'Note',
  status: 'Status',
  quantity: 'Quantity',
  unit_cost: 'Unit cost',
}

const STATUS_LABEL: Record<string, string> = { open: 'Open', dispositioned: 'Decided', void: 'No longer in ERP' }

// The log stores raw values; show them the way the rest of the app does.
function display(entry: AuditEntry, value: string | null, options: DispositionOption[]): string {
  if (value === null) return '—'
  if (entry.field === 'status') return STATUS_LABEL[value] ?? value
  if (entry.field === 'quantity') return quantity(Number(value))
  if (entry.field === 'unit_cost') return unitCost(Number(value))
  if (entry.field === 'disposition') {
    return options.find((o) => o.impact_type === entry.impact_type && o.code === value)?.label ?? value
  }
  return value
}

export function AuditTable({ entries, options }: { entries: AuditEntry[]; options: DispositionOption[] }) {
  if (entries.length === 0) {
    return <p className="py-8 text-center text-sm text-muted-foreground">No changes recorded for this ECO yet.</p>
  }
  return (
    <div className="rounded-lg border bg-card">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="w-36">When</TableHead>
            <TableHead>Who</TableHead>
            <TableHead>Item</TableHead>
            <TableHead>Field</TableHead>
            <TableHead>From</TableHead>
            <TableHead>To</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {entries.map((e) => (
            <TableRow key={e.audit_id}>
              <TableCell className="whitespace-nowrap text-xs tabular-nums">{when(e.changed_at)}</TableCell>
              <TableCell className="whitespace-nowrap text-xs">{e.changed_by}</TableCell>
              <TableCell className="whitespace-nowrap text-xs">
                {e.impact_type ? `${IMPACT_TYPE_LABEL[e.impact_type]} ` : ''}
                <span className="font-mono">{e.reference_id}</span>
              </TableCell>
              <TableCell className="text-xs">{FIELD_LABEL[e.field] ?? e.field}</TableCell>
              <TableCell className="max-w-64 text-xs text-muted-foreground">{display(e, e.old_value, options)}</TableCell>
              <TableCell className="max-w-64 text-xs">{display(e, e.new_value, options)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
