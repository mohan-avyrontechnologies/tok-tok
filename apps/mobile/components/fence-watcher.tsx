/**
 * Keeps Android's list of watched places up to date. Renders nothing.
 *
 * ## Why this is not in the Notes tab
 *
 * It was, and that was the second reason place reminders did not fire.
 * `syncFences` ran on the Notes screen's mount and on every return to the
 * app *while that screen existed* — so a phone that opened to Chats and
 * never had Notes visited registered no fences at all.
 *
 * Which matters far more than it sounds, because Android does not keep
 * geofences for ever on the app's behalf. They are dropped:
 *
 * - **on reboot** — the platform's geofence list does not survive it;
 * - **on force-stop**, which is exactly what somebody does to take an
 *   over-the-air update, twice, before testing the thing the update fixed;
 * - when the app is uninstalled or its data cleared, which is fair enough.
 *
 * Re-registering is the only repair available for any of those, and tying it
 * to one tab means the repair happens only if the person happens to visit
 * that tab. So it lives at the root of the signed-in app: mounted for the
 * whole session, syncing on launch and on every foreground.
 *
 * ## Not on a timer
 *
 * Launch and foreground are the moments this phone can have *learned*
 * something changed — a task confirmed on another device, a place deleted, a
 * reboot that wiped the list. A timer would wake the app to ask a question
 * whose answer is almost always "no change". `syncFences` is also called
 * directly after confirming or re-triggering a task, because that is a
 * change this phone made and should not wait for a foreground to act on.
 */
import { useEffect } from 'react';

import { useAppForeground } from '@/lib/foreground';
import { syncFences } from '@/lib/location/place-fences';

export function FenceWatcher() {
  useEffect(() => {
    void syncFences();
  }, []);

  useAppForeground(() => {
    void syncFences();
  });

  return null;
}
