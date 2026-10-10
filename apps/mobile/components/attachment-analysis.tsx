/**
 * "Understand this image", on a phone.
 *
 * Sits under an attachment in the thread. Tapping the action has Tok-Tok read
 * the file; the reading then stays open with its summary, the points worth
 * keeping, and a field for follow-up questions.
 *
 * ## Why it is a tap and not something that happens
 *
 * Reading a file costs a model call, and on a phone it is also somebody's
 * data. A thread that analysed every attachment as it scrolled past would
 * spend both on every photograph anybody ever sent, most of which nobody
 * wants described. So it waits to be asked — which is also why opening a
 * thread where somebody else already ran it still shows the action: tapping
 * returns the stored reading at once and for nothing, because the endpoint is
 * idempotent.
 *
 * ## Why the questions are not kept
 *
 * Nothing on the server stores a question or an answer, which is what keeps
 * one member's questions private from another in a group — there is no row to
 * leak. So the history belongs to `useAsking`, and leaving the thread forgets
 * it. That is the honest consequence of the privacy rule rather than a gap.
 */
import { useState } from 'react';
import { ActivityIndicator, Pressable, Text, TextInput, View } from 'react-native';
import Animated, { FadeIn } from 'react-native-reanimated';

import type { components } from '@toktok/api-client';

import {
  AnalysisError,
  analyseAttachment,
  analysisAction,
  isAnswerable,
  type Analysis,
} from '@/lib/attachment-analysis';
import { Identification, Sources } from '@/components/identification';
import { useAsking } from '@/lib/documents';
import { useTheme, type as typeScale } from '@/lib/theme';

type Attachment = components['schemas']['AttachmentOut'];

export function AttachmentAnalysis({ attachment }: { attachment: Attachment }) {
  const theme = useTheme();

  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [question, setQuestion] = useState('');

  // The same hook the Documents screen uses. A document that came from a
  // message and one uploaded directly are the same thing once there is an id.
  const { exchanges, asking, ask } = useAsking(analysis?.id ?? null);

  const action = analysisAction(attachment.kind);
  // A voice note has no action: its words come from transcription, which is a
  // different pipeline and not this one.
  if (action === null) return null;

  async function read() {
    if (reading) return;
    setReading(true);
    setError(null);
    try {
      setAnalysis(await analyseAttachment(attachment.id));
    } catch (cause) {
      setError(cause instanceof AnalysisError ? cause.message : 'That file could not be read.');
    } finally {
      setReading(false);
    }
  }

  function submit() {
    const asked = question.trim();
    if (!asked) return;
    setQuestion('');
    void ask(asked);
  }

  if (analysis === null) {
    return (
      <View style={{ marginTop: 6, gap: 4 }}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={action}
          onPress={() => void read()}
          disabled={reading}
          hitSlop={8}
          style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}
        >
          {reading && <ActivityIndicator size="small" color={theme.color.accentInk} />}
          <Text
            style={[
              typeScale.caption,
              { fontSize: 11.5, color: theme.color.accentInk, fontWeight: '600' },
            ]}
          >
            {reading ? 'Reading…' : action}
          </Text>
        </Pressable>

        {error && (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
            <Text
              accessibilityRole="alert"
              style={[typeScale.caption, { fontSize: 11, color: theme.color.danger, flexShrink: 1 }]}
            >
              {error}
            </Text>
            {/* Offered again rather than left as a dead end: on a phone the
                commonest cause is a request that lost the network. */}
            <Pressable accessibilityRole="button" onPress={() => void read()} hitSlop={8}>
              <Text
                style={[
                  typeScale.caption,
                  { fontSize: 11, color: theme.color.accentInk, fontWeight: '600' },
                ]}
              >
                Try again
              </Text>
            </Pressable>
          </View>
        )}
      </View>
    );
  }

  return (
    <Animated.View
      entering={FadeIn.duration(180)}
      style={{
        marginTop: 6,
        gap: theme.space[2],
        padding: theme.space[3],
        borderRadius: theme.radius.md,
        borderWidth: 1,
        borderColor: theme.color.ruleSoft,
        backgroundColor: theme.color.surface,
      }}
    >
      {analysis.product ? <Identification product={analysis.product} /> : null}

      {analysis.summary ? (
        <Text style={[typeScale.caption, { fontSize: 12, color: theme.color.inkMid }]}>
          {analysis.summary}
        </Text>
      ) : (
        <Text style={[typeScale.caption, { fontSize: 12, color: theme.color.inkSoft }]}>
          {analysis.error ?? 'Nothing could be read from this file.'}
        </Text>
      )}

      {analysis.key_points.length > 0 && (
        <View style={{ gap: 2 }}>
          {analysis.key_points.map((point) => (
            <Text
              key={point}
              style={[typeScale.caption, { fontSize: 11.5, color: theme.color.inkSoft }]}
            >
              — {point}
            </Text>
          ))}
        </View>
      )}

      {analysis.details_partial && (
        // The distinction somebody acts on: an empty list means "not in the
        // part that was read", not "this file has none".
        <Text style={[typeScale.caption, { fontSize: 11, color: theme.color.inkSoft }]}>
          This file is long — the details come from the earlier part of it.
        </Text>
      )}

      {exchanges.map((exchange) => (
        <View
          key={exchange.id}
          style={{
            gap: 3,
            borderTopWidth: 1,
            borderTopColor: theme.color.ruleSoft,
            paddingTop: theme.space[2],
          }}
        >
          <Text
            style={[
              typeScale.caption,
              { fontSize: 11.5, color: theme.color.ink, fontWeight: '600' },
            ]}
          >
            {exchange.question}
          </Text>

          {exchange.error ? (
            <Text style={[typeScale.caption, { fontSize: 11.5, color: theme.color.danger }]}>
              {exchange.error}
            </Text>
          ) : exchange.answer === null ? (
            <ActivityIndicator size="small" color={theme.color.inkSoft} />
          ) : exchange.answer.found ? (
            <View style={{ gap: 3 }}>
              <Text style={[typeScale.caption, { fontSize: 11.5, color: theme.color.inkMid }]}>
                {exchange.answer.answer}
              </Text>
              {exchange.answer.grounded ? <Sources sources={exchange.answer.sources} /> : null}
              {exchange.answer.quotes.map((quote, index) => (
                <View
                  key={index}
                  style={{
                    borderLeftWidth: 2,
                    borderLeftColor: theme.color.accent,
                    paddingLeft: theme.space[2],
                  }}
                >
                  <Text style={[typeScale.caption, { fontSize: 11, color: theme.color.inkSoft }]}>
                    “{quote}”
                  </Text>
                </View>
              ))}
            </View>
          ) : exchange.answer.asked_back ? (
            // Asked back, not failed: we could not tell what the product is,
            // and one question settles it. Pricing a guess is the output
            // this avoids.
            <Text style={[typeScale.caption, { fontSize: 11.5, color: theme.color.ink }]}>
              {exchange.answer.asked_back}
            </Text>
          ) : (
            // Not an error. Said plainly, because a file that does not cover
            // something is the ordinary case.
            <Text style={[typeScale.caption, { fontSize: 11.5, color: theme.color.inkSoft }]}>
              This file does not say.
            </Text>
          )}
        </View>
      ))}

      {isAnswerable(analysis) && (
        <View
          style={{
            flexDirection: 'row',
            alignItems: 'center',
            gap: theme.space[2],
            borderTopWidth: 1,
            borderTopColor: theme.color.ruleSoft,
            paddingTop: theme.space[2],
          }}
        >
          <TextInput
            value={question}
            onChangeText={setQuestion}
            placeholder="Ask about this file"
            placeholderTextColor={theme.color.inkSoft}
            cursorColor={theme.color.accent}
            selectionColor={theme.color.accent}
            returnKeyType="send"
            onSubmitEditing={submit}
            accessibilityLabel="Ask about this file"
            style={[
              typeScale.caption,
              {
                flex: 1,
                fontSize: 12,
                color: theme.color.ink,
                borderWidth: 1,
                borderColor: theme.color.rule,
                borderRadius: theme.radius.sm,
                backgroundColor: theme.color.ground,
                paddingHorizontal: theme.space[2],
                paddingVertical: theme.space[2],
              },
            ]}
          />
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Ask"
            onPress={submit}
            disabled={asking || question.trim().length === 0}
            hitSlop={8}
          >
            <Text
              style={[
                typeScale.caption,
                {
                  fontSize: 11.5,
                  fontWeight: '600',
                  color: theme.color.accentInk,
                  opacity: asking || question.trim().length === 0 ? 0.5 : 1,
                },
              ]}
            >
              {asking ? 'Reading' : 'Ask'}
            </Text>
          </Pressable>
        </View>
      )}
    </Animated.View>
  );
}
