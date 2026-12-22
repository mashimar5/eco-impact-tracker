// Shapes returned by the backend functions. Duplicated from /backend on purpose: the frontend
// and backend compile as separate projects, so they cannot import from each other.

export type ImpactType = 'inventory' | 'po_line' | 'work_order'

export type EcoSummary = {
  eco_number: string
  title: string
  plm_status: string
  effectivity_type: 'date' | 'serial'
  effectivity_value: string
  released_date: string | null
  originator: string
  description: string
  affected_items: Array<{ part_number: string; description: string; from_revision: string; to_revision: string }>
  last_synced_at: string
  impacts_total: number
  impacts_open: number
  impacts_dispositioned: number
  inventory_exposure: number
  po_exposure: number
  total_exposure: number
  open_exposure: number
  builds_affected: number
  build_demand_value: number
  cleared: boolean
  oldest_open_since: string | null
}

export type Impact = {
  impact_id: number
  impact_type: ImpactType
  impact_type_label: string
  reference_id: string
  part_number: string
  revision: string
  quantity: number
  unit_cost: number
  exposure_value: number
  counts_toward_exposure: boolean
  context: string | null
  status: 'open' | 'dispositioned' | 'void'
  disposition: string | null
  disposition_label: string | null
  notes: string | null
  decided_by: string | null
  decided_at: string | null
  first_seen_at: string
}

export type DispositionOption = { impact_type: ImpactType; code: string; label: string }

export type AuditEntry = {
  audit_id: number
  impact_id: number | null
  impact_type: ImpactType | null
  reference_id: string | null
  part_number: string | null
  entity: string
  field: string
  old_value: string | null
  new_value: string | null
  changed_by: string
  changed_at: string
}

export type RecomputeResult = {
  run_id: number
  impacts_new: number
  impacts_changed: number
  impacts_voided: number
  error: string | null
}
