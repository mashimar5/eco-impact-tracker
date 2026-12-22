import { configDefaults, defineConfig } from 'vitest/config'

import frontendConfig from './vitest.config'

// Files named *.isolated.test.* run in a worker of their own: they change state vitest.setup.ts can't reset.
export default defineConfig({
  ...frontendConfig,
  test: {
    ...frontendConfig.test,
    name: 'frontend-isolated',
    isolate: true,
    include: ['**/*.isolated.{test,spec}.{js,mjs,cjs,ts,jsx,tsx}'],
    exclude: configDefaults.exclude,
  },
})
