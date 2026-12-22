const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 })
const usdUnit = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 4 })
const usdCompact = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  notation: 'compact',
  maximumFractionDigits: 1,
})
const qty = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 })
const dateTime = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
const dateOnly = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' })

export const money = (n: number) => usd.format(n)
export const unitCost = (n: number) => usdUnit.format(n)
export const moneyShort = (n: number) => usdCompact.format(n)
export const quantity = (n: number) => qty.format(n)
export const when = (iso: string | null) => (iso ? dateTime.format(new Date(iso)) : '')
// A plain date stays that date everywhere; a timestamp becomes the reader's local day.
export const day = (iso: string | null) =>
  iso ? dateOnly.format(new Date(iso.length === 10 ? `${iso}T12:00:00` : iso)) : ''

export function daysSince(iso: string | null): number | null {
  if (!iso) return null
  return Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000))
}

export function effectivity(type: 'date' | 'serial', value: string): string {
  return type === 'date' ? `From ${day(value)}` : `From serial ${value}`
}

export const IMPACT_TYPE_LABEL: Record<'inventory' | 'po_line' | 'work_order', string> = {
  inventory: 'Inventory',
  po_line: 'PO line',
  work_order: 'Work order',
}

// For counting: "2 inventory bins", "1 PO line".
export const IMPACT_NOUN: Record<'inventory' | 'po_line' | 'work_order', string> = {
  inventory: 'inventory bin',
  po_line: 'PO line',
  work_order: 'work order',
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`
}
