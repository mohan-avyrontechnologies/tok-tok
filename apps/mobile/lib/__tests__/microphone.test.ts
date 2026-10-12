/**
 * Which kind of "no" the microphone gave, and what to say about it.
 *
 * This is invisible on a developer's phone, where the permission has been
 * granted since the first run — which is precisely how three screens came
 * to tell people to turn on a setting that was not there.
 *
 * `RECORD_AUDIO` had been stripped from the manifest: the camera work set
 * `microphonePermission: false` on the image-picker plugin, which is not
 * "the picker does not need it" but `withBlockedPermissions`, a
 * `tools:node="remove"` that beats both the `android.permissions` list and
 * expo-audio's own plugin. Android cannot prompt for a permission an app
 * never declared, so the request returned `granted: false, canAskAgain:
 * false` with no prompt — identical, from the response alone, to somebody
 * having chosen "never ask again".
 *
 * Only the sequence tells them apart, and that is what these pin.
 */

import { microphoneMessage, microphoneOutcome } from '../microphone';

const UNASKED = { granted: false, canAskAgain: true, status: 'undetermined' };
const REFUSED_ONCE = { granted: false, canAskAgain: true, status: 'denied' };
const REFUSED_FOREVER = { granted: false, canAskAgain: false, status: 'denied' };
const ALLOWED = { granted: true, canAskAgain: false, status: 'granted' };

describe('when the microphone is given', () => {
  it('is fine however it was asked', () => {
    expect(microphoneOutcome(UNASKED, ALLOWED)).toEqual({ ok: true });
    expect(microphoneOutcome(ALLOWED, ALLOWED)).toEqual({ ok: true });
  });
});

describe('when somebody says not now', () => {
  it('can be asked again', () => {
    expect(microphoneOutcome(UNASKED, REFUSED_ONCE)).toEqual({ ok: false, reason: 'denied' });
  });

  it('is told the prompt will come back', () => {
    const message = microphoneMessage('denied', 'send a message by voice');
    expect(message).toContain('needs the microphone');
    expect(message).not.toContain('Settings');
  });
});

describe('when somebody says never again', () => {
  it('is recognised, because they had been asked before', () => {
    // `status: 'denied'` beforehand is the evidence that a prompt was once
    // shown and answered. That is what makes this a decision rather than
    // an impossibility.
    expect(microphoneOutcome(REFUSED_ONCE, REFUSED_FOREVER)).toEqual({
      ok: false,
      reason: 'blocked',
    });
  });

  it('is pointed at Settings, which is the only thing that can undo it', () => {
    expect(microphoneMessage('blocked', 'send a voice note')).toContain('Settings');
  });
});

describe('when the build cannot ask at all', () => {
  it('is not mistaken for a refusal', () => {
    // The shipped bug. Nobody had answered, and the request came back
    // refusing to ask again — which can only mean no prompt was possible.
    expect(microphoneOutcome(UNASKED, REFUSED_FOREVER)).toEqual({
      ok: false,
      reason: 'unavailable',
    });
  });

  it('does not send anybody to Settings', () => {
    // There is no microphone entry there to change. Sending somebody to
    // look for one is the entire mistake this exists to stop: the app
    // blaming a person for a permission it never declared.
    const message = microphoneMessage('unavailable', 'send a message by voice');
    expect(message).not.toContain('Settings');
    expect(message).toContain('latest version');
  });

  it('holds for every screen that records', () => {
    for (const purpose of [
      'send a message by voice',
      'record a voice note',
      'set a reminder by voice',
    ]) {
      expect(microphoneMessage('unavailable', purpose)).not.toContain('Settings');
    }
  });
});

describe('the three outcomes are distinct', () => {
  it('never returns the same reason for different situations', () => {
    const reasons = [
      microphoneOutcome(UNASKED, REFUSED_ONCE),
      microphoneOutcome(REFUSED_ONCE, REFUSED_FOREVER),
      microphoneOutcome(UNASKED, REFUSED_FOREVER),
    ].map((outcome) => (outcome.ok ? 'ok' : outcome.reason));

    expect(new Set(reasons).size).toBe(3);
  });

  it('gives each of them its own sentence', () => {
    const sentences = (['denied', 'blocked', 'unavailable'] as const).map((reason) =>
      microphoneMessage(reason, 'send a message by voice'),
    );
    expect(new Set(sentences).size).toBe(3);
  });
});
