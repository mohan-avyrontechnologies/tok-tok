/**
 * Every system dialog the recording path opens is marked as the app's own.
 *
 * Reported: tapping "Record a meeting" asked for the phone's unlock. The app
 * lock engages on returning from a departure it cannot account for, and every
 * launch Tok-Tok makes for itself is supposed to be wrapped in
 * `aroundSystemUi` so the return is recognised. One was not.
 *
 * `canRecordWhileHidden` asks Android for notification permission — a
 * foreground service must post a notification, so background recording is a
 * notification question wearing a microphone costume. Unwrapped, the sequence
 * was: tap Record, Android asks, the app leaves `active`, the dialog is
 * answered, the app returns, the lock sees an unexplained departure and
 * challenges. Before the recording had begun, every time.
 *
 * ## Why these are source-level
 *
 * The failure is a missing wrapper, and what proves it fixed is that the
 * wrapper is there. A behavioural test would need an `AppState` transition
 * driven by a real permission dialog, which no test here can produce — and
 * it would still not say *which* launch was missed, which is the only
 * question worth answering when this recurs. The same reasoning as
 * `background-entry-points.test.ts` next door.
 *
 * The companion rule is in `app-lock-system-ui.test.ts`, which owns the
 * behaviour of the window itself.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const lib = join(__dirname, '..');

function source(...parts: string[]): string {
  return readFileSync(join(lib, ...parts), 'utf-8');
}

/** The body of one exported function, up to the next one. */
function body(text: string, signature: string): string {
  const start = text.indexOf(signature);
  expect(start).toBeGreaterThan(-1);
  const after = text.indexOf('\nexport ', start + signature.length);
  return text.slice(start, after === -1 ? undefined : after);
}

describe('asking to record in the background', () => {
  const audio = source('audio.ts');

  it('marks the notification prompt as the app’s own', () => {
    // The reported bug. Without this the lock challenges on the way back.
    const fn = body(audio, 'export async function canRecordWhileHidden');
    expect(fn).toContain('aroundSystemUi');
    expect(fn).toContain('requestNotificationPermissionsAsync');
  });

  it('does not reach the platform outside the wrapper', () => {
    // The specific mistake, stated as the thing it must not look like: a
    // bare call next to a wrapped one is how this comes back.
    const fn = body(audio, 'export async function canRecordWhileHidden');
    const bare = /await requestNotificationPermissionsAsync\(\)/.test(fn);
    expect(bare).toBe(false);
  });

  it('gives the launch a name', () => {
    // The label is what the log line prints, and the log line is how the
    // *next* missed launch gets found: the last arrow before a lock names
    // the culprit. An unlabelled wrapper would still work and would leave
    // the next person grepping.
    const fn = body(audio, 'export async function canRecordWhileHidden');
    expect(fn).toMatch(/'[a-z-]+'/);
  });
});

describe('starting a meeting recording', () => {
  const recordings = source('recordings.ts');

  it('asks for the microphone through the shared helper', () => {
    // Which is wrapped, and which distinguishes the three refusals. This
    // path used to go straight to `prepareToRecordAsync` and let expo-audio
    // raise its own prompt — outside the wrapper, so the lock challenged —
    // or throw, which surfaced as a message naming a permission nobody had
    // been asked for.
    expect(recordings).toContain('askForMicrophone');
    expect(recordings).toContain('microphoneMessage');
  });

  it('asks before touching the recorder', () => {
    // Order is the point. Asking after `prepareToRecordAsync` would be
    // asking after the throw it exists to prevent.
    //
    // Matched on the call and not the name: the name appears in the comments
    // explaining this very fix, which is what the first version of this test
    // found instead — a prose mention, several hundred characters earlier,
    // reported as the recorder being prepared first.
    const asked = recordings.indexOf('await askForMicrophone()');
    const prepared = recordings.indexOf('await recorder.prepareToRecordAsync()');
    expect(asked).toBeGreaterThan(-1);
    expect(prepared).toBeGreaterThan(-1);
    expect(asked).toBeLessThan(prepared);
  });

  it('asks before the notification question too', () => {
    // So a phone that refuses the microphone is never asked about
    // notifications: two dialogs for a recording that is not going to
    // happen is one more than necessary.
    const asked = recordings.indexOf('await askForMicrophone()');
    const hidden = recordings.indexOf('canRecordWhileHidden()');
    expect(hidden).toBeGreaterThan(-1);
    expect(asked).toBeLessThan(hidden);
  });

  it('says what it needs the microphone for', () => {
    // `microphoneMessage` completes "Tok-Tok needs the microphone to …", so
    // the purpose has to read as the end of that sentence.
    expect(recordings).toContain("'record a meeting'");
  });
});

describe('every recording path, for comparison', () => {
  it('asks the same way', () => {
    // The three that always did, plus the meeting recorder that now does.
    // Listed together because the bug was that one of four was different,
    // and a list is what makes a fifth obvious.
    for (const file of ['voice.ts', 'voice-note.ts', 'reminders.ts', 'recordings.ts']) {
      expect(source(file)).toContain('askForMicrophone');
    }
  });
});
