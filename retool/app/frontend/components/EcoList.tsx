import { Badge } from '../lib/shadcn/badge'
import { cn } from '../lib/shadcn/utils'
import { moneyShort } from '../utils/format'
import type { EcoSummary } from '../types'

type Props = {
  ecos: EcoSummary[]
  selected: string | null
  onSelect: (ecoNumber: string) => void
}

export function EcoList({ ecos, selected, onSelect }: Props) {
  return (
    <nav aria-label="ECOs" className="flex flex-col gap-2">
      {ecos.map((eco) => {
        const active = eco.eco_number === selected
        return (
          <button
            key={eco.eco_number}
            type="button"
            onClick={() => onSelect(eco.eco_number)}
            aria-current={active ? 'true' : undefined}
            className={cn(
              'rounded-lg border bg-card p-3 text-left transition-colors hover:bg-accent',
              active && 'border-primary ring-1 ring-primary',
            )}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-sm font-semibold">{eco.eco_number}</span>
              <EcoStatus eco={eco} />
            </div>
            <div className="mt-1 line-clamp-2 text-sm text-foreground">{eco.title}</div>
            <div className="mt-2 flex items-center justify-between text-xs text-muted-foreground">
              <span className="tabular-nums">{moneyShort(eco.total_exposure)} exposure</span>
              <span className="tabular-nums">
                {eco.impacts_total === 0 ? 'no impacts' : `${eco.impacts_open} of ${eco.impacts_total} open`}
              </span>
            </div>
          </button>
        )
      })}
    </nav>
  )
}

export function EcoStatus({ eco }: { eco: EcoSummary }) {
  if (eco.plm_status === 'draft') return <Badge variant="outline">Draft</Badge>
  if (eco.impacts_total > 0 && eco.cleared) return <Badge variant="success">Cleared</Badge>
  if (eco.impacts_open > 0) return <Badge variant="warning">{eco.impacts_open} open</Badge>
  return <Badge variant="secondary">{eco.plm_status.replace('_', ' ')}</Badge>
}
