/**
 * The language picker, served by `GET /v1/languages`.
 *
 * Fetched rather than hardcoded, for the reason the web app added that
 * endpoint: a list typed into the client drifts from the list the API
 * accepts, and the failure is a sign-up that is rejected for a language the
 * form offered. That endpoint is deliberately unauthenticated, which is what
 * lets this render before anyone has an account.
 *
 * Rendered as a row of chips instead of a dropdown. There are three options;
 * a modal picker for three options is a tap and a dismissal to say what a
 * glance could have said.
 */
import { useEffect, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';

import { api } from '@/lib/api';
import { useTheme, type as typeScale } from '@/lib/theme';

export interface LanguageOption {
  tag: string;
  name: string;
  native_name: string;
}

/** Shown until the fetch lands, so the control never renders empty. */
const FALLBACK: LanguageOption[] = [{ tag: 'en-IN', name: 'English', native_name: 'English' }];

export function useLanguages(): { languages: LanguageOption[]; defaultTag: string } {
  const [languages, setLanguages] = useState<LanguageOption[]>(FALLBACK);
  const [defaultTag, setDefaultTag] = useState('en-IN');

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const { data } = await api.GET('/v1/languages');
        if (cancelled || !data) return;
        const list = data.languages as LanguageOption[];
        if (list.length > 0) setLanguages(list);
        if (data.default) setDefaultTag(data.default);
      } catch {
        // Offline at sign-up: the fallback still lets an account be made in
        // English, which the server accepts as its own default.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  return { languages, defaultTag };
}

export function LanguagePicker({
  languages,
  value,
  onChange,
  label = 'Language',
}: {
  languages: LanguageOption[];
  value: string;
  onChange: (tag: string) => void;
  label?: string;
}) {
  const theme = useTheme();

  return (
    <View style={{ gap: theme.space[2] }}>
      <Text style={[typeScale.label, { color: theme.color.inkMid }]}>{label}</Text>
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        contentContainerStyle={{ gap: theme.space[2] }}
      >
        {languages.map((language) => {
          const selected = language.tag === value;
          return (
            <Pressable
              key={language.tag}
              accessibilityRole="radio"
              accessibilityState={{ selected }}
              onPress={() => onChange(language.tag)}
              hitSlop={6}
              style={{
                minHeight: 44,
                justifyContent: 'center',
                paddingHorizontal: theme.space[4],
                borderRadius: theme.radius.full,
                borderWidth: 1,
                borderColor: selected ? theme.color.accent : theme.color.rule,
                backgroundColor: selected ? theme.color.accentWash : theme.color.surface,
              }}
            >
              <Text
                style={[
                  typeScale.label,
                  { color: selected ? theme.color.accentInk : theme.color.inkMid },
                ]}
              >
                {/* The name in its own script is the point — someone looking
                    for Telugu is looking for తెలుగు, not for "Telugu". */}
                {language.native_name}
              </Text>
            </Pressable>
          );
        })}
      </ScrollView>
    </View>
  );
}
