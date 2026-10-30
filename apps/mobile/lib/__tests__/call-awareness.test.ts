/**
 * The ladder's sentences, which are the part of call awareness a defect in
 * would be silent: a wrong permission check crashes loudly, but a sentence
 * claiming more than the grants deliver just quietly lies to the person
 * reading Settings.
 */
import type { CallAwareness, MicProbeResult } from 'call-capture';

jest.mock('call-capture', () => ({
  getCallAwareness: jest.fn(),
  probeMicDuringCall: jest.fn(),
}));

import { awarenessSentence, callTitle, PROBE_ERRORS, probeSentence } from '../call-awareness';

function rung(overrides: Partial<CallAwareness>): CallAwareness {
  return {
    phoneState: false,
    callLog: false,
    contacts: false,
    inCall: false,
    lastCall: null,
    ...overrides,
  };
}

describe('the ladder, one sentence per rung', () => {
  it('with nothing granted, names the thing that still works', () => {
    // "Nothing will happen" would be false — the share route is unaffected,
    // and the sentence has to say so or the denial looks like a breakage.
    expect(awarenessSentence(rung({}))).toContain('share a recording');
  });

  it('with phone state only, says the contact is picked afterwards', () => {
    const sentence = awarenessSentence(rung({ phoneState: true }));
    expect(sentence).toContain('pick the contact after');
    expect(sentence).toContain('call-log');
  });

  it('with the number but no contacts, offers names as the upgrade', () => {
    const sentence = awarenessSentence(rung({ phoneState: true, callLog: true }));
    expect(sentence).toContain('filed by number');
    expect(sentence).toContain('names');
  });

  it('fully granted, claims exactly what happens and no more', () => {
    expect(awarenessSentence(rung({ phoneState: true, callLog: true, contacts: true }))).toBe(
      'Recordings are filed under the contact you were talking to.',
    );
  });
});

describe('what a recording may be called', () => {
  it('prefers the name, falls back to the number, then to nothing', () => {
    expect(callTitle('Hari', '+919876543210')).toBe('Call with Hari');
    expect(callTitle('', '+919876543210')).toBe('Call with +919876543210');
    expect(callTitle('', '')).toBe('Call');
  });

  it('treats whitespace as absent — the native side pads nothing', () => {
    expect(callTitle('  ', ' ')).toBe('Call');
  });
});

describe('the probe verdicts', () => {
  function result(overrides: Partial<MicProbeResult>): MicProbeResult {
    return {
      verdict: 'alive',
      peak: 0,
      rms: 0,
      sampleRate: 16000,
      durationMs: 5000,
      audioMode: 2,
      speakerphoneOn: true,
      ...overrides,
    };
  }

  it('alive says recording is possible, with the numbers shown', () => {
    const sentence = probeSentence(result({ verdict: 'alive', peak: 8123 }));
    expect(sentence).toContain('possible');
    expect(sentence).toContain('8123');
  });

  it('silenced names the consequence and the remaining route', () => {
    const sentence = probeSentence(result({ verdict: 'silenced', peak: 12 }));
    expect(sentence).toContain('capture nothing');
    expect(sentence).toContain('phone’s own recorder');
  });

  it('quiet refuses to conclude', () => {
    // A probe run in silence is indistinguishable from a muted microphone;
    // the sentence must demand a retry, not render a verdict.
    const sentence = probeSentence(result({ verdict: 'quiet', peak: 640 }));
    expect(sentence).toContain('Run it again');
    expect(sentence).not.toContain('possible here');
  });

  it('every native error code has a sentence', () => {
    for (const code of [
      'no_active_call',
      'record_audio_not_granted',
      'audio_record_refused',
      'recording_refused',
    ]) {
      expect(PROBE_ERRORS[code]).toBeTruthy();
    }
  });
});
