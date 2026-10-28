/**
 * The four views, on a phone.
 *
 * This replaces the *list* on the Notes screen and nothing else. The composer
 * above it — type or speak, confirm, save — is untouched and still writes
 * reminders, because Phase 2 is a read change: the obligation engine has been
 * recording state beside the old path for a while, and this is the first
 * screen that shows it.
 *
 * Rows come from two tables and the reader is not told which. An obligation
 * and a reminder you set yourself both answer "what have I agreed to", and
 * the server has already merged and sorted them.
 *
 * What differs by source is only what can be *done* to a row, which the row
 * works out from `source` rather than the caller having to.
 */
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, Text, View } from 'react-native';

import { RemindWhere } from '@/components/obligations/remind-where';
import { WhichOne } from '@/components/obligations/which-one';
import { usePlaces, type PlacesFlow } from '@/lib/places';
import {
  deadlineLabel,
  partyLabel,
  type ObligationAction,
  type ObligationDetail,
  type ObligationFlow,
  type ViewItem,
} from '@/lib/obligations';
import { VIEWS, type ViewKey } from '@/lib/obligation-views';
import {
  IMPORTANCES,
  IMPORTANCE_EFFECTS,
  IMPORTANCE_LABELS,
  importanceOf,
} from '@/lib/task-importance';
import { cameFrom, waitingOn } from '@/lib/task-provenance';
import { useTheme, type as typeScale } from '@/lib/theme';

export function ObligationList({ flow }: { flow: ObligationFlow }) {
  const theme = useTheme();
  const [view, setView] = useState<ViewKey>('today');
  // Once for the whole list. Every row can offer a place reminder, and
  // reading this per row meant one `GET /v1/places` per task on screen.
  const places = usePlaces();

  const current = VIEWS.find((option) => option.key === view) ?? VIEWS[0];
  const items = flow.views[view] ?? [];

  return (
    <>
      {/* Four fit across a phone without scrolling, which is most of the
          point of there being four rather than seven. */}
      <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
        {VIEWS.map((option) => {
          const selected = option.key === view;
          const count = (flow.views[option.key] ?? []).length;
          return (
            <Pressable
              key={option.key}
              onPress={() => setView(option.key)}
              accessibilityRole="button"
              accessibilityState={{ selected }}
              style={{
                flex: 1,
                flexDirection: 'row',
                alignItems: 'center',
                justifyContent: 'center',
                gap: theme.space[1],
                minHeight: 44,
                borderWidth: 1,
                borderColor: selected ? theme.color.accent : theme.color.rule,
                backgroundColor: selected ? theme.color.accentWash : 'transparent',
                borderRadius: 999,
                paddingHorizontal: theme.space[2],
              }}
            >
              <Text
                style={[
                  typeScale.label,
                  { color: selected ? theme.color.accent : theme.color.inkSoft },
                ]}
              >
                {option.label}
              </Text>
              {/* Only when there is something to count. A row of zeroes is
                  noise, and the number that matters is lost in it. */}
              {count > 0 && (
                <Text
                  style={[
                    typeScale.caption,
                    {
                      color: selected ? theme.color.accent : theme.color.inkSoft,
                      fontWeight: '600',
                    },
                  ]}
                >
                  {count}
                </Text>
              )}
            </Pressable>
          );
        })}
      </View>

      <View style={{ gap: theme.space[3] }}>
        <Text
          style={[
            typeScale.caption,
            { color: theme.color.inkSoft, letterSpacing: 1.2, textTransform: 'uppercase' },
          ]}
        >
          {current.label}
        </Text>
        {flow.loading ? (
          <ActivityIndicator color={theme.color.accent} />
        ) : items.length === 0 ? (
          <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>{current.empty}</Text>
        ) : (
          items.map((item) => (
            <ObligationRow
              key={`${item.source}:${item.id}`}
              item={item}
              flow={flow}
              places={places}
              onAct={(action) => flow.act(item, action)}
              loadDetail={flow.detail}
            />
          ))
        )}

        {/* Only under Done, and only when there is something to clear. The
            one place in this feature that asks before acting: a per-row
            delete is one row and visibly reversible by re-recording or
            re-asking, while this is everything on screen at once. */}
        {view === 'done' && items.length > 0 && <ClearAllDone flow={flow} count={items.length} />}
      </View>
    </>
  );
}

/**
 * What this task is tied to, in words a person recognises.
 *
 * The saved place's label when there is one, and the words the task named
 * when the product has not matched them to anywhere — which is what the
 * "Added:" line needs: naming the guess is what makes it checkable.
 */
function placeOf(item: ViewItem, places: PlacesFlow): string | null {
  if (item.place_label) return item.place_label;
  const saved = places.places.find((place) => place.id === item.place_id);
  if (saved) return saved.label;
  return item.place_text?.trim() || null;
}

function ObligationRow({
  item,
  flow,
  places,
  onAct,
  loadDetail,
}: {
  item: ViewItem;
  flow: ObligationFlow;
  places: PlacesFlow;
  onAct: (action: ObligationAction) => Promise<void>;
  loadDetail: (id: string) => Promise<ObligationDetail | null>;
}) {
  const theme = useTheme();
  const [open, setOpen] = useState(false);
  // Opened by the row's "Change place" action as well as from inside the
  // picker, so both reach the same panel.
  const [placeOpen, setPlaceOpen] = useState(false);
  // What the "Added:" line names: the place when the product picked one, and
  // the words the task said when it has not.
  const named = placeOf(item, places);
  const [importanceOpen, setImportanceOpen] = useState(false);

  // A task heard about somebody in a recording or a message they did not
  // make. Born waiting, chasing nobody, until the person it is about answers
  // — see `core/autonomy.py` on the server for why this one case asks.
  //
  // The same row is two different things depending on who is reading it, and
  // conflating them is how the undo ended up on the wrong person: the one it
  // landed on has an answer to give, and the one whose words caused it has
  // something to take back.
  const unanswered = item.state === 'suggested';
  // A third thing a `suggested` row can be: not "whose is this, do you
  // accept" but "which of the two people with that name did you mean".
  //
  // Told apart by `for_text`, and it has to come first everywhere below —
  // a row that does not know *whose* it is cannot sensibly ask that person
  // to accept it, and the two questions would otherwise both render.
  const [whoOpen, setWhoOpen] = useState(false);
  const unsettled = unanswered && item.for_text != null;
  const mineToAnswer = unanswered && !unsettled && item.role === 'mine';
  const waitingOnThem = unanswered && !unsettled && item.role !== 'mine';

  // Terminal rows are history. Offering "Done" on something already done is
  // a button that cannot do anything, and Done is the view most of these
  // live in.
  const finished = item.state === 'completed' || item.state === 'cancelled';
  // A question this person asked and is still waiting on an answer to.
  //
  // They are the only one who can call it off, which is why this is keyed on
  // the role rather than on the state alone: the same row read by the person
  // being chased must not offer them a way to switch off their own chasing.
  const chasingThem = item.state === 'waiting_for_response' && item.role === 'theirs';
  const detail = [
    item.state_label,
    deadlineLabel(item.deadline_at),
    partyLabel(item),
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <View
      style={{
        gap: theme.space[3],
        backgroundColor: theme.color.surface,
        borderWidth: 1,
        borderColor: theme.color.rule,
        borderRadius: theme.radius.lg,
        padding: theme.space[4],
      }}
    >
      {/* Above the task, because it is what the task has to be read in the
          light of. "Send the deck" on its own reads as something you agreed
          to; "From Sharath's recording / Send the deck" reads as a question,
          which is what it is. */}
      {mineToAnswer && (
        <Text style={[typeScale.label, { color: theme.color.accent }]}>{cameFrom(item)}</Text>
      )}
      {/* Above the task, like the provenance line and for the same reason:
          "Send the deck" reads as something you agreed to until the line
          above it says it is a question. */}
      {unsettled && item.source === 'obligation' && (
        <WhichOne item={item} flow={flow} opened={whoOpen} onOpenedChange={setWhoOpen} />
      )}
      {/* The same row from the other side. Sharath needs to know it has not
          been answered, because he is the only one who can take it back and
          because "I told Rahul" and "Rahul agreed" are different facts. */}
      {waitingOnThem && (
        <Text style={[typeScale.label, { color: theme.color.inkSoft }]}>{waitingOn(item)}</Text>
      )}

      {item.source === 'obligation' ? (
        // Only an obligation has anything to open: a reminder has no
        // assigner, no evidence and no event log, so making one tappable
        // would promise something that is not there.
        <Pressable
          onPress={() => setOpen((shown) => !shown)}
          accessibilityRole="button"
          accessibilityState={{ expanded: open }}
          style={{ gap: 2 }}
        >
          <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>{item.title}</Text>
          <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{detail}</Text>
        </Pressable>
      ) : (
        <View style={{ gap: 2 }}>
          <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>{item.title}</Text>
          <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{detail}</Text>
        </View>
      )}

      {/* What the product did, and the way out of it.
       *
       * Nothing is confirmed any more — every commitment heard becomes a task
       * the moment it is heard — so this line is what the confirmation card
       * used to be. A task somebody does not remember creating is the thing
       * that makes an assistant feel out of control, and the answer is not a
       * better model: it is the row saying so, and saying what to tap.
       *
       * It names the place, because that is the part the product guessed at.
       * "Added: near Hitec City" is checkable at a glance in a way "Added
       * automatically" is not. */}
      {item.auto && !finished && !unanswered && (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          {named ? `Added: ${named}` : 'Added'}
          {item.undoable ? ' · tap to change / undo' : ' · tap to change'}
        </Text>
      )}

      {open && <History id={item.id} load={loadDetail} />}

      {/* Above the actions, and only for a live obligation. A reminder
          somebody set themselves already has its own time, and a finished
          task has nowhere left to be reminded about. */}
      {/* On every live task, and that is the fix: this line was the only way
          to set or correct a place reminder, and it was hidden whenever no
          place had been saved yet — so the feature was invisible to exactly
          the people who had not used it. */}
      {/* Not while it is unanswered. A place reminder on a task nobody has
          accepted could not fire — `suggested` is outside the live states a
          fence is allowed to trigger — so offering to set one would be
          offering a reminder that never arrives. */}
      {!finished && !unanswered && item.source === 'obligation' && (
        <RemindWhere
          item={item}
          flow={flow}
          places={places}
          opened={placeOpen}
          onOpenedChange={setPlaceOpen}
        />
      )}

      {importanceOpen && !finished && item.source === 'obligation' && (
        <HowInsistent item={item} flow={flow} />
      )}

      {/* Delete is on every row, finished or not, and is the only action a
          finished one gets. Done/Snooze/Cancel on something already over are
          three buttons that cannot do anything.

          No swipe. A swipe is the right gesture for a reversible action and
          this one is not: the row vanishes from every view and never reminds
          anybody again. A target you have to aim at is the point.

          Last in the row, and styled like the others rather than in red.
          Deleting a finished task is tidying, not destruction — most of what
          this button is for is a Done list nobody wants to read any more. */}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: theme.space[2] }}>
        {/* First, and only while the server says it still means something.
            A task that appeared on its own is the one a person is most
            likely to be reaching for, and "Undo" has to be the easiest
            thing on the row rather than something found among four verbs.

            It disappears once the task has reminded anybody — by then they
            have seen it, and Cancel is the honest word. The server decides
            that, and it refuses the call too, so a client one version behind
            cannot undo something from last week. */}
        {/* Two answers and nothing else, while it is waiting on this person.

            Everything further down assumes a task somebody is on the hook
            for: Done, Snooze and "Not a task" are all answers to a different
            question, and the server refuses most of them in this state
            anyway. Offering nine buttons where the honest number is two is
            how a question stops looking like a question. */}
        {unsettled ? (
          /* Pick, or throw it away. Nothing else applies to a row that does
             not know whose task it is: Done and Snooze are answers about
             work somebody owes, and nobody owes this yet. "Not a task" is
             kept, because "the agent misheard" is a perfectly good answer to
             a question about a name it misheard. */
          <>
            <RowAction label="Pick who" onPress={() => setWhoOpen((shown) => !shown)} />
            {item.undoable && <RowAction label="Undo" onPress={() => void onAct('undo')} />}
            <RowAction label="Not a task" onPress={() => void onAct('dismiss')} />
            <RowAction label="Delete" onPress={() => void onAct('delete')} />
          </>
        ) : mineToAnswer ? (
          <>
            <RowAction label="Accept" onPress={() => void onAct('accept')} />
            {/* "Not mine" and not "Not a task": this one says a person read
                it and is not doing it, which is the fact Sharath needs.
                Dismissed would tell him the agent misheard. */}
            <RowAction label="Not mine" onPress={() => void onAct('decline')} />
            <RowAction label="Delete" onPress={() => void onAct('delete')} />
          </>
        ) : (
          <>
            {item.undoable && <RowAction label="Undo" onPress={() => void onAct('undo')} />}
            {/* Beside Undo, because they are the two answers to one event.
                Undo says "that was not a task"; this says "it is a task, you
                put it in the wrong place" — the more common correction once
                the product places tasks by itself. */}
            {!finished && !unanswered && item.source === 'obligation' && (
              <RowAction label="Change place" onPress={() => setPlaceOpen((shown) => !shown)} />
            )}
            {/* The picker that used to live on the confirmation card and
                nowhere else. Deleting the card left the model's reading of
                "medical" final, which is the one reading somebody most needs
                to be able to correct. */}
            {!finished && !unanswered && item.source === 'obligation' && (
              <RowAction
                label={`Importance: ${IMPORTANCE_LABELS[importanceOf(item.importance)]}`}
                onPress={() => setImportanceOpen((shown) => !shown)}
              />
            )}
            {/* The old card's Dismiss, moved onto the row.

                It had to move: the card appeared once and was gone, and
                telling the product it was wrong is a thing somebody realises
                later. Distinct from Cancel, which is work called off — this
                one says it was never work, and keeps "what did the assistant
                get wrong" countable. */}
            {!finished && !unanswered && item.source === 'obligation' && (
              <RowAction label="Not a task" onPress={() => void onAct('dismiss')} />
            )}
            {!finished && !unanswered && (
              <RowAction label="Done" onPress={() => void onAct('complete')} />
            )}
            {/* Snoozing quiets something that is chasing you, and an
                unanswered task chases nobody. The server refuses it too. */}
            {!finished && !unanswered && item.source === 'obligation' && (
              <RowAction label="Snooze" onPress={() => void onAct('snooze')} />
            )}
            {/* The asker's exit, beside Cancel and not the same thing.
                Cancel says the work is not happening; this says they no
                longer need an answer — and until it existed the only way
                out of a chase was the person ignoring it deciding to stop,
                which is not an exit. */}
            {chasingThem && (
              <RowAction label="Stop asking" onPress={() => void onAct('stopAsking')} />
            )}
            {!finished && <RowAction label="Cancel" onPress={() => void onAct('cancel')} />}
            <RowAction label="Delete" onPress={() => void onAct('delete')} />
          </>
        )}
      </View>
    </View>
  );
}

/**
 * Why this row exists, and everything that has happened to it.
 *
 * "Why am I being reminded about this" has to be answerable, and the answer
 * is the sentence the model quoted plus every move since.
 */
function History({
  id,
  load,
}: {
  id: string;
  load: (id: string) => Promise<ObligationDetail | null>;
}) {
  const theme = useTheme();
  const [detail, setDetail] = useState<ObligationDetail | null>(null);
  const [failed, setFailed] = useState(false);

  const fetchIt = useCallback(async () => {
    const found = await load(id);
    if (found) setDetail(found);
    else setFailed(true);
  }, [id, load]);

  useEffect(() => {
    void fetchIt();
  }, [fetchIt]);

  if (failed) {
    return (
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        Could not load the history.
      </Text>
    );
  }
  if (!detail) return <ActivityIndicator color={theme.color.accent} />;

  return (
    <View
      style={{
        gap: theme.space[2],
        borderTopWidth: 1,
        borderTopColor: theme.color.ruleSoft,
        paddingTop: theme.space[3],
      }}
    >
      {detail.evidence && (
        <View style={{ gap: 2 }}>
          <Text
            style={[
              typeScale.caption,
              { color: theme.color.inkSoft, letterSpacing: 1.2, textTransform: 'uppercase' },
            ]}
          >
            What was said
          </Text>
          {/* The quote, verbatim. A model that cannot point at the sentence
              did not find one, which is why the extraction schema requires
              this and why it is the first thing shown. */}
          <Text
            style={[
              typeScale.body,
              {
                color: theme.color.inkMid,
                fontStyle: 'italic',
                borderLeftWidth: 2,
                borderLeftColor: theme.color.rule,
                paddingLeft: theme.space[2],
              },
            ]}
          >
            {detail.evidence}
          </Text>
        </View>
      )}
      {detail.assigner_name && (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          {detail.assigner_name} asked {detail.owner_name ?? 'them'}
          {detail.deadline_text ? ` · ${detail.deadline_text}` : ''}
        </Text>
      )}
      <View style={{ gap: 1 }}>
        {detail.events.map((event, index) => (
          <Text
            key={`${event.event}:${event.created_at}:${index}`}
            style={[typeScale.caption, { color: theme.color.inkSoft }]}
          >
            {event.event} ·{' '}
            {new Date(event.created_at).toLocaleString(undefined, {
              month: 'short',
              day: 'numeric',
              hour: 'numeric',
              minute: '2-digit',
            })}
            {/* Who moved it. A state the model changed and a state a person
                changed are different kinds of fact. */}
            {` · ${event.actor}`}
          </Text>
        ))}
      </View>
    </View>
  );
}

function ClearAllDone({ flow, count }: { flow: ObligationFlow; count: number }) {
  const theme = useTheme();
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);

  if (said) {
    return <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{said}</Text>;
  }

  if (!asking) {
    return (
      <Pressable
        onPress={() => setAsking(true)}
        accessibilityRole="button"
        accessibilityLabel="Clear all done"
        hitSlop={6}
        style={{ paddingVertical: theme.space[2] }}
      >
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>Clear all done</Text>
      </Pressable>
    );
  }

  return (
    <View style={{ gap: theme.space[2], paddingVertical: theme.space[2] }}>
      {/* Says the number, because "clear all" is only frightening when you
          cannot see how much "all" is. Scoped to the thirty days this view
          shows, which the sentence says so that nobody wonders whether it
          reached further back than the list does. */}
      <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>
        {count === 1
          ? 'Remove 1 finished item from this list? It cannot be undone.'
          : `Remove all ${count} finished items from this list? It cannot be undone.`}
      </Text>
      <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
        <RowAction
          label={busy ? 'Clearing…' : 'Clear them'}
          onPress={() => {
            if (busy) return;
            setBusy(true);
            void flow.clearDone().then((cleared) => {
              setBusy(false);
              setAsking(false);
              if (cleared !== null) {
                setSaid(cleared === 1 ? '1 cleared.' : `${cleared} cleared.`);
              }
            });
          }}
        />
        <RowAction label="Keep them" onPress={() => setAsking(false)} />
      </View>
    </View>
  );
}

/**
 * How insistent a task is, as three options with their consequences on them.
 *
 * The effects are the point, not the labels. "Important" tells somebody
 * nothing about what their phone will do; "every 5 minutes until you mark it
 * done" tells them whether they want it. The words come from
 * `lib/task-importance` so this screen and the server's behaviour cannot
 * drift apart silently — they already did once, over quiet hours.
 */
function HowInsistent({ item, flow }: { item: ViewItem; flow: ObligationFlow }) {
  const theme = useTheme();
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const current = importanceOf(item.importance);

  return (
    <View style={{ gap: theme.space[2] }}>
      {IMPORTANCES.map((option) => {
        const selected = option === current;
        return (
          <Pressable
            key={option}
            disabled={busy}
            onPress={() => {
              if (selected) return;
              setBusy(true);
              setRefused(null);
              void flow.setImportance(item, option).then((why) => {
                setRefused(why);
                setBusy(false);
              });
            }}
            accessibilityRole="button"
            accessibilityState={{ selected, disabled: busy }}
            style={{
              minHeight: 44,
              justifyContent: 'center',
              gap: 2,
              paddingHorizontal: theme.space[3],
              paddingVertical: theme.space[2],
              borderRadius: theme.radius.md,
              borderWidth: 1,
              borderColor: selected ? theme.color.accent : theme.color.rule,
            }}
          >
            <Text
              style={[
                typeScale.label,
                { color: selected ? theme.color.accent : theme.color.ink },
              ]}
            >
              {IMPORTANCE_LABELS[option]}
            </Text>
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              {IMPORTANCE_EFFECTS[option]}
            </Text>
          </Pressable>
        );
      })}
      {refused && (
        <Text style={[typeScale.caption, { color: theme.color.danger }]}>{refused}</Text>
      )}
    </View>
  );
}

function RowAction({ label, onPress }: { label: string; onPress: () => void }) {
  const theme = useTheme();
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={label}
      style={{
        minHeight: 44,
        justifyContent: 'center',
        paddingHorizontal: theme.space[3],
        borderRadius: 999,
        borderWidth: 1,
        borderColor: theme.color.rule,
      }}
    >
      <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>{label}</Text>
    </Pressable>
  );
}

/**
 * Who a meeting committed to what, on the recording detail.
 *
 * Deliberately not the recording's `action_items`, which are the words of
 * the summary. These are the tracked obligations the same meeting produced:
 * each has an owner, a state and a deadline, and each moves independently —
 * one meeting naming three people for three things is three separate things
 * to chase, which a list of strings cannot be.
 */
export function Roster({ items }: { items: ObligationDetail[] }) {
  const theme = useTheme();
  if (items.length === 0) return null;

  return (
    <View style={{ gap: theme.space[3] }}>
      <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>Being tracked</Text>
      {items.map((item) => (
        <View
          key={item.id}
          style={{
            backgroundColor: theme.color.surface,
            borderWidth: 1,
            borderColor: theme.color.rule,
            borderRadius: theme.radius.lg,
            padding: theme.space[4],
            gap: 2,
          }}
        >
          <Text style={[typeScale.body, { color: theme.color.ink }]}>{item.task}</Text>
          <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
            {[
              item.owner_name ?? 'Nobody named',
              item.state_label,
              item.deadline_text ?? 'No deadline said',
            ].join(' · ')}
          </Text>
        </View>
      ))}
    </View>
  );
}
