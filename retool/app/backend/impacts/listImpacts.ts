// Every impact on one ECO: inventory at the old revision, open PO lines for it, and work orders
// building assemblies that use it. The page filters by type and status locally (an ECO has tens
// of rows, not thousands), so this stays one static query.

export type Impact = {
  impact_id: number
  impact_type: 'inventory' | 'po_line' | 'work_order'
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

export default async function listImpacts({ params }: { params: { ecoNumber: string } }): Promise<Impact[]> {
  const sql = `
    SELECT impact_id::int, impact_type, impact_type_label, reference_id, part_number, revision,
           quantity::float8, unit_cost::float8, exposure_value::float8, counts_toward_exposure,
           context, status, disposition, disposition_label, notes, decided_by, decided_at,
           first_seen_at
    FROM app.v_impacts
    WHERE eco_number = $1
    ORDER BY CASE impact_type WHEN 'inventory' THEN 1 WHEN 'po_line' THEN 2 ELSE 3 END,
             exposure_value DESC, reference_id`
  const result = await ecoErp.query<Impact>(sql, [params.ecoNumber])
  return result.data
}
