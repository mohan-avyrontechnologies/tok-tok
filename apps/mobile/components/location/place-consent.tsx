/**
 * Asking for the permission a place reminder cannot work without.
 *
 * ## Why this had to exist
 *
 * A place reminder needs background location — "Allow all the time" — and
 * **nothing in the place-reminder path had ever asked for it.** Saving a
 * place asks for foreground location, because taking a fix while somebody
 * watches the screen is all that needs; choosing "when I leave Home" asked
 * for nothing at all. The only background ask in the app was in the live
 * share sheet, reached from a chat.
 *
 * So the feature was unreachable by construction. `syncFences` checks the
 * grant, finds `whenInUse`, correctly refuses to register anything, and
 * stops. The task sits in Mine saying "Reminds you · When I leave Home", the
 * Places screen says "1 waiting here", and the phone is watching nothing.
 * Both statements were true and the conclusion a reader drew from them was
 * false.
 *
 * Confirmed on the device: `ACCESS_BACKGROUND_LOCATION: granted=false`, with
 * no `USER_SET` flag — never granted, never asked.
 *
 * ## It runs the machine rather than calling the platform
 *
 * `reduceConsent` is the only thing allowed to decide that a system prompt
 * may be shown, so that "never prompt before disclosing" is a property of
 * one tested function instead of a rule every call site has to remember.
 * This is the second caller; the share sheet is the first, and the two now
 * share the disclosures, the refusal notice and the ordering.
 *
 * ## Android 11 and later
 *
 * The background prompt is not a dialog there. `requestBackgroundPermissions`
 * takes the person to a settings page, the app is backgrounded while they
 * decide, and a refusal is often returned without anything being shown at
 * all. Hence the settings link in the refusal: it is the only route left,
 * and it names the option to pick, because "Allow all the time" is one of
 * four radio buttons and the other three all look reasonable.
 */
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Linking, View } from 'react-native';

import {
  BackgroundDisclosure,
  ForegroundDisclosure,
  RefusedNotice,
} from '@/components/location/disclosures';
import { currentGrant, requestBackground, requestForeground } from '@/lib/location/capture';
import {
  IDLE_CONSENT,
  mayPrompt,
  reduceConsent,
  type ConsentState,
  type LocationGrant,
} from '@/lib/location/permissions';
import { syncFences } from '@/lib/location/place-fences';
import { useTheme } from '@/lib/theme';

export interface PlaceConsent {
  /** What is granted right now. `always` is the only one that watches. */
  grant: LocationGrant;
  /** Whether a fence can actually be registered. */
  watching: boolean;
  /** Begin the flow: disclosure, then the platform, then settings if refused. */
  ask: () => void;
  /** The overlay to render, or null when nothing is being asked. */
  element: ReactNode;
}

export function usePlaceConsent(): PlaceConsent {
  const [grant, setGrant] = useState<LocationGrant>('undetermined');
  const [consent, setConsent] = useState<ConsentState>(IDLE_CONSENT);
  const [refused, setRefused] = useState(false);

  useEffect(() => {
    void currentGrant().then(setGrant);
  }, []);

  const ask = useCallback(() => {
    void (async () => {
      const held = await currentGrant();
      setGrant(held);
      setConsent(reduceConsent(IDLE_CONSENT, { type: 'begin', capability: 'geofence', grant: held }));
    })();
  }, []);

  // The only place the platform is asked for anything, and only when the
  // machine says a prompt is lawful.
  useEffect(() => {
    const which = mayPrompt(consent);
    if (which === null) return;

    let cancelled = false;
    void (async () => {
      const answer = which === 'foreground' ? await requestForeground() : await requestBackground();
      if (cancelled) return;
      setGrant(answer);
      setConsent((current) => reduceConsent(current, { type: 'result', grant: answer }));
    })();
    return () => {
      cancelled = true;
    };
  }, [consent]);

  // Where it settled.
  useEffect(() => {
    if (consent.step === 'ready') {
      setConsent(IDLE_CONSENT);
      setRefused(false);
      // Register the fences straight away rather than waiting for the next
      // foreground: the person has just granted this *in order* to make a
      // reminder work, and the reminder is for a place they may be standing
      // in right now.
      void syncFences();
      return;
    }
    if (consent.step === 'foregroundRefused' || consent.step === 'backgroundRefused') {
      setConsent(IDLE_CONSENT);
      setRefused(true);
    }
  }, [consent.step]);

  let element: ReactNode = null;
  if (consent.step === 'discloseForeground') {
    element = (
      <Cover>
        <ForegroundDisclosure
          onAccept={() => setConsent((c) => reduceConsent(c, { type: 'accept' }))}
          onDecline={() => {
            setConsent((c) => reduceConsent(c, { type: 'decline' }));
          }}
        />
      </Cover>
    );
  } else if (consent.step === 'discloseBackground') {
    element = (
      <Cover>
        <BackgroundDisclosure
          onAccept={() => setConsent((c) => reduceConsent(c, { type: 'accept' }))}
          onDecline={() => setConsent((c) => reduceConsent(c, { type: 'decline' }))}
        />
      </Cover>
    );
  } else if (refused) {
    element = (
      <Cover>
        <RefusedNotice
          background={grant === 'whenInUse'}
          onOpenSettings={() => {
            setRefused(false);
            void Linking.openSettings();
          }}
          onDismiss={() => setRefused(false)}
        />
      </Cover>
    );
  }

  return { grant, watching: grant === 'always', ask, element };
}

function Cover({ children }: { children: ReactNode }) {
  const theme = useTheme();
  return (
    <View style={{ position: 'absolute', inset: 0, backgroundColor: theme.color.ground }}>
      {children}
    </View>
  );
}
