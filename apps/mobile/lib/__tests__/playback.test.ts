/**
 * The playback settings, which are two numbers and a lot of ways to get a
 * bad one off disk.
 *
 * What is worth pinning here is the tolerance rather than the mapping. Both
 * of these are read on the path to making a sound — a speech rate as a
 * sentence starts, a ring cap as an alarm is scheduled — so a stored value
 * from a future build, a half-written file, or a key that was renamed must
 * cost the preference and never the announcement.
 */
import {
  DEFAULT_PLAYBACK,
  DEFAULT_RING_MINUTES,
  DEFAULT_SPEECH_SPEED,
  parsePlayback,
  ringDurationMs,
  SPEECH_RATES,
  SPEECH_SPEEDS,
  speechRate,
  RING_MINUTES,
  type SpeechSpeed,
} from '../playback';

describe('what the speeds mean', () => {
  it('defaults to slow, and slow is a real step down', () => {
    // 0.82 was "a shade under default" and was still reported as too fast to
    // catch a name across a room. This is the number that complaint asked for.
    expect(DEFAULT_SPEECH_SPEED).toBe('slow');
    expect(SPEECH_RATES.slow).toBeCloseTo(0.7);
    expect(speechRate(undefined)).toBeCloseTo(0.7);
  });

  it('keeps normal below conversational', () => {
    // An announcement is not a sentence in a conversation, so even the
    // middle setting reads slower than the engine's own pace.
    expect(SPEECH_RATES.normal).toBeLessThan(1);
    expect(SPEECH_RATES.fast).toBe(1);
  });

  it('orders the three the way the control shows them', () => {
    expect(SPEECH_SPEEDS).toEqual(['slow', 'normal', 'fast']);
    expect(SPEECH_RATES.slow).toBeLessThan(SPEECH_RATES.normal);
    expect(SPEECH_RATES.normal).toBeLessThan(SPEECH_RATES.fast);
  });

  it('falls back rather than returning undefined for an unknown speed', () => {
    // A value from a future build. Reading it must not hand `expo-speech` an
    // undefined rate, which it treats as a reason to say nothing.
    const rate = speechRate('glacial' as SpeechSpeed);
    expect(rate).toBeCloseTo(SPEECH_RATES[DEFAULT_SPEECH_SPEED]);
  });
});

describe('how long it rings', () => {
  it('offers one, two and five minutes', () => {
    expect(RING_MINUTES).toEqual([1, 2, 5]);
  });

  it('defaults to the old fixed cap, so an upgrade changes nothing', () => {
    expect(DEFAULT_RING_MINUTES).toBe(5);
    expect(ringDurationMs(undefined)).toBe(5 * 60_000);
  });

  it('converts to milliseconds for the native ringer', () => {
    expect(ringDurationMs(1)).toBe(60_000);
    expect(ringDurationMs(2)).toBe(120_000);
    expect(ringDurationMs(5)).toBe(300_000);
  });

  it('refuses a duration it was not offered', () => {
    // Zero would be an alarm that stops before it starts, and a very large
    // number would be the drawer problem the cap exists for.
    expect(ringDurationMs(0 as 1)).toBe(5 * 60_000);
    expect(ringDurationMs(600 as 1)).toBe(5 * 60_000);
    expect(ringDurationMs(-1 as 1)).toBe(5 * 60_000);
  });
});

describe('reading whatever was on disk', () => {
  it('takes a well-formed pair', () => {
    expect(parsePlayback('{"speechSpeed":"fast","ringMinutes":2}')).toEqual({
      speechSpeed: 'fast',
      ringMinutes: 2,
      speakAloud: false,
    });
  });

  it('defaults a missing file, an empty one, and nonsense', () => {
    expect(parsePlayback(null)).toEqual(DEFAULT_PLAYBACK);
    expect(parsePlayback('')).toEqual(DEFAULT_PLAYBACK);
    expect(parsePlayback('not json at all')).toEqual(DEFAULT_PLAYBACK);
    expect(parsePlayback('{"speechSpeed"')).toEqual(DEFAULT_PLAYBACK);
  });

  it('defaults a value of the wrong shape entirely', () => {
    // `JSON.parse` is happy with all of these and none of them is a settings
    // object.
    expect(parsePlayback('null')).toEqual(DEFAULT_PLAYBACK);
    expect(parsePlayback('42')).toEqual(DEFAULT_PLAYBACK);
    expect(parsePlayback('"slow"')).toEqual(DEFAULT_PLAYBACK);
    expect(parsePlayback('[]')).toEqual(DEFAULT_PLAYBACK);
  });

  it('keeps the half it understands', () => {
    // A build that adds a third setting, read by one that does not have it —
    // or the reverse. Losing both preferences because one was unreadable
    // would be the wrong trade.
    expect(parsePlayback('{"speechSpeed":"normal"}')).toEqual({
      speechSpeed: 'normal',
      ringMinutes: DEFAULT_RING_MINUTES,
      speakAloud: false,
    });
    expect(parsePlayback('{"ringMinutes":1}')).toEqual({
      speechSpeed: DEFAULT_SPEECH_SPEED,
      ringMinutes: 1,
      speakAloud: false,
    });
  });

  it('rejects a ring duration that arrives as a string', () => {
    // JSON makes this easy to get wrong, and `5` and `"5"` would otherwise
    // behave differently on the same screen.
    expect(parsePlayback('{"ringMinutes":"5"}').ringMinutes).toBe(DEFAULT_RING_MINUTES);
  });
});

/**
 * Reading the line aloud, which is off until somebody asks for it.
 *
 * The default is the whole point. Reporting this as on makes the server send
 * a *silent* notification channel, because the native service is supposed to
 * own the sound — and when that service does not run, nothing makes a sound
 * at all. On the phones this ships to, "does not run" is ordinary: Samsung
 * deep-sleeps background apps and drops the data-only push that wakes it,
 * while still drawing the tray notification from the other push, which needs
 * no app code. Banner, no sound, open or closed, with nothing saying why.
 *
 * So a value that is anything other than a stored `true` has to come back
 * false, and these pin each way that can happen.
 */
describe('parsePlayback: speakAloud', () => {
  it('is off when nothing has been stored', () => {
    expect(parsePlayback(null).speakAloud).toBe(false);
  });

  it('is off for settings written before the choice existed', () => {
    // The upgrade path. Every phone that already has settings on disk takes
    // this branch, and every one of them must land on the audible default.
    expect(parsePlayback(JSON.stringify({ speechSpeed: 'slow', ringMinutes: 5 })).speakAloud).toBe(
      false,
    );
  });

  it('is on only when it was stored as true', () => {
    expect(parsePlayback(JSON.stringify({ speakAloud: true })).speakAloud).toBe(true);
  });

  it('is off for a truthy value that is not true', () => {
    // A half-written file, or a future build storing a string. Neither is
    // consent, and `Boolean("false")` is the bug this forecloses.
    for (const junk of ['true', 1, {}, [], 'yes']) {
      expect(parsePlayback(JSON.stringify({ speakAloud: junk })).speakAloud).toBe(false);
    }
  });

  it('leaves the other settings alone', () => {
    const parsed = parsePlayback(JSON.stringify({ speechSpeed: 'fast', ringMinutes: 1 }));
    expect(parsed.speechSpeed).toBe('fast');
    expect(parsed.ringMinutes).toBe(1);
  });
});
