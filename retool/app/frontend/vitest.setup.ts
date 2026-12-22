import { cleanup } from '@testing-library/react'
import { afterAll, afterEach } from 'vitest'
import '@testing-library/jest-dom/vitest'

import { installSharedStateReset } from './vitest.reset'

declare module 'vitest' {
  interface TaskMeta {
    description?: string
  }
}

// The sandbox doesn't install Node's types.
declare const process: { env: Record<string, string | undefined> }

afterEach(cleanup)

if (process.env["RETOOL_VITEST_ISOLATE_DISABLED"] === 'true') {
  // Frontend test files share one worker and one jsdom page; this resets the page after each file.
  const harnessGlobal = globalThis as typeof globalThis & { __retoolResetSharedState?: () => void }
  const resetSharedState = (harnessGlobal.__retoolResetSharedState ??= installSharedStateReset())

  afterAll(() => {
    resetSharedState()
  })
}
