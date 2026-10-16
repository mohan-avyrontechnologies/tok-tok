/**
 * The places this phone has saved, and saving where it is now.
 *
 * Thin. The rules about a place are on the server — one home, one office, a
 * bounded radius, no moving — and the rules about what a place *does* are in
 * `task_triggers.py`, with the watching itself done by Android via
 * `place-fences.ts`. This holds the list and the three requests that change
 * it.
 *
 * ## Saving needs a fix, and a fix needs permission
 *
 * So this is the one part of the places feature that goes through the consent
 * machine. It asks for foreground location only — the same capability a
 * dropped pin needs — because saving a place is a thing somebody does while
 * looking at the screen. Background permission is for the sharing and the
 * geofences, and asking for it here would be asking for more than the action
 * in front of the person requires.
 */
import { useCallback, useEffect, useState } from 'react';

import { api } from './api';
import { currentFix, requestForeground, servicesEnabled, currentGrant } from './location/capture';

import type { components } from '@toktok/api-client';

export type Place = components['schemas']['PlaceOut'];
export type PlaceKind = 'home' | 'office' | 'custom';

/**
 * How big a saved place is, in metres.
 *
 * The same number as `DEFAULT_RADIUS_M` on the server, and inside the bounds
 * the `places` table enforces. A hundred and fifty metres is a
 * building and its car park: tight enough that "I am home" means it, wide
 * enough that a fix drifting across a courtyard does not leave and re-enter.
 *
 * Not adjustable from this screen yet. Somebody who needs a different radius
 * has a specific place in mind, which is a conversation to have once anybody
 * has had it.
 */
export const DEFAULT_RADIUS_M = 150;

export interface PlacesFlow {
  places: Place[];
  loading: boolean;
  /** Whatever went wrong last, in words worth showing. */
  error: string | null;
  /** True while a fix is being taken, which is the slow part. */
  saving: boolean;
  refresh: () => Promise<void>;
  /** Save where the phone is now. Returns whether it worked. */
  save: (kind: PlaceKind, label: string) => Promise<boolean>;
  forget: (place: Place) => Promise<void>;
}

export function usePlaces(): PlacesFlow {
  const [places, setPlaces] = useState<Place[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const { data, error: failed } = await api.GET('/v1/places', {});
      if (failed || !data) {
        setError('Could not load your places.');
      } else {
        setPlaces(data.places);
        setError(null);
      }
    } catch {
      setError('Could not reach Tok-Tok. Check your connection.');
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const save = useCallback(
    async (kind: PlaceKind, label: string) => {
      setSaving(true);
      setError(null);
      try {
        // Asked in this order on purpose: permission, then the system
        // switch, then the fix. Each answer is a different sentence, and
        // collapsing them produced the "Could not get location just now" that
        // was wrong about the cause every time.
        const grant = await currentGrant();
        if (grant === 'undetermined') {
          const asked = await requestForeground();
          if (asked === 'denied') {
            setError('Tok-Tok needs permission to use your location to save a place.');
            return false;
          }
        } else if (grant === 'denied') {
          setError(
            'Tok-Tok cannot use your location. Allow it in your phone’s settings, under Apps → Tok-Tok → Permissions.',
          );
          return false;
        }

        if (!(await servicesEnabled())) {
          setError('Location is switched off on this phone. Turn it on and try again.');
          return false;
        }

        const attempt = await currentFix();
        if (!attempt.ok) {
          // The platform's own reason, which `describeLocationError` has
          // already turned into a sentence with a fix in it.
          setError(attempt.why);
          return false;
        }

        const { error: failed } = await api.POST('/v1/places', {
          body: {
            label,
            kind,
            latitude: attempt.value.latitude,
            longitude: attempt.value.longitude,
            // Stated rather than left to the server's default. The generated
            // client requires it, and that is the better arrangement anyway:
            // the radius decides whether a fence fires, and a client that
            // does not say what it means cannot be read against the fence it
            // produced.
            radius_m: DEFAULT_RADIUS_M,
          },
        });
        if (failed) {
          setError('Could not save that place.');
          return false;
        }
      } catch {
        setError('Could not reach Tok-Tok. Check your connection.');
        return false;
      } finally {
        setSaving(false);
      }
      await refresh();
      return true;
    },
    [refresh],
  );

  const forget = useCallback(
    async (place: Place) => {
      setError(null);
      try {
        await api.DELETE('/v1/places/{place_id}', {
          params: { path: { place_id: place.id } },
        });
      } catch {
        setError('Could not reach Tok-Tok. Check your connection.');
        return;
      }
      await refresh();
    },
    [refresh],
  );

  return { places, loading, error, saving, refresh, save, forget };
}

/**
 * What to warn about before forgetting a place, or null when there is nothing
 * to warn about.
 *
 * Pure and exported so the sentence can be tested. The count comes from the
 * server because a client working it out would need every task — and the
 * warning matters: deleting a place does not delete the reminders waiting at
 * it, it takes away the door they were waiting at, and that is not obvious
 * from the word "delete".
 */
export function forgetWarning(place: Place): string | null {
  const count = place.task_count ?? 0;
  if (count === 0) return null;
  // Conjugated, not concatenated. "1 reminder fire here" is the sentence a
  // count-plus-fixed-verb produces, and it is the kind of wrong that makes
  // the rest of a warning look careless.
  return count === 1
    ? '1 reminder fires here. It will stay on your list and stop reminding you.'
    : `${count} reminders fire here. They will stay on your list and stop reminding you.`;
}

/** The three kinds, in the order they are offered. */
export const PLACE_KINDS: readonly { kind: PlaceKind; label: string }[] = [
  { kind: 'home', label: 'Home' },
  { kind: 'office', label: 'Office' },
  { kind: 'custom', label: 'Somewhere else' },
] as const;
