/**
 * The tasks Tok-Tok heard, waiting on a decision.
 *
 * A section above the four views rather than a fifth tab. Four fit across a
 * phone without scrolling, which is most of the point of there being four
 * rather than seven — and a fifth would spend that on a view which is empty
 * for most people most of the time.
 *
 * The section suits these rows better anyway. They are the only ones on the
 * screen *blocked on the reader*: until each is confirmed or dismissed it
 * does nothing at all. They arrive in bursts, after a recording. And they go
 * away once decided, which is the opposite of a tab — a tab that is usually
 * empty hides them, while a section that appears only when there is something
 * to decide cannot be missed.
 *
 * ## Both buttons, every time
 *
 * Confirm and Dismiss sit side by side with equal weight, and neither is a
 * swipe. The agent is wrong sometimes and the cost of its two mistakes is not
 * symmetric: a wrongly confirmed task nags somebody about nothing, and a
 * wrongly dismissed one loses something they agreed to do. A swipe makes the
 * second of those a thing you can do with your thumb while scrolling, so
 * there is no swipe here.
 *
 * Dismiss is also not styled as destructive. It is not deleting work — it is
 * telling the agent it misheard, which is ordinary and will happen often.
 *
 * ## Why the importance is editable here and nowhere else
 *
 * `medical` is reminded every five minutes and overrides the person's quiet
 * hours. The extraction prompt is told what that costs, which helps and does
 * not settle it — a model reading "don't forget, it's important" as medical
 * produces a three in the morning alarm about a slide deck.
 *
 * This card is the last cheap place to catch that. The badge shows what the
 * agent decided, tapping it opens the three choices with their actual
 * consequences written out, and the choice travels in the same request as the
 * confirmation. A wrong label fixed here costs one tap; found at 3 a.m. it
 * costs the feature.
 */
import { useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { SUGGESTED } from '@/lib/obligation-views';
import type { ObligationFlow, ViewItem } from '@/lib/obligations';
import { usePlaces, type Place } from '@/lib/places';
import {
  IMPORTANCE_EFFECTS,
  IMPORTANCE_LABELS,
  IMPORTANCES,
  importanceOf,
  type Importance,
} from '@/lib/task-importance';
import { NameThePlace } from '@/components/obligations/name-the-place';
import { decideNamedPlace } from '@/lib/named-place-match';
import {
  TRIGGERS,
  canOffer,
  needsPlace,
  readyToConfirm,
  triggerLabel,
  triggerOf,
  type Trigger,
} from '@/lib/task-triggers';
import { useTheme, type as typeScale } from '@/lib/theme';

export function Suggestions({ flow }: { flow: ObligationFlow }) {
  const theme = useTheme();
  const items = flow.views.suggested ?? [];
  // Fetched once for the section rather than per row. Four suggestions out of
  // one meeting is four cards, and four identical requests for the same list
  // of places would be three too many.
  const places = usePlaces();

  // Nothing to decide, nothing on screen. No empty state, because an empty
  // state here would be a permanent explanation of a feature most people are
  // not using at this moment.
  if (items.length === 0) return null;

  return (
    <View style={{ gap: theme.space[2] }}>
      <Text style={[typeScale.label, { color: theme.color.inkMid }]}>
        {SUGGESTED.heading(items.length)}
      </Text>
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{SUGGESTED.explain}</Text>

      {items.map((item) => (
        <SuggestionRow
          key={item.id}
          item={item}
          flow={flow}
          places={places.places}
          refreshPlaces={places.refresh}
        />
      ))}
    </View>
  );
}

function SuggestionRow({
  item,
  flow,
  places,
  refreshPlaces,
}: {
  item: ViewItem;
  flow: ObligationFlow;
  places: Place[];
  /**
   * Re-read the saved places.
   *
   * Called after a looked-up place is confirmed, because that place is new:
   * without it the row would hold an id the list it renders from has never
   * heard of, and the label beside the trigger would come back empty.
   */
  refreshPlaces: () => void;
}) {
  const theme = useTheme();
  // What will be sent, starting from what the agent decided. Local to the
  // row, because changing it is part of confirming rather than a separate
  // edit: nothing is written until Confirm is pressed.
  const [importance, setImportance] = useState<Importance>(() => importanceOf(item.importance));
  const [picking, setPicking] = useState(false);

  // What will remind them, and where. Starts from what the agent proposed,
  // which for a recording is almost always nothing — the extraction fills in
  // `where` as words when somebody said a place, and matching those words to
  // a saved place is a decision for the person rather than the model.
  const [trigger, setTrigger] = useState<Trigger>(() => triggerOf(item.trigger));
  const [placeId, setPlaceId] = useState<string | null>(item.place_id ?? null);
  const [choosingWhen, setChoosingWhen] = useState(false);
  // They waved the lookup away. The saved places are offered instead —
  // a geocoder can be confidently wrong about a local name, and a card
  // with no way out of it is a dead end on somebody's own task.
  const [gaveUpNaming, setGaveUpNaming] = useState(false);
  // Whether the person actually chose a trigger on this card.
  //
  // Without this, Confirm sent `trigger: 'none'` whether or not anybody had
  // opened the picker — so an untouched card overwrote whatever the
  // extraction had proposed with the default, and a card that lost its state
  // to a remount silently confirmed the wrong thing. A key that was not
  // touched is not sent.
  const [chose, setChose] = useState(false);
  // Why the last attempt failed, on this card.
  //
  // Per card rather than per screen. Four suggestions out of one meeting is
  // four cards and the screen has one error slot, so a message there cannot
  // say which card it is about — and the card that was tapped is the only
  // place it belongs. The flow still sets its own, for anything that is not
  // about a single row.
  const [refused, setRefused] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const hasDeadline = item.deadline_at !== null && item.deadline_at !== undefined;
  /**
   * What the place this task named means here.
   *
   * The whole of this card's half of the reported bug. "Meet friend Rahul
   * near Hitec City on the way to the office" was saved as "When I am near
   * Home": the extraction had captured "Hitec City" perfectly and this card
   * attached Home anyway, because Home was the only saved place and one
   * saved place was treated as no choice to make.
   *
   * That rule was corrected once, in `remind-where.tsx`. This card is a
   * second copy of the same decision and did not get it — and this is the
   * card a task from a recording is confirmed on, so it is the one that ran
   * first and did the damage. The decision is shared now; see
   * `named-place-match.ts`.
   */
  const place = decideNamedPlace(item, places);
  const offered = TRIGGERS.filter((option) =>
    canOffer(option, {
      placeCount: places.length,
      hasDeadline,
      // A task that named somewhere can be set to fire there even when
      // nothing has been saved yet — the lookup is what supplies the place.
      namedPlace: place.named !== null,
    }),
  );
  const chosenPlace = places.find((place) => place.id === placeId) ?? null;
  const sendable = readyToConfirm(trigger, { placeId, hasDeadline });

  return (
    <View
      style={{
        backgroundColor: theme.color.accentWash,
        borderRadius: theme.radius.md,
        padding: theme.space[4],
        gap: theme.space[3],
      }}
    >
      <Text style={[typeScale.body, { color: theme.color.ink }]}>{item.title}</Text>

      {/* The context, as one line of plain text. Chips were the obvious
          alternative and are worse here: three of them on a narrow screen
          wrap into a second row and start to look like controls, and none of
          this is tappable. */}
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{contextOf(item)}</Text>

      {/* When it should remind them. Collapsed to a badge like the importance
          below it, and for the same reason: four suggestions out of one
          meeting is four cards, and two expanded pickers on each would be a
          settings screen rather than a list.

          "No reminder" is the default, and it is the honest one. Most of what
          this feature produces is a line in a list somebody reads tomorrow;
          attaching a notification to every one by default would be the agent
          choosing to interrupt on its own, which is what the gate exists to
          prevent. */}
      {choosingWhen ? (
        <View style={{ gap: theme.space[2] }}>
          {offered.map((option) => {
            const on = option === trigger;
            return (
              <Pressable
                key={option}
                onPress={() => {
                  setChose(true);
                  setTrigger(option);
                  if (!needsPlace(option)) {
                    setPlaceId(null);
                    setChoosingWhen(false);
                    return;
                  }
                  // Only what can be known without asking: the saved place
                  // the words point at, or the single saved place when the
                  // task named nowhere. Never the only saved place as a
                  // stand-in for a locality somebody actually said.
                  if (place.obvious) setPlaceId(place.obvious.id);
                  // Stay open whenever there is a question left — a name to
                  // look up, or more than one saved place to choose between.
                  setChoosingWhen(place.mustAsk || places.length > 1);
                }}
                accessibilityRole="radio"
                accessibilityState={{ selected: on }}
                style={{
                  minHeight: 44,
                  justifyContent: 'center',
                  paddingHorizontal: theme.space[3],
                  borderRadius: theme.radius.sm,
                  borderWidth: 1.5,
                  borderColor: on ? theme.color.accent : theme.color.rule,
                  backgroundColor: on ? theme.color.surface : 'transparent',
                }}
              >
                <Text
                  style={[
                    typeScale.body,
                    {
                      color: on ? theme.color.accent : theme.color.ink,
                      fontWeight: on ? '600' : '400',
                    },
                  ]}
                >
                  {triggerLabel(option, null)}
                </Text>
              </Pressable>
            );
          })}

          {/* The place the task itself named, looked up once.
              *
              * Offered before the saved places, because for a task that said
              * "Hitec City" every saved place is the wrong answer and making
              * somebody scroll past them to find that out is the long way
              * round. Offered *alongside* them rather than instead, because
              * the extraction can be wrong about which name is the place.
              *
              * Biased by where this phone is, which is how "Hitec City"
              * comes back as the one in Hyderabad — see `searchBias`. */}
          {needsPlace(trigger) && place.mustAsk && !gaveUpNaming && (
            <NameThePlace
              said={place.named!}
              onChosen={(chosen) => {
                setPlaceId(chosen.id);
                setChoosingWhen(false);
                void refreshPlaces();
              }}
              onGiveUp={() => setGaveUpNaming(true)}
            />
          )}

          {/* Which place, when there is more than one — or when the task
              named one and the person has waved the lookup away. */}
          {needsPlace(trigger) && (places.length > 1 || (place.mustAsk && gaveUpNaming)) && (
            <View style={{ gap: theme.space[2] }}>
              <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>
                Which place
              </Text>
              {places.map((place) => {
                const on = place.id === placeId;
                return (
                  <Pressable
                    key={place.id}
                    onPress={() => {
                      setPlaceId(place.id);
                      setChoosingWhen(false);
                    }}
                    accessibilityRole="radio"
                    accessibilityState={{ selected: on }}
                    style={{
                      minHeight: 44,
                      justifyContent: 'center',
                      paddingHorizontal: theme.space[3],
                      borderRadius: theme.radius.sm,
                      borderWidth: 1.5,
                      borderColor: on ? theme.color.accent : theme.color.rule,
                    }}
                  >
                    <Text
                      style={[
                        typeScale.body,
                        { color: on ? theme.color.accent : theme.color.ink },
                      ]}
                    >
                      {place.label}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
          )}
        </View>
      ) : (
        <Pressable
          onPress={() => setChoosingWhen(true)}
          accessibilityRole="button"
          accessibilityLabel={`Remind me: ${triggerLabel(
            trigger,
            chosenPlace?.label ?? null,
          )}. Tap to change.`}
          hitSlop={6}
          style={{ alignSelf: 'flex-start' }}
        >
          <View
            style={{
              flexDirection: 'row',
              alignItems: 'center',
              gap: theme.space[2],
              paddingVertical: theme.space[1],
              paddingHorizontal: theme.space[3],
              borderRadius: theme.radius.sm,
              borderWidth: 1,
              borderColor: theme.color.rule,
              backgroundColor: theme.color.surface,
            }}
          >
            <Text style={[typeScale.caption, { color: theme.color.ink, fontWeight: '600' }]}>
              {triggerLabel(trigger, chosenPlace?.label ?? null)}
            </Text>
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>Change</Text>
          </View>
        </Pressable>
      )}

      {/* Only when a place trigger is chosen and nowhere has been saved. The
          fix is on another screen, so it says which one. */}
      {needsPlace(trigger) && places.length === 0 && (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          Save a place first — Profile, under Saved places.
        </Text>
      )}

      {/* What it will do if confirmed, and the way to change it. Collapsed to
          one badge by default: three segmented buttons on every row would
          make a list of four suggestions look like a settings screen. */}
      {picking ? (
        <View style={{ gap: theme.space[2] }}>
          <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
            {IMPORTANCES.map((option) => (
              <Pressable
                key={option}
                onPress={() => {
                  setImportance(option);
                  setPicking(false);
                }}
                accessibilityRole="radio"
                accessibilityState={{ selected: option === importance }}
                accessibilityLabel={`${IMPORTANCE_LABELS[option]}. ${IMPORTANCE_EFFECTS[option]}`}
                style={{
                  flex: 1,
                  minHeight: 44,
                  alignItems: 'center',
                  justifyContent: 'center',
                  borderRadius: theme.radius.sm,
                  borderWidth: 1.5,
                  borderColor: option === importance ? theme.color.accent : theme.color.rule,
                  backgroundColor:
                    option === importance ? theme.color.surface : 'transparent',
                }}
              >
                <Text
                  style={[
                    typeScale.caption,
                    {
                      color: option === importance ? theme.color.accent : theme.color.inkMid,
                      fontWeight: option === importance ? '600' : '400',
                    },
                  ]}
                >
                  {IMPORTANCE_LABELS[option]}
                </Text>
              </Pressable>
            ))}
          </View>
          {/* The consequence of whatever is selected, spelled out. This is the
              sentence the whole picker exists for. */}
          <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
            {IMPORTANCE_EFFECTS[importance]}
          </Text>
        </View>
      ) : (
        <Pressable
          onPress={() => setPicking(true)}
          accessibilityRole="button"
          accessibilityLabel={`Importance: ${IMPORTANCE_LABELS[importance]}. ${IMPORTANCE_EFFECTS[importance]} Tap to change.`}
          hitSlop={6}
          style={{ alignSelf: 'flex-start' }}
        >
          <View
            style={{
              flexDirection: 'row',
              alignItems: 'center',
              gap: theme.space[2],
              paddingVertical: theme.space[1],
              paddingHorizontal: theme.space[3],
              borderRadius: theme.radius.sm,
              borderWidth: 1,
              borderColor: theme.color.rule,
              backgroundColor: theme.color.surface,
            }}
          >
            <Text style={[typeScale.caption, { color: theme.color.ink, fontWeight: '600' }]}>
              {IMPORTANCE_LABELS[importance]}
            </Text>
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>Change</Text>
          </View>
        </Pressable>
      )}

      <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
        <Choice
          label="Confirm"
          tone="accent"
          // Everything chosen on the card travels with the confirmation
          // rather than as separate edits, so there is no instant in which a
          // confirmed task carries a label or a trigger somebody has just
          // changed — and no window in which it is live with neither.
          disabled={!sendable || busy}
          onPress={() => {
            setRefused(null);
            setBusy(true);
            void flow
              .confirmTask(item, {
                importance,
                // Only when it was chosen here. An untouched card must not
                // overwrite what the extraction proposed with this card's
                // default — see `chose`.
                ...(chose
                  ? {
                      trigger,
                      // Explicitly null when there is no place, so switching
                      // from "when I reach Home" back to "no reminder"
                      // clears the place rather than leaving it attached to
                      // a trigger that ignores it.
                      place_id: needsPlace(trigger) ? placeId : null,
                    }
                  : {}),
              })
              .then(setRefused)
              .finally(() => setBusy(false));
          }}
        />
        <Choice
          label="Not a task"
          tone="quiet"
          disabled={busy}
          onPress={() => {
            setRefused(null);
            setBusy(true);
            // `act` reports on the flow rather than returning, so this reads
            // it back from there. Worth the asymmetry: `act` serves four
            // other actions on rows that are not cards, and giving it a
            // return value for this one caller would be the wrong shape for
            // the other four.
            void flow
              .act(item, 'dismiss')
              .then(() => setRefused(flow.error))
              .finally(() => setBusy(false));
          }}
        />
      </View>

      {refused && (
        <Text
          accessibilityRole="alert"
          style={[typeScale.caption, { color: theme.color.danger }]}
        >
          {refused}
        </Text>
      )}
    </View>
  );
}

/**
 * Who asked, where it applies, when it is due, and whether it insists.
 *
 * Assembled from whatever is actually known rather than printed with gaps.
 * Most of these are null most of the time — a tiffin mentioned at home has a
 * place and no deadline; a deck agreed in a meeting has a deadline and no
 * place — and a row reading "Asked by — · — · normal" is worse than a short
 * one.
 */
function contextOf(item: ViewItem): string {
  const parts: string[] = [];

  const who = item.other_party_name ?? item.asked_by_text;
  if (who) parts.push(`Asked by ${who}`);

  if (item.place_text) parts.push(item.place_text);

  if (item.deadline_at) {
    try {
      parts.push(
        new Date(item.deadline_at).toLocaleString(undefined, {
          weekday: 'short',
          hour: 'numeric',
          minute: '2-digit',
        }),
      );
    } catch {
      // A locale the engine does not have. The task and the rest of the line
      // are still worth showing.
    }
  }

  // No importance here. It used to be printed in this line, and now has its
  // own badge directly below — saying it twice would make the badge look like
  // a repeat rather than a control.
  if (item.source_kind === 'recording') parts.push('Heard in a recording');
  else if (item.source_kind === 'message') parts.push('Read in a chat');

  return parts.join(' · ');
}

function Choice({
  label,
  tone,
  onPress,
  disabled = false,
}: {
  label: string;
  tone: 'accent' | 'quiet';
  onPress: () => void;
  disabled?: boolean;
}) {
  const theme = useTheme();
  const accent = tone === 'accent';

  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled }}
      style={{
        flex: 1,
        opacity: disabled ? 0.4 : 1,
        minHeight: 44,
        alignItems: 'center',
        justifyContent: 'center',
        borderRadius: theme.radius.sm,
        borderWidth: 1.5,
        borderColor: accent ? theme.color.accent : theme.color.rule,
        backgroundColor: accent ? theme.color.accent : 'transparent',
      }}
    >
      <Text
        style={[
          typeScale.body,
          {
            color: accent ? theme.color.surface : theme.color.inkMid,
            fontWeight: accent ? '600' : '400',
          },
        ]}
      >
        {label}
      </Text>
    </Pressable>
  );
}
