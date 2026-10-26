/**
 * "Is this the right Manikonda?"
 *
 * The one-time confirmation. A task that named a place nobody had saved could
 * not fire anywhere before this — the row offered only saved places, and
 * "meet Hari at Manikonda" has none.
 *
 * ## Why it asks at all
 *
 * "Only ask when the geocoder is ambiguous" sounds better and is worse: for
 * Indian locality names a free geocoder returns several plausible answers
 * almost every time, so that rule means asking nearly always with the asking
 * dressed up as an exception. One question, answered once, remembered for
 * ever.
 *
 * And it is answered *once*. The next task naming the same place gets the
 * answer already given, from the server, and this card never appears. Without
 * that, "ask once" would be "ask every time, politely".
 *
 * ## What it must not promise
 *
 * The wording comes from the server — "when you are near Manikonda" — because
 * it is an accuracy promise. Android's geofencing delivered the same crossing
 * twice 52 seconds apart on the test device, and a 500 m fence in traffic can
 * fire a minute late. "Near" survives that. "As you pass" does not, and is
 * not offered anywhere.
 */
import { useEffect, useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { searchBias } from '@/lib/location/bias';
import { useNamedPlace, type Candidate } from '@/lib/named-places';
import type { Place } from '@/lib/places';
import { useTheme, type as typeScale } from '@/lib/theme';

/**
 * The small print under a candidate: what it is, and how far.
 *
 * Rounded hard on purpose. "19 km" and "190 km" are the two answers anybody
 * needs from this, and a tenth of a kilometre on a locality centroid is a
 * precision the underlying point does not have.
 */
function describeCandidate(candidate: Candidate): string {
  const parts: string[] = [];
  if (candidate.kind && candidate.kind !== 'unknown') parts.push(candidate.kind);
  const km = candidate.distance_km;
  if (typeof km === 'number') {
    parts.push(km < 1 ? 'here' : km < 10 ? `${km.toFixed(1)} km away` : `${Math.round(km)} km away`);
  }
  return parts.join(' · ');
}

export function NameThePlace({
  said,
  onChosen,
  onGiveUp,
}: {
  /** The words the task named, which is what gets asked about. */
  said: string;
  /** The place, once this person has said which one. */
  onChosen: (place: Place) => void;
  /**
   * They do not want any of the answers. Offered because a geocoder can be
   * confidently wrong about a local name, and a card with no way out of it
   * would be a dead end on somebody's own task.
   */
  onGiveUp: () => void;
}) {
  const theme = useTheme();
  const naming = useNamedPlace();
  const [started, setStarted] = useState(false);

  useEffect(() => {
    if (started) return;
    setStarted(true);
    // The current position, as the *bias* for the search.
    //
    // This is the fix for the reported bug, and it was a missing argument.
    // Everything behind it was already built — the endpoint takes a
    // coordinate, the service passes it on, the geocoder turns it into a
    // viewbox that prefers nearby answers without excluding distant ones,
    // and the cache keys on it — and this one call site passed nothing. So
    // "Aminpur", said in Hyderabad, was looked up with nothing but a country
    // code, and Nominatim answered with whichever Aminpur its global ranking
    // liked best.
    //
    // It is context and never the answer. The name came from the sentence;
    // this only decides which place of that name was meant. `searchBias`
    // never prompts and never blocks for long — see its own note.
    void searchBias()
      .then((near) => naming.ask(said, near))
      .then((answer) => {
        // Already answered, so there is nothing to ask. The card reports the
        // place straight up to its parent and never renders a choice.
        if (answer?.place) onChosen(answer.place);
      });
  }, [naming, onChosen, said, started]);

  async function pick(candidate: Candidate) {
    const place = await naming.choose(said, candidate);
    if (place) onChosen(place);
  }

  if (naming.busy && !naming.asked) {
    return (
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>Looking up {said}…</Text>
    );
  }

  const asked = naming.asked;
  if (!asked) {
    return naming.error ? (
      <Text style={[typeScale.caption, { color: theme.color.danger }]}>{naming.error}</Text>
    ) : null;
  }

  if (asked.unavailable) {
    // Said rather than shown as "no such place". One is worth trying again
    // and the other is not, and a person deserves to know which.
    return (
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        {asked.unavailable}. Pick a saved place instead, or try again later.
      </Text>
    );
  }

  if (!asked.candidates.length) {
    return (
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        Nothing on the map matches “{said}”. Pick a saved place instead.
      </Text>
    );
  }

  return (
    <View style={{ gap: theme.space[2] }}>
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        {/* The question names the words that were said, because that is what
            the person will recognise — not the geocoder's label, which is
            what distinguishes the answers from each other. */}
        Which “{said}” did you mean? Tok-Tok will remind you {asked.wording} it.
      </Text>
      {asked.candidates.map((candidate) => (
        <Pressable
          key={`${candidate.latitude},${candidate.longitude}`}
          accessibilityRole="radio"
          accessibilityState={{ selected: false, disabled: naming.busy }}
          accessibilityLabel={candidate.label}
          onPress={() => void pick(candidate)}
          disabled={naming.busy}
          style={{
            minHeight: 48,
            justifyContent: 'center',
            paddingHorizontal: theme.space[4],
            paddingVertical: theme.space[2],
            borderRadius: theme.radius.lg,
            borderWidth: 1,
            borderColor: theme.color.rule,
            backgroundColor: theme.color.surface,
            opacity: naming.busy ? 0.6 : 1,
          }}
        >
          <Text style={[typeScale.body, { color: theme.color.ink }]}>{candidate.label}</Text>
          {/* What kind of thing it is — a suburb, a village — and how far
              away.
              
              The distance is the one that matters. A saved reminder pointed
              at "Aminpur, Utkoor mandal, Narayanpet": a real place with a
              real name, 137 km from the person who said it, and nothing on
              this card said so. A district name nobody outside it
              recognises is not enough to tell a right answer from a wrong
              one; "137 km away" is. */}
          {describeCandidate(candidate) ? (
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              {describeCandidate(candidate)}
            </Text>
          ) : null}
        </Pressable>
      ))}
      <Pressable onPress={onGiveUp} hitSlop={6} disabled={naming.busy}>
        <Text style={[typeScale.caption, { color: theme.color.accent }]}>
          None of these — pick a saved place
        </Text>
      </Pressable>
      {naming.error ? (
        <Text style={[typeScale.caption, { color: theme.color.danger }]}>{naming.error}</Text>
      ) : null}
    </View>
  );
}
