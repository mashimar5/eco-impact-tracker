// The ECO list: every active ECO the tracker knows about, with its exposure roll-up.
// Reads app.v_eco_summary as the eco_retool role, which can only SELECT the read-model views.
// Money and counts are cast here so the page gets plain numbers, not numeric/bigint strings.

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

export default async function listEcos(): Promise<EcoSummary[]> {
  const sql = `
    SELECT eco_number, title, plm_status, effectivity_type, effectivity_value,
           released_date::text AS released_date, originator, description, affected_items,
           last_synced_at,
           impacts_total::int, impacts_open::int, impacts_dispositioned::int,
           inventory_exposure::float8, po_exposure::float8, total_exposure::float8,
           open_exposure::float8, builds_affected::int, build_demand_value::float8,
           cleared, oldest_open_since
    FROM app.v_eco_summary
    WHERE is_active
    ORDER BY eco_number`
  const result = await ecoErp.query<EcoSummary>(sql)
  return result.data
}
