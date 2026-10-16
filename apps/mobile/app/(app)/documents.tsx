/**
 * Documents, on a phone.
 *
 * Two states in one screen: a list of what you have uploaded, and — once you
 * open one — the questions you have asked it. Opening a document is a state
 * change rather than a route, because coming back to the list is the common
 * move and a pushed screen would put a back gesture between you and it.
 *
 * The answers are the point, and they are rendered honestly. "Not in this
 * document" is shown as a plain statement rather than an error, because most
 * documents do not answer most questions and a system that treats that as a
 * failure teaches people to distrust the ones it does answer. Quotes are
 * shown beneath every answer so a claim can be checked against the words it
 * came from.
 */
import { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  RefreshControl,
  ScrollView,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { bottomInset, useKeyboardHeight } from '@/lib/keyboard';
import Animated, { FadeIn } from 'react-native-reanimated';

import { Identification, Sources } from '@/components/identification';
import { PhotoCaptureButton } from '@/components/photo-capture';
import { Button, EmptyState, Screen } from '@/components/ui';
import { useAsking, useDocuments, type DocumentSummary } from '@/lib/documents';
import { useTheme, type as typeScale } from '@/lib/theme';

export default function DocumentsScreen() {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const keyboard = useKeyboardHeight();
  const { documents, loading, busy, error, refresh, upload, sendPhoto, remove } =
    useDocuments();

  const [open, setOpen] = useState<DocumentSummary | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [question, setQuestion] = useState('');
  const { exchanges, asking, ask, reset } = useAsking(open?.id ?? null);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    await refresh();
    setRefreshing(false);
  }, [refresh]);

  const openDocument = useCallback(
    (document: DocumentSummary) => {
      reset();
      setQuestion('');
      setOpen(document);
    },
    [reset],
  );

  const submit = useCallback(async () => {
    const asked = question;
    setQuestion('');
    await ask(asked);
  }, [ask, question]);

  // --- one document, and the questions asked of it ------------------------
  if (open) {
    const answerable = open.status === 'ready';

    return (
      <Screen>
        <ScrollView
          contentContainerStyle={{
            padding: theme.space[4],
            paddingTop: insets.top + theme.space[3],
            // Room for the keyboard: this view holds the question box.
            paddingBottom: bottomInset({ keyboard, safeArea: theme.space[6] }),
            gap: theme.space[4],
          }}
          keyboardShouldPersistTaps="handled"
        >
          <Pressable onPress={() => setOpen(null)} hitSlop={12}>
            <Text style={[typeScale.label, { color: theme.color.accent }]}>‹ All documents</Text>
          </Pressable>

          <View style={{ gap: theme.space[2] }}>
            <Text style={[typeScale.title, { color: theme.color.ink }]}>{open.filename}</Text>
            {open.product ? <Identification product={open.product} /> : null}

            {open.summary ? (
              <Text style={[typeScale.body, { color: theme.color.inkMid }]}>{open.summary}</Text>
            ) : null}
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              {[
                open.page_count ? `${open.page_count} pages` : null,
                `${open.chunk_count} passages indexed`,
              ]
                .filter(Boolean)
                .join(' · ')}
            </Text>
          </View>

          {open.key_points.length > 0 ? (
            <View style={{ gap: theme.space[2] }}>
              <Text style={[typeScale.label, { color: theme.color.inkSoft }]}>What matters</Text>
              {open.key_points.map((point) => (
                <View key={point} style={{ flexDirection: 'row', gap: theme.space[2] }}>
                  <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>•</Text>
                  <Text style={[typeScale.body, { color: theme.color.inkMid, flex: 1 }]}>
                    {point}
                  </Text>
                </View>
              ))}
            </View>
          ) : null}

          {open.details.length > 0 ? (
            <View style={{ gap: theme.space[2] }}>
              <Text style={[typeScale.label, { color: theme.color.inkSoft }]}>Details</Text>
              <View
                style={{
                  borderWidth: 1,
                  borderColor: theme.color.rule,
                  borderRadius: theme.radius.lg,
                  overflow: 'hidden',
                }}
              >
                {open.details.map((detail, index) => (
                  <View
                    key={`${detail.label}:${detail.value}`}
                    style={{
                      padding: theme.space[3],
                      gap: theme.space[1],
                      borderTopWidth: index === 0 ? 0 : 1,
                      borderTopColor: theme.color.rule,
                      backgroundColor: theme.color.surface,
                    }}
                  >
                    <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                      {detail.label}
                    </Text>
                    {/* Selectable, because the whole point of pulling an
                        account number out of a document is to paste it
                        somewhere. Monospaced so 1 and l are distinguishable. */}
                    <Text
                      selectable
                      style={[
                        typeScale.body,
                        { color: theme.color.ink, fontFamily: 'monospace' },
                      ]}
                    >
                      {detail.value}
                    </Text>
                  </View>
                ))}
              </View>
            </View>
          ) : null}

          {/* Only when true. Otherwise an empty Details list would say "this
              document states none of these" while sometimes meaning "we
              stopped reading before we reached them". */}
          {open.details_partial ? (
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              This document is long — details were read from the earlier part of
              it. Ask a question to search all of it.
            </Text>
          ) : null}

          {!answerable ? (
            <View
              style={{
                padding: theme.space[3],
                borderRadius: theme.radius.md,
                backgroundColor: theme.color.dangerWash,
              }}
            >
              <Text style={[typeScale.body, { color: theme.color.danger }]}>
                {open.error ?? 'This document is still being read.'}
              </Text>
            </View>
          ) : null}

          {exchanges.map((exchange) => (
            <Animated.View key={exchange.id} entering={FadeIn} style={{ gap: theme.space[2] }}>
              <Text style={[typeScale.label, { color: theme.color.ink }]}>{exchange.question}</Text>

              {exchange.error ? (
                <Text style={[typeScale.body, { color: theme.color.danger }]}>
                  {exchange.error}
                </Text>
              ) : exchange.answer === null ? (
                <ActivityIndicator color={theme.color.accent} />
              ) : exchange.answer.found ? (
                <View style={{ gap: theme.space[2] }}>
                  <Text style={[typeScale.body, { color: theme.color.inkMid }]}>
                    {exchange.answer.answer}
                  </Text>
                  {exchange.answer.grounded ? (
                    <Sources sources={exchange.answer.sources} />
                  ) : null}
                  {exchange.answer.quotes.map((quote, index) => (
                    <View
                      key={index}
                      style={{
                        borderLeftWidth: 2,
                        borderLeftColor: theme.color.accent,
                        paddingLeft: theme.space[3],
                      }}
                    >
                      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                        “{quote}”
                      </Text>
                    </View>
                  ))}
                </View>
              ) : exchange.answer.asked_back ? (
                // Asked back, not failed. One question settles which product
                // it is; guessing and then answering about the guess does
                // not.
                <Text style={[typeScale.body, { color: theme.color.ink }]}>
                  {exchange.answer.asked_back}
                </Text>
              ) : (
                // Not an error. Said plainly, because a document that does
                // not cover something is the ordinary case.
                <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>
                  This document does not say.
                </Text>
              )}
            </Animated.View>
          ))}

          {answerable ? (
            <View style={{ gap: theme.space[2] }}>
              <TextInput
                value={question}
                onChangeText={setQuestion}
                placeholder="Ask this document something"
                placeholderTextColor={theme.color.inkSoft}
                multiline
                style={[
                  typeScale.body,
                  {
                    color: theme.color.ink,
                    backgroundColor: theme.color.surface,
                    borderWidth: 1,
                    borderColor: theme.color.rule,
                    borderRadius: theme.radius.md,
                    padding: theme.space[3],
                    minHeight: 64,
                  },
                ]}
              />
              <Button
                label={asking ? 'Reading…' : 'Ask'}
                onPress={submit}
                disabled={asking || !question.trim()}
              />
            </View>
          ) : null}
        </ScrollView>
      </Screen>
    );
  }

  // --- the list -----------------------------------------------------------
  return (
    <Screen>
      <ScrollView
        contentContainerStyle={{
          padding: theme.space[4],
          paddingTop: insets.top + theme.space[3],
          paddingBottom: bottomInset({ keyboard, safeArea: theme.space[6] }),
          gap: theme.space[3],
        }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} />}
      >
        <Text style={[typeScale.display, { color: theme.color.ink }]}>Documents</Text>

        <Button
          label={busy ? 'Reading the file…' : 'Upload a document'}
          onPress={upload}
          disabled={busy}
        />
        {/* Beneath the picker rather than beside it: photographing something
            is the less common of the two, and a row of two equal buttons
            would make choosing one a decision rather than a glance. */}
        <PhotoCaptureButton
          onUse={sendPhoto}
          disabled={busy}
          busyLabel={busy ? 'Reading…' : null}
        />
        {error ? (
          <Text style={[typeScale.caption, { color: theme.color.danger }]}>{error}</Text>
        ) : null}

        {loading && documents.length === 0 ? (
          <ActivityIndicator color={theme.color.accent} />
        ) : documents.length === 0 ? (
          // A fixed height rather than flex: `EmptyState` stretches to fill
          // its parent, and inside a scroll view's content container there is
          // nothing to fill, so it would collapse to the height of its text.
          <View style={{ minHeight: 280 }}>
            <EmptyState
              title="Nothing to read yet"
              detail="Upload a PDF or a text file and ask it questions. Answers come from the document itself, with the words they came from."
            />
          </View>
        ) : (
          documents.map((document) => (
            <Pressable
              key={document.id}
              onPress={() => openDocument(document)}
              onLongPress={() => remove(document.id)}
              style={{
                padding: theme.space[4],
                borderRadius: theme.radius.lg,
                borderWidth: 1,
                borderColor: theme.color.rule,
                backgroundColor: theme.color.surface,
                gap: theme.space[1],
              }}
            >
              <Text numberOfLines={1} style={[typeScale.label, { color: theme.color.ink }]}>
                {document.filename}
              </Text>
              <Text numberOfLines={2} style={[typeScale.caption, { color: theme.color.inkMid }]}>
                {document.status === 'ready'
                  ? (document.summary ?? `${document.chunk_count} passages indexed`)
                  : (document.error ?? 'Still being read…')}
              </Text>
            </Pressable>
          ))
        )}
      </ScrollView>
    </Screen>
  );
}
