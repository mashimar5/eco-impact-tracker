// Who changed what on one ECO, newest first: one row per changed field, written by database
// triggers whether the change came from this app, the nightly recompute or anything else.

export type AuditEntry = {
  audit_id: number
  impact_id: number | null
  impact_type: string | null
  reference_id: string | null
  part_number: string | null
  entity: string
  field: string
  old_value: string | null
  new_value: string | null
  changed_by: string
  changed_at: string
}

export default async function listAudit({ params }: { params: { ecoNumber: string } }): Promise<AuditEntry[]> {
  const sql = `
    SELECT audit_id::int, impact_id::int, impact_type, reference_id, part_number, entity, field,
           old_value, new_value, changed_by, changed_at
    FROM app.v_audit
    WHERE eco_number = $1
    ORDER BY changed_at DESC, audit_id DESC`
  const result = await ecoErp.query<AuditEntry>(sql, [params.ecoNumber])
  return result.data
}
