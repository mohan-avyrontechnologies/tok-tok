/**
 * Bounding a request that would otherwise wait for ever.
 *
 * Nothing in this product set a timeout on anything, and for most calls
 * that is survivable — a slow list is a slow list. It is not survivable on
 * a *write*. A reminder created against a sleeping server hangs, the
 * screen stays on "saving", and if the app is backgrounded or the request
 * reclaimed, the reminder is gone with no error anywhere. That is how a
 * reminder set for 6pm never rang and nothing in any log said why.
 *
 * ## Why ninety seconds and not ten
 *
 * It was chosen against a cold start. The API used to sleep after fifteen
 * minutes idle and its first request afterwards was measured at **72
 * seconds** to first byte; a timeout under that would abort perfectly good
 * requests — and worse, abort them *after* the server had committed the
 * write, so retrying would produce two reminders.
 *
 * The API has since moved to a plan that does not sleep, and warm requests
 * answer in about 100ms. So this is now a generous bound rather than a
 * necessary one, and it is left generous deliberately: it is not a latency
 * budget, it is a liveness bound, and the cost of it being too long is a
 * spinner on a request that was already lost. The cost of it being too
 * short is a duplicate reminder, which is worse and silent.
 *
 * Worth revisiting as a deliberate decision, with the 100ms figure in hand
 * — not worth quietly tightening because the plan changed.
 */

/** How long a write may take before it is treated as dead. */
export const SAVE_TIMEOUT_MS = 90_000;

/**
 * An abort signal that fires after `ms`, and the way to stand it down.
 *
 * `AbortController` with a timer rather than `AbortSignal.timeout`, which
 * is absent from older React Native runtimes — a call that works in a
 * browser and throws on a phone is the worst of the available options.
 *
 * The caller must invoke `cancel()` when the request settles. Without it
 * the timer keeps the event loop busy for the full ninety seconds after a
 * reply that arrived in two.
 */
export function timeoutSignal(ms: number = SAVE_TIMEOUT_MS): {
  signal: AbortSignal;
  cancel: () => void;
} {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  return {
    signal: controller.signal,
    cancel: () => clearTimeout(timer),
  };
}

/**
 * Whether this failure was the timeout above rather than the server.
 *
 * Worth telling apart, because the honest sentence differs. A server that
 * said no has a reason worth repeating; a request that never came back
 * means nobody knows whether the write landed, and the message has to say
 * so rather than claim it failed.
 */
export function timedOut(error: unknown): boolean {
  return (
    error instanceof Error && (error.name === 'AbortError' || error.name === 'TimeoutError')
  );
}
