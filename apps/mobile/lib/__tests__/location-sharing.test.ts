/**
 * Sharing where you are, and — the half that matters — stopping.
 *
 * The cases worth the most are the ones where nothing is running: a share
 * whose fifteen minutes elapsed while the app was killed has to be over when
 * the app comes back, because the alternative is a phone that kept
 * broadcasting its owner's position after they thought they had stopped.
 */
import {
  DEFAULT_PUBLISH,
  IDLE,
  LIVE_DURATIONS,
  durationLabel,
  durationMs,
  reduceShare,
  remainingMs,
  shouldPublish,
  type ShareState,
} from '../location/sharing';

const T0 = 1_760_000_000_000;

function sharing(over: Partial<Extract<ShareState, { status: 'sharing' }>> = {}): ShareState {
  return {
    status: 'sharing',
    shareId: 's1',
    duration: '15m',
    startedAtMs: T0,
    expiresAtMs: T0 + durationMs('15m'),
    lastPublished: null,
    ...over,
  };
}

describe('the durations on offer', () => {
  it('is fifteen minutes, an hour and eight hours', () => {
    expect(LIVE_DURATIONS).toEqual(['15m', '1h', '8h']);
  });

  it('converts each one', () => {
    expect(durationMs('15m')).toBe(15 * 60_000);
    expect(durationMs('1h')).toBe(60 * 60_000);
    expect(durationMs('8h')).toBe(8 * 60 * 60_000);
  });

  it('labels each one distinctly', () => {
    const labels = LIVE_DURATIONS.map(durationLabel);
    expect(new Set(labels).size).toBe(LIVE_DURATIONS.length);
  });

  it('orders them shortest first', () => {
    const lengths = LIVE_DURATIONS.map(durationMs);
    expect(lengths).toEqual([...lengths].sort((a, b) => a - b));
  });
});

describe('starting', () => {
  it('records the instant it ends, not a countdown', () => {
    // A countdown does not survive the process being killed, and Android
    // kills backgrounded apps constantly. An instant does.
    const { state } = reduceShare(IDLE, {
      type: 'start',
      shareId: 's1',
      duration: '1h',
      atMs: T0,
    });
    expect(state).toMatchObject({
      status: 'sharing',
      expiresAtMs: T0 + 60 * 60_000,
    });
  });

  it('replaces an existing share rather than running two', () => {
    const first = reduceShare(IDLE, {
      type: 'start',
      shareId: 's1',
      duration: '15m',
      atMs: T0,
    });
    const second = reduceShare(first.state, {
      type: 'start',
      shareId: 's2',
      duration: '8h',
      atMs: T0 + 1_000,
    });
    expect(second.state).toMatchObject({ status: 'sharing', shareId: 's2', duration: '8h' });
  });
});

describe('stopping', () => {
  it('ends on request and says so once', () => {
    const { state, justEnded } = reduceShare(sharing(), { type: 'stop', atMs: T0 + 1_000 });
    expect(state).toMatchObject({ status: 'ended', reason: 'stopped' });
    expect(justEnded).toBe('stopped');
  });

  it('does not end twice', () => {
    // The stop button and an expiry tick can land in either order, and only
    // one of them should tell the server.
    const first = reduceShare(sharing(), { type: 'stop', atMs: T0 + 1_000 });
    const again = reduceShare(first.state, { type: 'tick', atMs: T0 + 10_000_000 });
    expect(again.justEnded).toBeNull();
    const stopped = reduceShare(first.state, { type: 'stop', atMs: T0 + 2_000 });
    expect(stopped.justEnded).toBeNull();
  });

  it('distinguishes why it ended', () => {
    // The recipient's map and the sharer's screen say different things for
    // each of these, and only one of them is worth interrupting the sharer
    // about.
    for (const [event, reason] of [
      ['permission_lost', 'permission_lost'],
      ['signed_out', 'signed_out'],
    ] as const) {
      const { state } = reduceShare(sharing(), { type: event, atMs: T0 + 5_000 });
      expect(state).toMatchObject({ status: 'ended', reason });
    }
  });

  it('ignores a stop when nothing is being shared', () => {
    expect(reduceShare(IDLE, { type: 'stop', atMs: T0 }).justEnded).toBeNull();
  });
});

describe('expiring', () => {
  it('is over at the instant, not after it', () => {
    // "15 minutes" that keeps publishing at 15:00.001 is a promise broken
    // by a rounding choice.
    const at = T0 + durationMs('15m');
    const { state, justEnded } = reduceShare(sharing(), { type: 'tick', atMs: at });
    expect(justEnded).toBe('expired');
    expect(state).toMatchObject({ status: 'ended', endedAtMs: at });
  });

  it('is still live one millisecond before', () => {
    const at = T0 + durationMs('15m') - 1;
    expect(reduceShare(sharing(), { type: 'tick', atMs: at }).justEnded).toBeNull();
  });

  it('ends a share whose time passed while nothing was running', () => {
    /**
     * The case the whole design turns on. Somebody shares for fifteen
     * minutes, the system kills the app, and it is reopened two hours
     * later. Nothing counted down and nothing needed to — the share is over
     * because the instant has passed, and the first tick on resume says so.
     */
    const { state, justEnded } = reduceShare(sharing(), {
      type: 'tick',
      atMs: T0 + 2 * 60 * 60_000,
    });
    expect(justEnded).toBe('expired');
    // Timed at its expiry rather than at the moment somebody noticed, so
    // the recipient is told when it really ended.
    expect(state).toMatchObject({ endedAtMs: T0 + durationMs('15m') });
  });

  it('reports the time left, and never a negative one', () => {
    expect(remainingMs(sharing(), T0)).toBe(durationMs('15m'));
    expect(remainingMs(sharing(), T0 + 60_000)).toBe(durationMs('15m') - 60_000);
    expect(remainingMs(sharing(), T0 + 10 * 60 * 60_000)).toBe(0);
    expect(remainingMs(IDLE, T0)).toBe(0);
  });
});

describe('deciding what is worth sending', () => {
  const point = (atMs: number) => ({ latitude: 17.44, longitude: 78.37, atMs });

  it('always sends the first fix', () => {
    // A live share whose map is empty for the first two minutes looks
    // broken on the other end.
    expect(shouldPublish(sharing(), point(T0), 0)).toBe(true);
  });

  it('sends nothing at all when not sharing', () => {
    expect(shouldPublish(IDLE, point(T0), 10_000)).toBe(false);
    const ended = reduceShare(sharing(), { type: 'stop', atMs: T0 }).state;
    expect(shouldPublish(ended, point(T0 + 60_000), 10_000)).toBe(false);
  });

  it('holds back a fix that arrives too soon', () => {
    // The platform will happily deliver fixes faster than anybody needs
    // them, and every one is a request and a radio wake.
    const state = sharing({ lastPublished: point(T0) });
    expect(shouldPublish(state, point(T0 + 1_000), 500)).toBe(false);
  });

  it('sends when the phone has moved far enough', () => {
    const state = sharing({ lastPublished: point(T0) });
    expect(
      shouldPublish(state, point(T0 + DEFAULT_PUBLISH.minIntervalMs), DEFAULT_PUBLISH.minDistanceM),
    ).toBe(true);
  });

  it('holds back a small wander', () => {
    // GPS jitter while sitting at a desk is movement the recipient does not
    // need and the battery should not pay for.
    const state = sharing({ lastPublished: point(T0) });
    expect(shouldPublish(state, point(T0 + 15_000), 5)).toBe(false);
  });

  it('sends anyway once it has been quiet too long', () => {
    // A map that has not updated in ten minutes is indistinguishable from a
    // share that has broken, so a stationary phone still checks in.
    const state = sharing({ lastPublished: point(T0) });
    expect(shouldPublish(state, point(T0 + DEFAULT_PUBLISH.maxIntervalMs), 0)).toBe(true);
  });

  it('drops a fix older than the one already sent', () => {
    // Queued fixes arrive late and out of order. Keeping them would make
    // the track jump backwards on the recipient's map.
    const state = sharing({ lastPublished: point(T0 + 60_000) });
    expect(shouldPublish(state, point(T0), 10_000)).toBe(false);
    expect(shouldPublish(state, point(T0 + 60_000), 10_000)).toBe(false);
  });
});
