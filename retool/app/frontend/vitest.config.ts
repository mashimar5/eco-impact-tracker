import react from '@vitejs/plugin-react'
import { configDefaults, defineConfig } from 'vitest/config'

// The sandbox doesn't install Node's types.
declare const process: { env: Record<string, string | undefined> }

// Set by the test runner.
const vitestIsolateDisabled = process.env["RETOOL_VITEST_ISOLATE_DISABLED"] === 'true'

export default defineConfig({
  plugins: [react()],
  resolve: {
    dedupe: ['react', 'react-dom', 'react-is'],
  },
  test: {
    name: 'frontend',
    pool: 'threads',
    execArgv: ["--permission","--allow-fs-read=frontend","--allow-fs-read=backend","--allow-fs-read=node_modules","--allow-fs-read=vitest.config.mjs","--allow-fs-read=package.json","--allow-fs-read=pnpm-workspace.yaml","--allow-fs-read=public"],
    maxWorkers: 1,
    // One worker shared by every frontend test file; vitest.setup.ts resets state after each file.
    ...(vitestIsolateDisabled
      ? { isolate: false, exclude: [...configDefaults.exclude, '**/*.isolated.{test,spec}.{js,mjs,cjs,ts,jsx,tsx}'] }
      : {}),
    includeTaskLocation: true,
    globals: false,
    environment: 'jsdom',
    setupFiles: ['./vitest.setup.ts'],
    include: ['**/*.{test,spec}.{js,mjs,cjs,ts,jsx,tsx}'],
  },
})
