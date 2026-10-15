/**
 * The device's Firebase registration token, and who it belongs to.
 *
 * Local alarms already make a reminder ring with the app killed and the phone
 * offline — see `alarms.ts`. This is the other gap, and it is the one no
 * amount of client-side scheduling can close: a *message* arriving while the
 * app is closed, and a reminder created somewhere else while this phone was
 * asleep. Both need something to arrive from outside.
 *
 * What the server needs from here is one string. FCM issues it per
 * installation, it changes without warning — a reinstall, a restore from
 * backup, clear-data — and it is meaningless to anybody but Google. So the
 * rules are:
 *
 *   - Register on every sign-in and every launch. The app has no way to know
 *     whether the server already holds this token, and asking would cost the
 *     same request as just sending it — which is why the endpoint is a PUT.
 *     Within one run of the process an unchanged token is not re-sent.
 *   - Register again when FCM rotates it, which it does on its own schedule.
 *   - Hand it back on sign-out, so the next reminder for the person who left
 *     does not ring on a phone somebody else is now holding.
 *
 * Every failure here is swallowed. A phone with no Firebase configuration, no
 * Play Services, or no network still has a working app with working local
 * alarms; push is the part that degrades, and it degrades quietly rather than
 * putting an error in front of somebody who did not ask for it.
 */

import * as Notifications from 'expo-notifications';
import { Platform } from 'react-native';

import * as alarms from './alarms';
import * as speaker from 'announce-speaker';
import { loadSettings } from './app-lock-prompt';
import { api } from './api';
import { loadPlayback } from './playback-store';
import { shouldReregister } from './push-registration';

/** Matches the `platform` vocabulary the server's device table constrains. */
const PLATFORM = Platform.OS === 'ios' ? 'ios' : 'android';

/**
 * The token this process last sent to the server.
 *
 * Kept so the rotation listener can tell a genuine change from a repeat, and
 * so sign-out knows what to unregister without asking FCM again — the token
 * is still valid at that moment, but a second lookup is a request that can
 * fail at precisely the time we most need it to succeed.
 */
let current: string | null = null;

/**
 * The privacy preference that went with it.
 *
 * Held beside the token because the two are sent together: a change to
 * either has to re-register, and without this a person turning on "hide
 * message text" would see nothing happen until FCM rotated their token of
 * its own accord — which can be days.
 */
let currentPrivacy = false;

/**
 * And whether this phone said it would speak announcements itself.
 *
 * Held for exactly the same reason as the privacy flag, and added after
 * forgetting to. The guard below compared the token and the privacy flag
 * only, so turning on "say the whole line with my name" called `register`,
 * matched on both, and returned `true` having sent nothing. The server went
 * on addressing the phone with the clip channel, the switch did nothing
 * whatever, and the one place that could have revealed it — the device row —
 * kept saying `speaks_natively = false`, which read as a capability problem
 * rather than a message never sent.
 *
 * `null` rather than `false` so "not yet registered this process" is distinct
 * from "registered as false". Without that distinction the first registration
 * of a process whose answer is `false` matches the guard and is skipped,
 * which is how a pruned device row stays pruned.
 */
let currentSpeaks: boolean | null = null;

/**
 * Ask FCM for this installation's token.
 *
 * Returns null rather than throwing on every one of the ordinary reasons this
 * fails: Expo Go, which has no Firebase app of its own; a build made without
 * `google-services.json`; a device with no Play Services. None of those is a
 * fault the person using the app can do anything about.
 */
async function deviceToken(): Promise<string | null> {
  try {
    const token = await Notifications.getDevicePushTokenAsync();
    return typeof token.data === 'string' ? token.data : null;
  } catch (error) {
    // Logged, not surfaced. This is the line to look for when push is silent.
    console.warn('[push] no registration token:', error);
    return null;
  }
}

/**
 * Tell the server this device belongs to the signed-in user.
 *
 * Safe to call at any point after sign-in, and safe to call repeatedly.
 * Returns whether the server now has the token, which is what a test asserts
 * on and what nothing else needs.
 */
export async function register(hideNotificationContent?: boolean): Promise<boolean> {
  // Read from the keystore when the caller does not say. `applySession`
  // calls this from outside React and has no access to the lock's context;
  // making it fetch the value itself keeps that path from having to know
  // the feature exists at all.
  const hidden = hideNotificationContent ?? (await loadSettings()).hideNotificationContent;
  // Permission first: a token that cannot draw a notification is not much use,
  // and this is the natural moment to ask — the person has just signed in and
  // the reason for the dialog is obvious. `prepare` is idempotent and also
  // creates the channels the server names in its payloads.
  //
  // Guarded like everything else that crosses into the native module: this is
  // called from `applySession` without being awaited, so a rejection here
  // surfaces as an unhandled promise rejection during sign-in rather than as
  // anything to do with push.
  try {
    await alarms.prepare();
  } catch (error) {
    console.warn('[push] notification permission unavailable:', error);
    return false;
  }

  const token = await deviceToken();
  if (!token) return false;

  // Already sent, this process, for this session. `applySession` runs on every
  // token refresh — roughly every fourteen minutes, and again each time the
  // app comes back to the foreground — and re-sending an unchanged string that
  // often is a request for nothing.
  //
  // The privacy preference is part of what was sent, so a change to it has
  // to re-register even when the token has not moved. Without that, turning
  // the option on would do nothing until FCM happened to rotate the token.
  //
  // Deliberately per-process rather than persisted. A cold start re-registers,
  // which is what repairs a row the server pruned while this device was
  // unreachable; sign-out clears it, so the next person gets their own claim.
  // Loaded before it is read, not merely hoped to be.
  //
  // `register` is called from `applySession` without being awaited, and
  // `loadPlayback` is fired at module scope the same way, so this used to be
  // a race between a keystore read and a network call. Losing it meant
  // reporting the default — `speakAloud: false` — regardless of what the
  // person had chosen. Idempotent and already resolved in the common case.
  const speaks = (await loadPlayback()).speakAloud && speaker.isAvailable();

  if (!shouldReregister({ token, hidden, speaks }, { token: current, hidden: currentPrivacy, speaks: currentSpeaks })) {
    return true;
  }

  try {
    const { error } = await api.PUT('/v1/notifications/devices', {
      body: {
        push_token: token,
        platform: PLATFORM,
        // Which channel the server should address this phone on. The app
        // lock itself never leaves the device; this is the one part the
        // server has to know, because lock-screen visibility belongs to an
        // Android channel and the channel is named in the push payload.
        hide_notification_content: hidden,
        // Whether this phone rings its own reminder alarms, so the sweep can
        // send the pushed copy on a silent channel instead of one carrying
        // sixty seconds of alarm the system plays and nothing can stop.
        //
        // `ringsExactly` rather than `ringsNatively`: it is only true when
        // the module is present *and* the exact-alarm permission is granted.
        // False is the safe direction — it means the old sounding push, which
        // is a reminder that rings the way it used to. A wrong true would be a
        // silent push next to a local alarm that may never fire on time,
        // which is a reminder that makes no sound at all.
        rings_natively: alarms.ringsExactly(),
        // Whether this phone can read the whole announcement aloud, name
        // included. True only when the engine answered that it has a voice
        // for at least one of the three languages — not merely when the
        // module is in the build.
        //
        // False is the safe direction again: it means the announcement push
        // keeps the clip channel, which is nameless and is what every build
        // before this did. A wrong true is a silent channel with nothing to
        // fill it.
        //
        // And the person's own choice, not just the capability. Reporting
        // true is what makes the server send a *silent* channel, and a silent
        // channel with a service that never ran is an announcement nobody
        // hears — so this is only ever true when somebody has asked for it.
        speaks_natively: speaks,
      },
    });
    if (error) return false;
  } catch {
    // Offline at sign-in. The next launch registers.
    return false;
  }

  current = token;
  currentPrivacy = hidden;
  currentSpeaks = speaks;
  // eslint-disable-next-line no-console
  console.log(`[push] registered: speaks=${speaks} hidden=${hidden}`);
  return true;
}

/**
 * Give the token back, so this device stops receiving the departing user's
 * notifications.
 *
 * Deliberately does not ask FCM to delete the token itself. The installation
 * is the same one, the next person to sign in wants the same token, and
 * deleting it would mean the phone spends the first minutes of the next
 * session unreachable while FCM mints a new one.
 */
export async function unregister(): Promise<void> {
  const token = current ?? (await deviceToken());
  current = null;
  currentPrivacy = false;
  currentSpeaks = null;
  if (!token) return;

  try {
    await api.DELETE('/v1/notifications/devices', {
      params: { query: { push_token: token } },
    });
  } catch {
    // Signing out with no network. The server will find out the next time
    // this token is registered to somebody else, or when FCM reports it dead.
  }
}

/**
 * Re-register when FCM rotates the token underneath us.
 *
 * Rotation is silent and not rare — it happens on restore, on clear-data, and
 * at Google's discretion. Without this, a phone quietly stops receiving
 * anything and there is no symptom to notice: everything looks fine, and
 * nothing arrives.
 *
 * Returns an unsubscribe, for the effect that set it up.
 */
export function watchForRotation(): () => void {
  // Guarded, and the guard is the point.
  //
  // A build made without `google-services.json` has no initialised Firebase
  // app, and merely *subscribing* to token changes reaches far enough into
  // the native module to throw. This runs in an effect at the root of the
  // tree, so an exception here does not degrade push — it unmounts the app
  // and leaves a blank screen behind a splash that has already hidden, with
  // nothing on it to say why.
  //
  // Which is the whole reason this module exists in the shape it does: push
  // is the optional half of delivery, and no part of it is allowed to be
  // load-bearing for the app starting.
  try {
    const subscription = Notifications.addPushTokenListener((token) => {
      if (typeof token.data !== 'string' || token.data === current) return;
      void register();
    });
    return () => subscription.remove();
  } catch (error) {
    console.warn('[push] cannot watch for token rotation:', error);
    // A no-op unsubscribe, so the caller's cleanup stays uniform.
    return () => {};
  }
}
