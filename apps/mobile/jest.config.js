/**
 * The suite covers pure logic only — merge rules, id encoding, formatting.
 *
 * Rendering tests are deliberately absent for now: they would need the whole
 * Expo Router and Reanimated harness mocked, and what they would catch on this
 * codebase is mostly what `tsc` and the Metro bundle already catch. The logic
 * below is the part where a defect is silent.
 */
module.exports = {
  preset: 'jest-expo',
  testMatch: ['**/__tests__/**/*.test.ts'],
  transformIgnorePatterns: [
    // The shared workspace packages ship TypeScript, and RN's own modules ship
    // untranspiled ESM, so neither can be skipped by the transformer.
    'node_modules/(?!((jest-)?react-native|@react-native(-community)?|expo(nent)?|@expo(nent)?/.*|@expo-google-fonts/.*|react-navigation|@react-navigation/.*|@unimodules/.*|unimodules|sentry-expo|native-base|react-native-svg|@toktok/.*))',
  ],
};
