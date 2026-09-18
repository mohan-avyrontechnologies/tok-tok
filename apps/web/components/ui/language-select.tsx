'use client';

import { useEffect, useState } from 'react';

import { SelectField } from '@/components/ui/field';
import { FALLBACK_LANGUAGES, fetchLanguages, languageLabel, type LanguageOption } from '@/lib/languages';

/**
 * The language picker, fed by the backend.
 *
 * One component rather than a list repeated in sign-up and profile, and the
 * options come from the API so enabling a language is a server-side change.
 * It starts from the built-in fallback so the picker is never empty while the
 * first request is in flight — an empty dropdown on a sign-up form reads as
 * broken.
 */
export function LanguageSelect({
  label,
  hint,
  value,
  onChange,
}: {
  label: string;
  hint?: string;
  value: string;
  onChange: (tag: string) => void;
}) {
  const [languages, setLanguages] = useState<LanguageOption[]>(FALLBACK_LANGUAGES);

  useEffect(() => {
    let cancelled = false;
    void fetchLanguages().then((available) => {
      if (!cancelled && available.length > 0) setLanguages(available);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <SelectField
      label={label}
      hint={hint}
      value={value}
      onChange={(event) => onChange(event.target.value)}
      options={languages.map((language) => ({
        value: language.tag,
        label: languageLabel(language),
      }))}
    />
  );
}
