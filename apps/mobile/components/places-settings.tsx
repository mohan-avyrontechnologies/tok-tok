/**
 * Saved places, on the profile screen.
 *
 * A panel beside the announcement and app-lock panels rather than a screen of
 * its own, which is the pattern the profile screen already uses and is right
 * for something most people will touch twice: once to save Home, once to save
 * the office.
 *
 * ## Save where you are, not where you point
 *
 * There is no map picker. Saving the phone's current position is the action
 * that matches the moment — somebody standing in their kitchen tapping "Home"
 * — and a map picker is a different, larger feature for a case that has not
 * come up: saving a place you are not at.
 *
 * It costs one real thing, and the copy says so: you have to be *there*. A
 * picker would let somebody save their office from the sofa and then wonder
 * why nothing fires.
 *
 * ## Deleting asks twice, and says what it costs
 *
 * Forgetting a place does not delete the reminders waiting at it — it takes
 * away the door they were waiting at. "Delete" does not imply that, so the
 * second tap spells it out with the count on it. Two taps rather than a
 * system dialog because the warning is specific to the row and a dialog
 * would have to repeat its name back.
 */
import { useState } from 'react';
import { ActivityIndicator, Pressable, Text, TextInput, View } from 'react-native';

import { usePlaceConsent } from '@/components/location/place-consent';
import { Button } from '@/components/ui';
import { forgetWarning, PLACE_KINDS, usePlaces, type Place, type PlaceKind } from '@/lib/places';
import { useTheme, type as typeScale } from '@/lib/theme';

export function PlacesSettings() {
  const theme = useTheme();
  const flow = usePlaces();
  const consent = usePlaceConsent();
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState('');

  async function saveAs(kind: PlaceKind, label: string) {
    const ok = await flow.save(kind, label);
    if (ok) {
      setNaming(false);
      setName('');
    }
  }

  return (
    <View style={{ gap: theme.space[3] }}>
      <Text style={[typeScale.title, { color: theme.color.ink }]}>Saved places</Text>
      <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>
        Tie a task to a place and Tok-Tok reminds you when you get there or leave. Save a place
        while you are standing in it — it records where this phone is right now.
      </Text>

      {consent.element}

      {/* The missing sentence.

          This screen said "Home · Within 150 m · 1 waiting here" while the
          phone was watching nothing at all, because background location had
          never been granted and nothing in this half of the app had ever
          asked for it. Every word was true and the thing a reader took from
          them was false. A place that cannot be watched has to say so where
          the place is, which is here. */}
      {!consent.watching && flow.places.length > 0 && (
        <Pressable
          onPress={() => consent.ask()}
          accessibilityRole="button"
          accessibilityLabel="Allow location all the time, so place reminders can fire"
          style={{
            gap: theme.space[1],
            padding: theme.space[3],
            borderRadius: theme.radius.sm,
            backgroundColor: theme.color.accentWash,
          }}
        >
          <Text style={[typeScale.body, { color: theme.color.ink }]}>
            Place reminders are not running
          </Text>
          <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>
            {consent.grant === 'whenInUse'
              ? 'Tok-Tok can only watch a place if location is allowed all the time. Tap to allow it.'
              : 'Tok-Tok needs your location to watch a place. Tap to allow it.'}
          </Text>
        </Pressable>
      )}

      {flow.loading ? (
        <ActivityIndicator size="small" color={theme.color.inkSoft} />
      ) : (
        flow.places.map((place) => <PlaceRow key={place.id} place={place} flow={flow} />)
      )}

      {!flow.loading && flow.places.length === 0 && (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          No places yet.
        </Text>
      )}

      {/* The three kinds, as the actions they are. Not a dropdown: there are
          three of them and two are one tap. */}
      {naming ? (
        <View style={{ gap: theme.space[2] }}>
          <TextInput
            value={name}
            onChangeText={setName}
            placeholder="What is this place called?"
            placeholderTextColor={theme.color.inkSoft}
            autoFocus
            maxLength={64}
            style={[
              typeScale.body,
              {
                color: theme.color.ink,
                borderWidth: 1,
                borderColor: theme.color.rule,
                borderRadius: theme.radius.sm,
                paddingHorizontal: theme.space[3],
                paddingVertical: theme.space[3],
                backgroundColor: theme.color.surface,
              },
            ]}
          />
          <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
            <View style={{ flex: 1 }}>
              <Button
                label="Save here"
                onPress={() => void saveAs('custom', name.trim())}
                loading={flow.saving}
                disabled={name.trim().length === 0}
              />
            </View>
            <View style={{ flex: 1 }}>
              <Button
                label="Cancel"
                variant="ghost"
                onPress={() => {
                  setNaming(false);
                  setName('');
                }}
              />
            </View>
          </View>
        </View>
      ) : (
        <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
          {PLACE_KINDS.map((option) => (
            <Pressable
              key={option.kind}
              disabled={flow.saving}
              onPress={() => {
                if (option.kind === 'custom') setNaming(true);
                else void saveAs(option.kind, option.label);
              }}
              accessibilityRole="button"
              accessibilityLabel={`Save this place as ${option.label}`}
              style={{
                flex: 1,
                minHeight: 44,
                alignItems: 'center',
                justifyContent: 'center',
                borderRadius: theme.radius.sm,
                borderWidth: 1.5,
                borderColor: theme.color.rule,
                opacity: flow.saving ? 0.5 : 1,
                paddingHorizontal: theme.space[2],
              }}
            >
              <Text
                numberOfLines={1}
                style={[typeScale.caption, { color: theme.color.ink }]}
              >
                {option.label}
              </Text>
            </Pressable>
          ))}
        </View>
      )}

      {flow.saving && (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          Finding where you are…
        </Text>
      )}

      {flow.error && (
        <Text
          accessibilityRole="alert"
          style={[typeScale.caption, { color: theme.color.danger }]}
        >
          {flow.error}
        </Text>
      )}
    </View>
  );
}

function PlaceRow({ place, flow }: { place: Place; flow: ReturnType<typeof usePlaces> }) {
  const theme = useTheme();
  const [confirming, setConfirming] = useState(false);
  const warning = forgetWarning(place);

  return (
    <View
      style={{
        backgroundColor: theme.color.surfaceRaised,
        borderRadius: theme.radius.sm,
        padding: theme.space[3],
        gap: theme.space[2],
      }}
    >
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}>
        <View style={{ flex: 1 }}>
          <Text style={[typeScale.body, { color: theme.color.ink }]}>{place.label}</Text>
          <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
            {`Within ${place.radius_m} m`}
            {place.task_count ? ` · ${place.task_count} waiting here` : ''}
          </Text>
        </View>
        <Pressable
          onPress={() => {
            if (confirming) void flow.forget(place);
            else setConfirming(true);
          }}
          hitSlop={8}
          accessibilityRole="button"
          accessibilityLabel={
            confirming ? `Confirm forgetting ${place.label}` : `Forget ${place.label}`
          }
        >
          <Text
            style={[
              typeScale.caption,
              { color: confirming ? theme.color.danger : theme.color.inkSoft },
            ]}
          >
            {confirming ? 'Tap to confirm' : 'Forget'}
          </Text>
        </Pressable>
      </View>

      {/* Only on the second tap, and only when there is something to lose.
          A warning shown before anybody has asked to delete is noise. */}
      {confirming && warning && (
        <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>{warning}</Text>
      )}
    </View>
  );
}
