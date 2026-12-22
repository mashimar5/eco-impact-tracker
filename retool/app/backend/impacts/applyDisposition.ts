// The app's only write. Records one decision for one or more impacts of the same type.
//
// Everything that matters happens in app.apply_disposition(), a SECURITY DEFINER function and
// the only thing the eco_retool role may execute: it checks the choice against the impact type,
// requires a note, refuses impacts that no longer exist in ERP, and writes the decision and the
// impact status in one transaction. Audit triggers record every changed field.
//
// The actor comes from the signed-in Retool session (req.user), never from the page, so the
// audit trail cannot be spoofed from the browser.

export type AppliedDisposition = {
  impact_id: number
  eco_number: string
  impact_type: string
  disposition: string
  decided_by: string
  decided_at: string
}

type Request = {
  params: { impactIds: number[]; disposition: string; notes: string }
  user: User
}

export default async function applyDisposition(req: Request): Promise<AppliedDisposition[]> {
  const { impactIds, disposition, notes } = req.params
  if (!Array.isArray(impactIds) || impactIds.length === 0 || !impactIds.every(Number.isSafeInteger)) {
    throw new Error('Select at least one impact')
  }
  const actor = req.user.email || `retool-user-${req.user.id}`
  // A Postgres array literal of validated integers, cast to bigint[] in the query.
  const ids = `{${impactIds.join(',')}}`

  const sql = `
    SELECT impact_id::int, eco_number, impact_type, disposition, decided_by, decided_at
    FROM app.apply_disposition($1::bigint[], $2, $3, $4)`
  const result = await ecoErp.query<AppliedDisposition>(sql, [ids, disposition, notes, actor])
  return result.data
}
