/**
 * Photographing something so Tok-Tok can read it.
 *
 * Wraps `expo-image-picker`'s camera, and exists mostly to turn its three
 * outcomes into three the screen can act on. The library reports a refusal
 * and a cancellation in ways that are easy to conflate, and conflating them
 * is what produces the two bad behaviours here: an error toast every time
 * somebody changes their mind and backs out of the camera, or silence when
 * the permission was actually denied and nothing is ever going to happen.
 *
 * Deliberately not `expo-camera`. That gives a view to build a camera
 * around, which would mean writing a shutter, a focus indicator, a torch
 * and an orientation handler to arrive back at the camera the phone already
 * has — and the one this app needs is the ordinary one, pointed at a bill.
 *
 * No photo-library access, by choice. Choosing a file that already exists is
 * what the document picker is for, and asking for the library as well would
 * be asking for read access to every photograph on the phone to avoid one
 * extra tap.
 */
import * as ImagePicker from 'expo-image-picker';

import { CAPTURE_QUALITY } from '@toktok/contracts';
import { aroundSystemUi } from './system-ui';

/**
 * What came of asking for a photograph.
 *
 * - `captured` — there is an image at `uri`, not yet sent anywhere.
 * - `cancelled` — they backed out. Not a failure, and nothing should be
 *   said about it.
 * - `denied` — the camera permission was refused. Worth saying out loud,
 *   and worth saying differently depending on whether asking again is still
 *   possible.
 * - `unavailable` — no camera, or the module could not open it.
 */
export type CaptureResult =
  | { kind: 'captured'; uri: string; width: number; height: number }
  | { kind: 'cancelled' }
  | { kind: 'denied'; canAskAgain: boolean; message: string }
  | { kind: 'unavailable'; message: string };

/**
 * The sentence shown when the camera has been refused.
 *
 * Two of them, because the useful advice differs. While the system will
 * still prompt, trying again is the answer. Once "don't ask again" has been
 * chosen the prompt never reappears, and telling somebody to try again then
 * is telling them to repeat something that cannot work — the only way
 * through is Settings.
 */
export function deniedMessage(canAskAgain: boolean): string {
  return canAskAgain
    ? 'Tok-Tok needs the camera to take a photo. Tap Take photo again to allow it.'
    : 'Camera access is turned off for Tok-Tok. Turn it on in Settings → Apps → Tok-Tok → Permissions.';
}

/**
 * Open the camera and wait for a photograph.
 *
 * Permission is requested rather than only checked: `requestCameraPermissionsAsync`
 * returns the existing answer without prompting when one has already been
 * given, so this is both the first-run prompt and the later check.
 */
export async function takePhoto(): Promise<CaptureResult> {
  let permission: ImagePicker.PermissionResponse;
  try {
    // Wrapped, and this one is easy to miss: the *launch* below was
    // wrapped first and this was not, so the camera still locked the app on
    // its very first use — the run where the permission dialog appears.
    permission = await aroundSystemUi(
      () => ImagePicker.requestCameraPermissionsAsync(),
      'camera-permission',
    );
  } catch {
    return { kind: 'unavailable', message: 'The camera could not be opened on this device.' };
  }

  if (!permission.granted) {
    // `canAskAgain` is the whole difference between "try again" and "go to
    // Settings", and it is only correct when read from the response rather
    // than inferred from `granted`.
    return {
      kind: 'denied',
      canAskAgain: permission.canAskAgain,
      message: deniedMessage(permission.canAskAgain),
    };
  }

  try {
    // The camera is a separate activity, so the app leaves `active` for as
    // long as somebody takes to frame a photo. See `system-ui.ts`.
    const result = await aroundSystemUi(
      () =>
      ImagePicker.launchCameraAsync({
      mediaTypes: ['images'],
      // Off on purpose. The system crop screen is a different gesture from
      // the Retake/Use the app shows next, and two confirmations in a row
      // for one photograph is one too many.
      allowsEditing: false,
      quality: CAPTURE_QUALITY,
      exif: false,
      }),
      'camera-launch',
    );

    if (result.canceled || !result.assets?.length) return { kind: 'cancelled' };

    const asset = result.assets[0]!;
    return {
      kind: 'captured',
      uri: asset.uri,
      width: asset.width ?? 0,
      height: asset.height ?? 0,
    };
  } catch {
    return { kind: 'unavailable', message: 'The camera could not be opened on this device.' };
  }
}
