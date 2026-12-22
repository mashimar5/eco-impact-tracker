import { BaseSequencer, type TestSpecification } from 'vitest/node'

// Frontend test files can share one jsdom page, so run order decides which file's leftover state
// the next file sees. Path order stays the same across runs and edits.
export class PathOrderedSequencer extends BaseSequencer {
  override sort(files: TestSpecification[]): Promise<TestSpecification[]> {
    return Promise.resolve([...files].sort((a, b) => a.moduleId.localeCompare(b.moduleId)))
  }
}
