/**
 * Bounding a write, and telling a timeout apart from a refusal.
 *
 * Shared by both platforms, tested here because this is the only jest
 * runner in the repository.
 *
 * The thing worth pinning is the *value*. Nothing in this product set a
 * timeout on anything, and the obvious fix — ten seconds, like any sane
 * API — would have been worse than none: the API slept, a cold start was
 * measured at 72 seconds, and a ten-second abort would cancel perfectly
 * good requests *after* the server had committed the write. Retrying then
 * produces two reminders.
 *
 * The API has since moved to a plan that does not sleep, so that 72 seconds
 * is history rather than a live constraint. The assertion stays, and so
 * does the number: the bound is a liveness bound rather than a latency
 * budget, the cost of it being too short is a duplicate reminder, and
 * tightening it should be a decision somebody takes on purpose — which is
 * exactly what failing this file makes it.
 */

import { SAVE_TIMEOUT_MS, timedOut, timeoutSignal } from '@toktok/contracts';

/** What a cold start took on the plan this was chosen against, measured. */
const MEASURED_COLD_START_MS = 72_000;

describe('how long a write may take', () => {
  it('outlasts a real cold start', () => {
    // Shorter than this and the timeout fires on requests that were going
    // to succeed — and may already have succeeded on the server, which is
    // the expensive way to be wrong.
    expect(SAVE_TIMEOUT_MS).toBeGreaterThan(MEASURED_COLD_START_MS);
  });

  it('is still a bound, not an eternity', () => {
    // The point is that a dead request stops pretending. Anything past a
    // couple of minutes is indistinguishable from the hang it replaced.
    expect(SAVE_TIMEOUT_MS).toBeLessThanOrEqual(120_000);
  });
});

describe('timeoutSignal', () => {
  it('starts unaborted', () => {
    const { signal, cancel } = timeoutSignal(1000);
    expect(signal.aborted).toBe(false);
    cancel();
  });

  it('aborts once the time is up', async () => {
    const { signal, cancel } = timeoutSignal(10);
    await new Promise((resolve) => setTimeout(resolve, 40));
    expect(signal.aborted).toBe(true);
    cancel();
  });

  it('does not abort after it is stood down', async () => {
    // The caller cancels when the request settles. Without it the timer
    // keeps the loop busy for the full ninety seconds after a reply that
    // arrived in two.
    const { signal, cancel } = timeoutSignal(10);
    cancel();
    await new Promise((resolve) => setTimeout(resolve, 40));
    expect(signal.aborted).toBe(false);
  });
});

describe('telling a timeout from a refusal', () => {
  it('recognises an abort', () => {
    const error = new Error('aborted');
    error.name = 'AbortError';
    expect(timedOut(error)).toBe(true);
  });

  it('recognises the other spelling', () => {
    const error = new Error('timed out');
    error.name = 'TimeoutError';
    expect(timedOut(error)).toBe(true);
  });

  it('does not mistake an ordinary failure for one', () => {
    // The distinction decides the sentence shown. A server that said no
    // has a reason worth repeating; a request that never came back means
    // nobody knows whether the write landed, and the message has to say
    // so rather than claim it failed.
    expect(timedOut(new Error('network down'))).toBe(false);
    expect(timedOut(new TypeError('bad json'))).toBe(false);
  });

  it('survives something that is not an error at all', () => {
    expect(timedOut(null)).toBe(false);
    expect(timedOut('AbortError')).toBe(false);
    expect(timedOut(undefined)).toBe(false);
  });
});
