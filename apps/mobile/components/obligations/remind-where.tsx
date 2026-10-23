/**
 * Changing when a live task reminds you, from the row it is on.
 *
 * ## Why this exists
 *
 * A task confirmed with the wrong trigger — or with none, which is what
 * happens when the suggestion card loses its state to a remount between
 * picking and confirming — could not be changed. The row offered Done,
 * Snooze and Cancel, and the trigger picker lived only on the suggestion
 * card, which the task had already left. The only way back was to cancel it
 * and record the conversation again, which is not a way back.
 *
 * So the same `PATCH` the suggestion card's corrections go through is
 * reachable here too. One endpoint, two entry points, and the second one is
 * the one that makes the first one's mistakes cheap.
 *
 * ## Collapsed, and quiet about it
 *
 * Shown as one line that states the current arrangement — "Reminds you when
 * you leave Home" — or an invitation when there is none: "Remind me
 * somewhere…". Most tasks have no trigger and want none, so this must not
 * look like something that needs attention: it is the answer to "can I make
 * this one remind me", asked by somebody who has already decided it should.
 *
 * It is on every live task, including when no place has been saved yet. It
 * used to hide itself in that case, which made the feature invisible to
 * precisely the people who had never used it — tapping it now says what to
 * do first instead of there being nothing to tap.
 */
import { useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { NameThePlace } from '@/components/obligations/name-the-place';
import { usePlaceConsent } from '@/components/location/place-consent';
import type { ObligationFlow, ViewItem } from '@/lib/obligations';
import type { PlacesFlow } from '@/lib/places';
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

export function RemindWhere({
  item,
  flow,
  places,
}: {
  item: ViewItem;
  flow: ObligationFlow;
  /**
   * The saved places, fetched once by the list.
   *
   * Passed in rather than read with `usePlaces()` here, which is what this
   * did: a hook per row meant one `GET /v1/places` per task on screen —
   * eight rows, eight identical requests — and a row whose request happened
   * to fail silently hid its own reminder line while its neighbours kept
   * theirs.
   */
  places: PlacesFlow;
}) {
  const theme = useTheme();
  // A place trigger is the one thing in this app that needs location *all the
  // time*, and until now nothing in this path asked for it. See
  // `place-consent.tsx`: the reminder was unreachable by construction.
  const consent = usePlaceConsent();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  // A trigger chosen but not yet sent, because it needs a place and there is
  // more than one to choose from. Held so the next tap picks the place rather
  // than sending something the server would refuse.
  const [pending, setPending] = useState<Trigger | null>(null);
  // Whether the one-time "which Manikonda?" card is open, and whether this
  // person has waved it away for this task.
  const [naming, setNaming] = useState(false);
  const [gaveUp, setGaveUp] = useState(false);

  const current = triggerOf(item.trigger);
  const currentPlace = places.places.find((place) => place.id === item.place_id) ?? null;
  /**
   * A place this task named that is not yet a place on the map.
   *
   * "Meet Hari at Manikonda" arrives with `place_text` and no `place_id`,
   * and until now that task could not be set to fire anywhere: the picker
   * below only ever offered saved places, and a locality nobody had saved
   * was not among them. This is the gap the one-time confirmation fills.
   *
   * Only offered while there is no place yet. Once answered the task has a
   * `place_id` like any other and the ordinary picker is the right tool for
   * changing it.
   */
  const unplacedName = item.place_id ? null : (item.place_text?.trim() ?? null);
  // Nothing saved to fire at. The line is still shown — see below.
  const nowhereYet = places.places.length === 0;

  const hasDeadline = item.deadline_at !== null && item.deadline_at !== undefined;
  const offered = TRIGGERS.filter((option) =>
    canOffer(option, { placeCount: places.places.length, hasDeadline }),
  );

  async function choose(option: Trigger) {
    // One place is not a choice, as on the suggestion card.
    const place =
      needsPlace(option) && places.places.length === 1 ? places.places[0]!.id : null;

    if (needsPlace(option) && places.places.length > 1) {
      // Needs a place and there is more than one. Left open so the place
      // list below is what gets tapped next, rather than sending something
      // the server would refuse.
      setPending(option);
      return;
    }

    if (!readyToConfirm(option, { placeId: place, hasDeadline })) {
      setRefused('Choose a place for that reminder.');
      return;
    }

    await send(option, place);
  }

  async function send(option: Trigger, place: string | null) {
    setBusy(true);
    setRefused(null);
    const why = await flow.retrigger(item, {
      trigger: option,
      place_id: needsPlace(option) ? place : null,
    });
    setRefused(why);
    setBusy(false);
    if (why === null) {
      setOpen(false);
      setPending(null);
      // Saved first, then the permission. In that order deliberately: if the
      // ask is declined the trigger is still recorded, the row says what it
      // is waiting for, and the line below says why nothing will happen yet.
      // Asking first and refusing to save would lose the decision as well as
      // the permission.
      if (needsPlace(option) && !consent.watching) consent.ask();
    }
  }

  // Set to fire at a place, and the phone cannot watch one. The honest
  // version of "Reminds you · When I leave Home", which on its own reads as
  // a promise the app is in no position to keep.
  const setButNotWatching = needsPlace(current) && !consent.watching;

  return (
    <View style={{ gap: theme.space[2] }}>
      {consent.element}
      <Pressable
        onPress={() => setOpen((shown) => !shown)}
        disabled={busy}
        accessibilityRole="button"
        accessibilityLabel={`Reminder: ${triggerLabel(current, currentPlace?.label ?? null)}. Tap to change.`}
        hitSlop={6}
      >
        <Text style={[typeScale.caption, { color: theme.color.accent }]}>
          {current === 'none'
            ? 'Remind me somewhere…'
            : `Reminds you · ${triggerLabel(current, currentPlace?.label ?? null)}`}
        </Text>
      </Pressable>

      {/* The words the task named, offered as a question before the list of
          saved places — because for a task that said "Manikonda" the saved
          places are all the wrong answer, and making somebody scroll past
          them to find out is the long way round. */}
      {open && unplacedName && !gaveUp && !naming && (
        <Pressable
          onPress={() => setNaming(true)}
          hitSlop={6}
          accessibilityRole="button"
          accessibilityLabel={`Set this to remind you at ${unplacedName}`}
        >
          <Text style={[typeScale.caption, { color: theme.color.accent }]}>
            Remind me at “{unplacedName}”…
          </Text>
        </Pressable>
      )}

      {open && naming && unplacedName && (
        <NameThePlace
          said={unplacedName}
          onChosen={(place) => {
            setNaming(false);
            // Straight to the trigger. The person asked for a reminder at
            // this place; answering "which one" and then making them pick a
            // trigger as well would be two questions for one decision.
            void places.refresh();
            void send(current === 'none' ? 'arrive' : current, place.id);
          }}
          onGiveUp={() => {
            setNaming(false);
            setGaveUp(true);
          }}
        />
      )}

      {open && nowhereYet && !hasDeadline && !unplacedName && (
        /* Opened with nothing to offer.
         *
         * This used to render nothing at all — the line was hidden whenever
         * no place was saved, so the one feature that needed a place was
         * invisible to exactly the people who had not saved one. A reminder
         * that cannot be set yet is worth a sentence saying what it needs;
         * silence reads as "this app cannot do that". */
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          Save a place in Profile → Places first, and this can remind you when
          you arrive there or leave.
        </Text>
      )}

      {open && (
        <View style={{ gap: theme.space[2] }}>
          {(pending === null ? offered : []).map((option) => (
            <Pressable
              key={option}
              onPress={() => void choose(option)}
              disabled={busy}
              accessibilityRole="radio"
              accessibilityState={{ selected: option === current }}
              style={{
                minHeight: 44,
                justifyContent: 'center',
                paddingHorizontal: theme.space[3],
                borderRadius: theme.radius.sm,
                borderWidth: 1.5,
                borderColor: option === current ? theme.color.accent : theme.color.rule,
              }}
            >
              <Text
                style={[
                  typeScale.body,
                  { color: option === current ? theme.color.accent : theme.color.ink },
                ]}
              >
                {triggerLabel(option, null)}
              </Text>
            </Pressable>
          ))}

          {/* Which place, when the chosen trigger needs one and there is more
              than one to choose from. */}
          {pending !== null &&
            places.places.map((place) => (
              <Pressable
                key={place.id}
                onPress={() => void send(pending, place.id)}
                disabled={busy}
                accessibilityRole="radio"
                accessibilityState={{ selected: place.id === item.place_id }}
                style={{
                  minHeight: 44,
                  justifyContent: 'center',
                  paddingHorizontal: theme.space[3],
                  borderRadius: theme.radius.sm,
                  borderWidth: 1.5,
                  borderColor: theme.color.rule,
                }}
              >
                <Text style={[typeScale.body, { color: theme.color.ink }]}>
                  {`${triggerLabel(pending, place.label)}`}
                </Text>
              </Pressable>
            ))}
        </View>
      )}

      {setButNotWatching && (
        <Pressable
          onPress={() => consent.ask()}
          accessibilityRole="button"
          accessibilityLabel="Allow location all the time, so this reminder can fire"
          hitSlop={6}
        >
          <Text style={[typeScale.caption, { color: theme.color.danger }]}>
            {consent.grant === 'whenInUse'
              ? 'Not watching yet — Tok-Tok needs location all the time. Tap to allow.'
              : 'Not watching yet — Tok-Tok needs your location. Tap to allow.'}
          </Text>
        </Pressable>
      )}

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
