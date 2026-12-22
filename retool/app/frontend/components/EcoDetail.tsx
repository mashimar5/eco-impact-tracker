import { RefreshCw } from 'lucide-react'
import { Badge } from '../lib/shadcn/badge'
import { Button } from '../lib/shadcn/button'
import { Card, CardContent } from '../lib/shadcn/card'
import { daysSince, effectivity, money, plural, when } from '../utils/format'
import type { EcoSummary } from '../types'
import { EcoStatus } from './EcoList'

type Props = {
  eco: EcoSummary
  recomputing: boolean
  onRecompute: () => void
}

export function EcoDetail({ eco, recomputing, onRecompute }: Props) {
  const oldest = daysSince(eco.oldest_open_since)
  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-mono text-xl font-semibold">{eco.eco_number}</h2>
            <EcoStatus eco={eco} />
            <Badge variant="outline" className="capitalize">
              PLM: {eco.plm_status.replace('_', ' ')}
            </Badge>
          </div>
          <p className="mt-1 text-base font-medium">{eco.title}</p>
          <p className="mt-1 max-w-3xl text-sm text-muted-foreground">{eco.description}</p>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span>{effectivity(eco.effectivity_type, eco.effectivity_value)}</span>
            <span aria-hidden>·</span>
            <span>Originator {eco.originator}</span>
            {eco.affected_items.map((item) => (
              <Badge key={item.part_number} variant="secondary" className="font-mono font-normal" title={item.description}>
                {item.part_number} {item.from_revision}→{item.to_revision}
              </Badge>
            ))}
          </div>
        </div>
        <div className="flex flex-col items-end gap-1">
          <Button variant="outline" size="sm" onClick={onRecompute} disabled={recomputing}>
            <RefreshCw className={recomputing ? 'mr-2 h-4 w-4 animate-spin' : 'mr-2 h-4 w-4'} />
            {recomputing ? 'Recomputing…' : 'Recompute from PLM + ERP'}
          </Button>
          <span className="text-xs text-muted-foreground">Last synced {when(eco.last_synced_at)}</span>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat
          label="Total exposure"
          value={money(eco.total_exposure)}
          sub={`${money(eco.inventory_exposure)} inventory · ${money(eco.po_exposure)} open POs`}
        />
        <Stat
          label="Still undecided"
          value={money(eco.open_exposure)}
          sub={eco.impacts_total === 0 ? 'No impacts' : `${eco.impacts_open} of ${plural(eco.impacts_total, 'impact')} open`}
          tone={eco.impacts_open > 0 ? 'warning' : 'success'}
        />
        <Stat
          label="Builds affected"
          value={String(eco.builds_affected)}
          sub={`${money(eco.build_demand_value)} build demand (not in total)`}
        />
        <Stat
          label="Oldest open impact"
          value={oldest === null ? '—' : plural(oldest, 'day')}
          sub={eco.cleared && eco.impacts_total > 0 ? 'Every impact has a decision' : 'Since first found'}
        />
      </div>
    </section>
  )
}

function Stat({ label, value, sub, tone }: { label: string; value: string; sub: string; tone?: 'warning' | 'success' }) {
  return (
    <Card>
      <CardContent className="p-4">
        <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</div>
        <div
          className={
            tone === 'warning'
              ? 'mt-1 text-2xl font-semibold tabular-nums text-warning'
              : tone === 'success'
                ? 'mt-1 text-2xl font-semibold tabular-nums text-success'
                : 'mt-1 text-2xl font-semibold tabular-nums'
          }
        >
          {value}
        </div>
        <div className="mt-1 text-xs text-muted-foreground">{sub}</div>
      </CardContent>
    </Card>
  )
}
