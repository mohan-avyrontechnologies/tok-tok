/**
 * The small word on a message saying what kind of thing it is.
 *
 * Mirrors `apps/web/components/chat/category-label.tsx` — the same three
 * tones, chosen in `@toktok/contracts` so both platforms draw the same
 * answer the same way. Two files because there is no shared component
 * layer between React and React Native, and the palettes are reached
 * differently on each.
 *
 * Only on the few messages that earned one. `personal` and `other` are
 * between them most of chat, and a label on every message is a column of
 * noise that teaches people to stop seeing it.
 */
import { Text, View } from 'react-native';

import { categoryLabel, categoryTone, worthLabelling } from '@toktok/contracts';

import { useAuth } from '@/lib/auth';
import { useTheme, type as typeScale } from '@/lib/theme';

export function CategoryLabel({ category }: { category: string | null | undefined }) {
  const theme = useTheme();
  const { user } = useAuth();

  // Null for three different reasons — not classified yet, nothing to
  // classify, the classifier could not be reached — and all three mean the
  // same thing here, which is nothing to draw.
  if (!worthLabelling(category)) return null;

  const tone = categoryTone(category);
  const ink =
    tone === 'alarm'
      ? theme.color.danger
      : tone === 'notable'
        ? theme.color.accentInk
        : theme.color.inkSoft;

  return (
    <View
      style={{
        paddingHorizontal: 5,
        paddingVertical: 1,
        borderRadius: 999,
        borderWidth: 1,
        borderColor: ink,
        // No fill. A bubble already has a background and a second one
        // inside it reads as a button somebody can press.
        opacity: 0.9,
      }}
    >
      <Text style={[typeScale.caption, { fontSize: 9.5, color: ink, fontWeight: '600' }]}>
        {categoryLabel(category, user?.preferred_language)}
      </Text>
    </View>
  );
}
