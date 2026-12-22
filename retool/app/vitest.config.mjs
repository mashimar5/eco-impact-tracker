import { PathOrderedSequencer } from './frontend/vitest.fileSequencer'

// Set by the test runner.
const vitestIsolateDisabled = process.env.RETOOL_VITEST_ISOLATE_DISABLED === 'true'

export default {
  test: {
    ...(vitestIsolateDisabled ? { sequence: { sequencer: PathOrderedSequencer } } : {}),
    projects: [
      './frontend',
      // *.isolated.test.* files always get a fresh worker, even with isolate disabled.
      ...(vitestIsolateDisabled ? ['./frontend/vitest.isolated.config.ts'] : []),
      {
        "root": "./backend",
        "test": {
          "name": "backend",
          "pool": "threads",
          "execArgv": [
            "--permission",
            "--allow-fs-read=frontend",
            "--allow-fs-read=backend",
            "--allow-fs-read=node_modules",
            "--allow-fs-read=vitest.config.mjs",
            "--allow-fs-read=package.json",
            "--allow-fs-read=pnpm-workspace.yaml",
            "--allow-fs-read=public"
          ],
          "maxWorkers": 1,
          "includeTaskLocation": true,
          "environment": "node",
          "include": [
            "**/*.{test,spec}.{js,mjs,cjs,ts}"
          ]
        }
      },
    ],
  },
}
