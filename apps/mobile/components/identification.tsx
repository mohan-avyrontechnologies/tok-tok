/**
 * What the photograph was identified as, on a phone.
 *
 * Mirrors `apps/web/components/documents/identification.tsx`. The two are
 * separate files because there is no shared component layer between React
 * and React Native, but they show the same three things in the same order
 * and for the same reason: the headline, how sure it is, and — behind a
 * tap — the difference between what was seen and what was concluded.
 *
 * That last split is the honesty in the feature. "Tata Nexon, post-2023
 * facelift" is a badge that was read and a headlamp shape that was
 * interpreted, and folding them into one confident sentence hides which
 * half to doubt.
 */
import { useState } from 'react';
import { Linking, Pressable, Text, View } from 'react-native';

import type { components } from '@toktok/api-client';

import { useTheme, type as typeScale } from '@/lib/theme';
import { aroundSystemUi } from '@/lib/system-ui';

type Product = components['schemas']['ProductOut'];
type Source = components['schemas']['Source'];

export function Identification({ product }: { product: Product }) {
  const theme = useTheme();
  // Collapsed. The headline is the answer; the cues are the working, and
  // somebody who accepts the answer should not scroll past the reasoning to
  // reach the question box.
  const [showWorking, setShowWorking] = useState(false);

  const sure =
    product.confidence === 'high'
      ? { label: 'Confident', colour: theme.color.accentInk }
      : product.confidence === 'medium'
        ? { label: 'Fairly sure', colour: theme.color.inkMid }
        : { label: 'Not sure', colour: theme.color.danger };

  const working = [
    ...product.visible_cues.map((cue) => ({ kind: 'seen' as const, text: cue })),
    ...product.inferred.map((item) => ({ kind: 'worked' as const, text: item })),
  ];

  return (
    <View
      style={{
        gap: theme.space[2],
        padding: theme.space[3],
        borderRadius: theme.radius.md,
        borderWidth: 1,
        borderColor: theme.color.ruleSoft,
        backgroundColor: theme.color.surface,
      }}
    >
      <Text style={[typeScale.bodyMedium, { fontSize: 13.5, color: theme.color.ink }]}>
        {product.headline}
      </Text>
      <Text style={[typeScale.caption, { fontSize: 11, color: sure.colour, fontWeight: '600' }]}>
        {sure.label}
      </Text>

      {product.clarifying_question ? (
        // Only ever set when confidence is low, and then it is the entire
        // interaction: nothing is answered about a product we cannot name,
        // because a dated, sourced price for the wrong car is the worst
        // output this feature can produce.
        <Text
          style={[
            typeScale.caption,
            {
              fontSize: 12,
              color: theme.color.ink,
              borderLeftWidth: 2,
              borderLeftColor: theme.color.danger,
              paddingLeft: theme.space[2],
            },
          ]}
        >
          {product.clarifying_question}
        </Text>
      ) : null}

      {working.length > 0 ? (
        <>
          <Pressable
            onPress={() => setShowWorking((value) => !value)}
            accessibilityRole="button"
            accessibilityState={{ expanded: showWorking }}
            hitSlop={8}
          >
            <Text style={[typeScale.caption, { fontSize: 11.5, color: theme.color.accentInk }]}>
              {showWorking ? 'Hide how this was identified' : 'How was this identified?'}
            </Text>
          </Pressable>

          {showWorking ? (
            <View style={{ gap: 3 }}>
              {working.map((item) => (
                <Text
                  key={item.text}
                  style={[typeScale.caption, { fontSize: 11.5, color: theme.color.inkSoft }]}
                >
                  {item.kind === 'seen' ? 'Seen: ' : 'Worked out: '}
                  {item.text}
                </Text>
              ))}
            </View>
          ) : null}
        </>
      ) : null}
    </View>
  );
}

/**
 * The sources under a looked-up answer.
 *
 * Tappable, because a price nobody can check is a price nobody should act
 * on, and the claim being made is "this is true today".
 */
export function Sources({ sources }: { sources: Source[] }) {
  const theme = useTheme();
  if (sources.length === 0) return null;

  return (
    <View
      style={{
        gap: 2,
        borderLeftWidth: 2,
        borderLeftColor: theme.color.accent,
        paddingLeft: theme.space[2],
      }}
    >
      <Text
        style={[
          typeScale.caption,
          { fontSize: 10, color: theme.color.inkSoft, textTransform: 'uppercase' },
        ]}
      >
        Looked up just now
      </Text>
      {sources.map((source) => (
        <Pressable
          key={source.uri}
          onPress={() =>
            void aroundSystemUi(() => Linking.openURL(source.uri), 'open-source')
          }
          accessibilityRole="link"
          hitSlop={4}
        >
          <Text style={[typeScale.caption, { fontSize: 11.5, color: theme.color.accentInk }]}>
            {source.title}
          </Text>
        </Pressable>
      ))}
    </View>
  );
}
