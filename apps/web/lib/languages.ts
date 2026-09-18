/**
 * Languages offered in the interface.
 *
 * Must stay a subset of the server's TOKTOK_SUPPORTED_LANGUAGES — the API
 * rejects anything outside it. P6 replaces this with a list fetched from the
 * backend so adding a language stops being a two-place change.
 *
 * Each label is written in its own script, because a list of language names
 * in English is no use to someone looking for the one they actually read in.
 */
export const LANGUAGE_OPTIONS = [
  { value: 'en-IN', label: 'English' },
  { value: 'hi-IN', label: 'हिन्दी — Hindi' },
  { value: 'te-IN', label: 'తెలుగు — Telugu' },
] as const;

export function languageLabel(value: string): string {
  return LANGUAGE_OPTIONS.find((option) => option.value === value)?.label ?? value;
}
