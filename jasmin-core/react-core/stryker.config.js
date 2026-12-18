// Mutation testing of the small cores whose tests must be airtight: the money
// rounding, the ISO-week arithmetic and the tier-price picker. Run by hand
// (`npm run test:mutation`, `make mutation-frontend`) and once a quarter by
// .github/workflows/mutation.yml, never on a push: a surviving mutant is either
// a missing test or a change no input can observe.
export default {
  mutate: [
    'src/shared/utils/lineNetto.ts',
    'src/shared/utils/weekRange.ts',
    'src/shared/utils/tierPrice.ts',
  ],
  testRunner: 'vitest',
  vitest: { configFile: 'vitest.config.ts', pool: 'forks' },
  // Only the modules' own tests count: a page test that happens to call them
  // would kill mutants without saying anything about the cores.
  testFiles: [
    'src/shared/utils/__tests__/lineNetto*.test.ts',
    'src/shared/utils/__tests__/weekRange*.test.ts',
    'src/shared/utils/__tests__/tierPrice.test.ts',
  ],
  concurrency: 2,
}
