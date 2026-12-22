// The allowed decisions for each impact type. The database checks the same table on every write,
// so the page cannot offer a choice the database would refuse.

export type DispositionOption = {
  impact_type: 'inventory' | 'po_line' | 'work_order'
  code: string
  label: string
}

export default async function listDispositionOptions(): Promise<DispositionOption[]> {
  const sql = `
    SELECT impact_type, code, label
    FROM app.disposition_options
    ORDER BY impact_type, sort_order`
  const result = await ecoErp.query<DispositionOption>(sql)
  return result.data
}
