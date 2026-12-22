import { useState } from 'react'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, test, vi } from 'vitest'

// Server functions the test answers by hand, so replies can arrive late or out of order.
type Call = { params: { ecoNumber: string }; reply: (rows: unknown) => void; fail: (message: string) => void }
const server = vi.hoisted(() => ({ impacts: [] as unknown[], audit: [] as unknown[], recompute: [] as unknown[] }))
const calls = (name: keyof typeof server) => server[name] as Call[]

const eco = (n: string, open: number) => ({
  eco_number: n, title: `Title of ${n}`, plm_status: 'released', effectivity_type: 'date', effectivity_value: '2026-12-16',
  released_date: '2026-12-16', originator: 'a@example.com', description: '', affected_items: [],
  last_synced_at: '2026-12-22T22:00:00Z', impacts_total: 1, impacts_open: 1, impacts_dispositioned: 0,
  inventory_exposure: open, po_exposure: 0, total_exposure: open, open_exposure: open, builds_affected: 0,
  build_demand_value: 0, cleared: false, oldest_open_since: '2026-12-20T10:00:00Z',
})
const impact = (id: number, ref: string) => ({
  impact_id: id, impact_type: 'inventory', impact_type_label: 'Inventory', reference_id: ref, part_number: '500-0003',
  revision: 'B', quantity: 1, unit_cost: 1, exposure_value: 1, counts_toward_exposure: true, context: 'FRM',
  status: 'open', disposition: null, disposition_label: null, notes: null, decided_by: null, decided_at: null,
  first_seen_at: '2026-12-17T10:15:00Z',
})

// Behaves like Retool's hook: keeps the last data while loading, resolves with the result.
function useFake(run: (params: never) => Promise<unknown>) {
  const [state, setState] = useState<{ data: unknown; loading: boolean; error: string | null }>({
    data: null, loading: false, error: null,
  })
  const trigger = async (params: never) => {
    setState((s) => ({ ...s, loading: true, error: null }))
    try {
      const data = await run(params)
      setState({ data, loading: false, error: null })
      return data
    } catch (e) {
      setState((s) => ({ ...s, loading: false, error: (e as Error).message }))
      return undefined
    }
  }
  return { ...state, dataAccessErrors: [], trigger }
}
const byHand = (name: keyof typeof server) => (params: never) =>
  new Promise((resolve, reject) => {
    server[name].push({ params, reply: resolve, fail: (m: string) => reject(new Error(m)) })
  })

vi.mock('../hooks/useCurrentUser', () => ({ useCurrentUser: () => ({ user: { fullName: 'Test User', email: '' } }) }))
vi.mock('../hooks/backend/ecos', () => ({
  useListEcos: () => useFake(async () => [eco('ECO-1', 100), eco('ECO-2', 50)]),
  useRecomputeEco: () => useFake(byHand('recompute')),
}))
vi.mock('../hooks/backend/audit', () => ({ useListAudit: () => useFake(byHand('audit')) }))
vi.mock('../hooks/backend/impacts', () => ({
  useListImpacts: () => useFake(byHand('impacts')),
  useListDispositionOptions: () => useFake(async () => []),
  useApplyDisposition: () => useFake(async () => []),
}))

import { Home } from './Home'

beforeEach(() => {
  for (const list of Object.values(server)) list.length = 0
})

const answer = (index: number, rows: unknown[]) =>
  act(async () => {
    calls('impacts')[index]!.reply(rows)
    calls('audit')[index]!.reply([])
  })
const pick = (n: string) => fireEvent.click(screen.getByRole('button', { name: new RegExp(n) }))

test('never shows one ECO’s impacts under another while loading', async () => {
  render(<Home />)
  await waitFor(() => expect(calls('impacts')).toHaveLength(1))
  await answer(0, [impact(1, 'BIN-OF-ECO-1')])
  expect(screen.getByText('BIN-OF-ECO-1')).toBeInTheDocument()

  pick('ECO-2')
  await waitFor(() => expect(calls('impacts')).toHaveLength(2))
  expect(screen.getByRole('heading', { name: 'ECO-2' })).toBeInTheDocument()
  expect(screen.queryByText('BIN-OF-ECO-1')).not.toBeInTheDocument()

  await answer(1, [impact(2, 'BIN-OF-ECO-2')])
  expect(screen.getByText('BIN-OF-ECO-2')).toBeInTheDocument()
})

test('a slow reply for the previous ECO is ignored', async () => {
  render(<Home />)
  await waitFor(() => expect(calls('impacts')).toHaveLength(1))
  pick('ECO-2')
  await waitFor(() => expect(calls('impacts')).toHaveLength(2))
  await answer(1, [impact(2, 'BIN-OF-ECO-2')])
  await answer(0, [impact(1, 'BIN-OF-ECO-1')])
  expect(screen.getByText('BIN-OF-ECO-2')).toBeInTheDocument()
  expect(screen.queryByText('BIN-OF-ECO-1')).not.toBeInTheDocument()
})

test('a recompute that finishes after switching ECOs leaves the new one on screen', async () => {
  render(<Home />)
  await waitFor(() => expect(calls('impacts')).toHaveLength(1))
  await answer(0, [impact(1, 'BIN-OF-ECO-1')])
  fireEvent.click(screen.getByRole('button', { name: /Recompute/ }))
  await waitFor(() => expect(calls('recompute')).toHaveLength(1))
  pick('ECO-2')
  await waitFor(() => expect(calls('impacts')).toHaveLength(2))
  await answer(1, [impact(2, 'BIN-OF-ECO-2')])
  await act(async () => {
    calls('recompute')[0]!.reply({ run_id: 1, impacts_new: 0, impacts_changed: 0, impacts_voided: 0, error: null })
  })
  for (let i = 2; i < calls('impacts').length; i++) {
    const n = calls('impacts')[i]!.params.ecoNumber
    await answer(i, [impact(i + 10, `BIN-OF-${n}`)])
  }
  expect(screen.getByText('BIN-OF-ECO-2')).toBeInTheDocument()
  expect(screen.queryByText('BIN-OF-ECO-1')).not.toBeInTheDocument()
})

test('a failed recompute says why and keeps the last numbers', async () => {
  render(<Home />)
  await waitFor(() => expect(calls('impacts')).toHaveLength(1))
  await answer(0, [impact(1, 'BIN-OF-ECO-1')])
  fireEvent.click(screen.getByRole('button', { name: /Recompute/ }))
  await waitFor(() => expect(calls('recompute')).toHaveLength(1))
  await act(async () => calls('recompute')[0]!.fail('tunnel is offline'))
  expect(await screen.findByText(/tunnel is offline/)).toBeInTheDocument()
  expect(screen.getByText('BIN-OF-ECO-1')).toBeInTheDocument()
})
