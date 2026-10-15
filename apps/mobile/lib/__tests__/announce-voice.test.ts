/**
 * Which voice an announcement gets read in, and when it gets none.
 *
 * The third case is the one these tests exist for. A phone with no voice for
 * a language has to leave the notification's clip alone — if the app claims
 * the sound and then cannot speak, the announcement is silent, and silence
 * is indistinguishable from the feature being switched off. That was the
 * shape of the original report.
 */
import { pickVoice } from '../announce';

const voice = (language: string) => ({ language });

describe('pickVoice', () => {
  it('takes an exact tag when the engine has one', () => {
    expect(pickVoice([voice('en-US'), voice('te-IN')], 'te-IN')).toBe('te-IN');
  });

  it('falls back to the bare language, which is the common Indian phone', () => {
    // An English engine with no en-IN locale. This is the case the empty
    // error handler used to swallow.
    expect(pickVoice([voice('en-GB'), voice('en')], 'en-IN')).toBe('en');
  });

  it('matches a variant of the same language', () => {
    expect(pickVoice([voice('hi-IN')], 'hi-IN')).toBe('hi-IN');
    expect(pickVoice([voice('te-in')], 'te-IN')).toBe('te-IN');
  });

  it('is case- and separator-insensitive, because engines are not consistent', () => {
    expect(pickVoice([voice('TE_IN')], 'te-IN')).toBe('te');
  });

  it('gives up rather than reading Telugu in an English voice', () => {
    expect(pickVoice([voice('en-US'), voice('en-GB')], 'te-IN')).toBeNull();
  });

  it('gives up on an engine that lists nothing', () => {
    expect(pickVoice([], 'en-IN')).toBeNull();
  });
});
