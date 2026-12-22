// The Recompute button: asks the tracker service to re-read this ECO from the PLM API and ERP
// now, instead of waiting for the nightly run. The tracker does the work; Retool only calls it.

export type RecomputeResult = {
  run_id: number
  impacts_new: number
  impacts_changed: number
  impacts_voided: number
  error: string | null
}

export default async function recomputeEco({ params }: { params: { ecoNumber: string } }): Promise<RecomputeResult> {
  const ecoNumber = String(params.ecoNumber)
  if (!/^ECO-\d{1,8}$/.test(ecoNumber)) {
    throw new Error(`Not an ECO number: ${ecoNumber}`)
  }
  const response = await ecoTrackerApi.rawRequest({ method: 'POST', path: `/ecos/${ecoNumber}/recompute` })
  return response.data as RecomputeResult
}
