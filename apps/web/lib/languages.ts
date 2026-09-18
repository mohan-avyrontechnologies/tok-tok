/**
 * The languages this deployment offers.
 *
 * Fetched from the backend rather than hardcoded, so enabling a language is a
 * server-side change and the picker cannot drift out of step with what the
 * API will actually accept. P5 had this list in two places; it is one now.
 *
 * The English fallback exists for the sign-up screen, which renders before
 * the first request has come back — someone should never be shown an empty
 * language picker.
 */
import { api } from './api';

export interface LanguageOption {
  tag: string;
  name: string;
  /** In its own script: a list of names in English helps nobody choose. */
  native_name: string;
  script: string;
  rtl: boolean;
}

export const FALLBACK_LANGUAGES: LanguageOption[] = [
  { tag: 'en-IN', name: 'English', native_name: 'English', script: 'Latn', rtl: false },
  { tag: 'hi-IN', name: 'Hindi', native_name: 'हिन्दी', script: 'Deva', rtl: false },
  { tag: 'te-IN', name: 'Telugu', native_name: 'తెలుగు', script: 'Telu', rtl: false },
];

let cached: LanguageOption[] | null = null;

export async function fetchLanguages(): Promise<LanguageOption[]> {
  if (cached) return cached;

  const result = await api.GET('/v1/languages').catch(() => null);
  if (!result || result.error || !result.data) return FALLBACK_LANGUAGES;

  cached = result.data.languages as LanguageOption[];
  return cached;
}

/** How a language appears in a picker: its own name, then the English one. */
export function languageLabel(language: LanguageOption): string {
  return language.native_name === language.name
    ? language.name
    : `${language.native_name} — ${language.name}`;
}
