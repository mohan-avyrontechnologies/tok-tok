/**
 * Choosing what to share, and getting permission for it on the way.
 *
 * One component for both halves because they are one decision from the
 * person's side: they tapped "Location" and want to send one. Splitting the
 * consent into a screen they reach first would mean explaining a permission
 * before they have chosen what it is for, which is both worse to read and —
 * for the background half — the wrong order for Play, whose disclosure has to
 * name the feature.
 *
 * So the order here is: pick, then disclose, then prompt. A pin needs only
 * foreground and never shows the second disclosure; a live share needs
 * background and shows both. `reduceConsent` decides which, and this
 * component only renders what it is told to.
 *
 * ## The platform is never called from here directly
 *
 * Every prompt goes through `mayPrompt`, which returns non-null in exactly
 * two states, both reachable only through an accepted disclosure. That is
 * what keeps "never prompt before explaining" a property of the machine
 * rather than a rule this file has to remember.
 */
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Animated, { FadeIn, SlideInDown, SlideOutDown } from 'react-native-reanimated';

import { BackgroundDisclosure, ForegroundDisclosure } from '@/components/location/disclosures';
import { Button } from '@/components/ui';
import {
  currentGrant,
  requestBackground,
  requestForeground,
  servicesEnabled,
} from '@/lib/location/capture';
import {
  IDLE_CONSENT,
  can,
  mayPrompt,
  reduceConsent,
  type ConsentState,
  type LocationCapability,
} from '@/lib/location/permissions';
import { sharePin, startLive } from '@/lib/location/share-service';
import { LIVE_DURATIONS, durationLabel, type LiveDuration } from '@/lib/location/sharing';
import { useTheme, type as typeScale } from '@/lib/theme';

type Choice = { kind: 'pin' } | { kind: 'live'; duration: LiveDuration };

export function LocationShareSheet({
  conversationId,
  onClose,
  onShared,
}: {
  conversationId: string;
  onClose: () => void;
  /** Told when something was actually sent, so the thread can scroll to it. */
  onShared: () => void;
}) {
  const theme = useTheme();
  const insets = useSafeAreaInsets();

  const [consent, setConsent] = useState<ConsentState>(IDLE_CONSENT);
  const [choice, setChoice] = useState<Choice | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  /** Do the thing that was chosen, now that permission allows it. */
  const send = useCallback(
    async (what: Choice) => {
      setBusy(true);
      setProblem(null);
      try {
        // Asked again here rather than trusted from the consent flow: the
        // system toggle can go off between granting permission and sending,
        // and "location is switched off" is a different sentence from
        // "Tok-Tok cannot use your location".
        if (!(await servicesEnabled())) {
          setProblem('Location is switched off on this phone. Turn it on and try again.');
          return;
        }

        // Both branches show what actually went wrong.
        //
        // They used to show one invented sentence each — "Could not get a
        // location just now" and "Could not start sharing. Check that
        // location is allowed" — for any of three unrelated failures. Both
        // were wrong: the real answer was a 422 from the server, and the
        // advice to check permissions was advice to look in the one place
        // where nothing was wrong.
        if (what.kind === 'pin') {
          const { why } = await sharePin(conversationId);
          if (why !== null) {
            setProblem(why);
            return;
          }
        } else {
          const { state, why } = await startLive({
            conversationId,
            duration: what.duration,
            notification: {
              notificationTitle: 'Sharing your location',
              // Says how to stop it, because the notification cannot carry a
              // button to do it with — see the note in `capture.ts`.
              notificationBody: 'Tap to open Tok-Tok and stop sharing.',
            },
          });
          if (state.status !== 'sharing') {
            setProblem(why ?? 'Could not start sharing.');
            return;
          }
        }
        onShared();
        onClose();
      } finally {
        setBusy(false);
      }
    },
    [conversationId, onClose, onShared],
  );

  /** Begin the flow for a choice, from whatever is granted right now. */
  const begin = useCallback(
    async (what: Choice) => {
      setChoice(what);
      setProblem(null);

      const capability: LocationCapability = what.kind === 'pin' ? 'pin' : 'liveBackground';
      const grant = await currentGrant();
      const next = reduceConsent(IDLE_CONSENT, { type: 'begin', capability, grant });
      setConsent(next);

      // Already granted — nothing to explain and nothing to prompt.
      if (next.step === 'ready') await send(what);
    },
    [send],
  );

  // The only place the platform is asked for anything, and it runs only when
  // the machine says a prompt is lawful.
  useEffect(() => {
    const which = mayPrompt(consent);
    if (which === null) return;

    let cancelled = false;
    void (async () => {
      const grant = which === 'foreground' ? await requestForeground() : await requestBackground();
      if (cancelled) return;
      setConsent((current) => reduceConsent(current, { type: 'result', grant }));
    })();
    return () => {
      cancelled = true;
    };
  }, [consent]);

  // When the flow settles somewhere usable, do what was asked.
  useEffect(() => {
    if (choice === null) return;
    if (consent.step === 'ready') {
      void send(choice);
      return;
    }
    if (consent.step === 'backgroundRefused' && choice.kind === 'live') {
      // Foreground is still held, so a live share works — it will just stop
      // when the app is closed. Offered rather than refused, because that is
      // still most of what people use it for, and saying no here would be
      // the app declining to do something it can do.
      setProblem('Sharing will stop when you close Tok-Tok. You can still share now.');
    }
  }, [consent.step, choice, send, consent]);

  if (consent.step === 'discloseForeground') {
    return (
      <Overlay>
        <ForegroundDisclosure
          onAccept={() => setConsent((c) => reduceConsent(c, { type: 'accept' }))}
          onDecline={() => {
            setConsent((c) => reduceConsent(c, { type: 'decline' }));
            onClose();
          }}
        />
      </Overlay>
    );
  }

  if (consent.step === 'discloseBackground') {
    return (
      <Overlay>
        <BackgroundDisclosure
          onAccept={() => setConsent((c) => reduceConsent(c, { type: 'accept' }))}
          onDecline={() => setConsent((c) => reduceConsent(c, { type: 'decline' }))}
        />
      </Overlay>
    );
  }

  const refused = consent.step === 'foregroundRefused';

  return (
    <View style={{ position: 'absolute', inset: 0, justifyContent: 'flex-end' }}>
      <Animated.View entering={FadeIn.duration(180)} style={{ position: 'absolute', inset: 0 }}>
        <Pressable
          accessibilityLabel="Dismiss"
          onPress={onClose}
          style={{ flex: 1, backgroundColor: 'rgba(13,27,30,0.45)' }}
        />
      </Animated.View>

      <Animated.View
        entering={SlideInDown.springify().damping(34).stiffness(320)}
        exiting={SlideOutDown.duration(180)}
        style={[
          {
            backgroundColor: theme.color.surface,
            borderTopLeftRadius: theme.radius.xl,
            borderTopRightRadius: theme.radius.xl,
            padding: theme.space[6],
            paddingBottom: insets.bottom + theme.space[6],
            gap: theme.space[5],
          },
          theme.shadow.sheet,
        ]}
      >
        <View
          style={{
            alignSelf: 'center',
            width: 36,
            height: 4,
            borderRadius: 2,
            backgroundColor: theme.color.rule,
          }}
        />

        <Text style={[typeScale.heading, { color: theme.color.ink }]}>Share location</Text>

        {refused ? (
          <View style={{ gap: theme.space[3] }}>
            <Text style={[typeScale.body, { color: theme.color.ink }]}>
              Tok-Tok cannot use your location.
            </Text>
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              You can allow it in your phone’s settings, under Apps → Tok-Tok → Permissions.
            </Text>
            <Button label="Close" variant="ghost" onPress={onClose} />
          </View>
        ) : (
          <View style={{ gap: theme.space[2] }}>
            <Row
              label="Send my current location"
              detail="A single pin, as it is now"
              disabled={busy}
              onPress={() => void begin({ kind: 'pin' })}
            />

            <Text
              style={[
                typeScale.label,
                { color: theme.color.inkMid, marginTop: theme.space[3] },
              ]}
            >
              Share live for
            </Text>
            {LIVE_DURATIONS.map((duration) => (
              <Row
                key={duration}
                label={durationLabel(duration)}
                detail="Updates while you move. Stop any time."
                disabled={busy}
                onPress={() => void begin({ kind: 'live', duration })}
              />
            ))}
          </View>
        )}

        {busy && <ActivityIndicator size="small" color={theme.color.inkSoft} />}

        {problem && (
          <Text
            accessibilityRole="alert"
            style={[typeScale.caption, { color: theme.color.danger }]}
          >
            {problem}
          </Text>
        )}
      </Animated.View>
    </View>
  );
}

function Overlay({ children }: { children: React.ReactNode }) {
  const theme = useTheme();
  return (
    <View
      style={{
        position: 'absolute',
        inset: 0,
        backgroundColor: theme.color.ground,
      }}
    >
      {children}
    </View>
  );
}

function Row({
  label,
  detail,
  onPress,
  disabled,
}: {
  label: string;
  detail: string;
  onPress: () => void;
  disabled?: boolean;
}) {
  const theme = useTheme();
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      accessibilityLabel={label}
      style={{
        paddingVertical: theme.space[3],
        paddingHorizontal: theme.space[4],
        borderRadius: theme.radius.md,
        backgroundColor: theme.color.surfaceRaised,
        opacity: disabled ? 0.5 : 1,
        gap: 2,
      }}
    >
      <Text style={[typeScale.body, { color: theme.color.ink }]}>{label}</Text>
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{detail}</Text>
    </Pressable>
  );
}
