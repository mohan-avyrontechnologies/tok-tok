/**
 * Done and Snooze, pressed in the notification shade.
 *
 * The reason these buttons are worth testing rather than just shipping: the
 * handler runs in a context with no UI and possibly no app. There is nowhere
 * to show a failure, nothing to navigate, and the only state it gets is the
 * payload the notification was scheduled with. Every one of those is a way to
 * silently do nothing, which is indistinguishable from the button not working.
 *
 * Four things are asserted, and the first two are bugs this caught:
 *
 * - **Both id spellings are read.** A local alarm writes `reminderId`; the
 *   server's push writes `reminder_id`. Reading only one means the buttons
 *   work on reminders this phone scheduled and quietly do nothing on reminders
 *   that arrived over the network — the half nobody would test by hand.
 * - **The default action is ignored here.** Tapping the notification body is
 *   navigation, handled in `_layout.tsx`. Acting on it here would complete a
 *   reminder somebody only wanted to look at.
 * - A failed request is swallowed rather than thrown, because an unhandled
 *   rejection in a background task is worse than a reminder still in the list.
 * - The schedule is rebuilt afterwards, since the alarm for this reminder has
 *   either gone away or moved.
 */

// Both factories build their own mocks, and the handles are fetched back with
// `jest.requireMock` afterwards. The obvious arrangement — a module-level
// `const mockX = jest.fn()` referenced from the factory — silently does not
// work here: `jest.mock` is hoisted above the imports, importing `../alarms`
// requires `../api` immediately, and the factory runs while those consts are
// still uninitialised. `api.POST` comes out `undefined`, every call throws a
// TypeError the handler correctly swallows, and the test sees a perfectly
// plausible "zero calls".
jest.mock("expo-notifications", () => {
  const listeners: Array<(response: unknown) => void> = [];
  const remove = jest.fn();
  return {
    __listeners: listeners,
    __remove: remove,
    addNotificationResponseReceivedListener: (fn: (r: unknown) => void) => {
      listeners.push(fn);
      return { remove };
    },
    setNotificationCategoryAsync: jest.fn().mockResolvedValue(undefined),
    scheduleNotificationAsync: jest.fn().mockResolvedValue("handle"),
    cancelScheduledNotificationAsync: jest.fn().mockResolvedValue(undefined),
    getAllScheduledNotificationsAsync: jest.fn().mockResolvedValue([]),
    setNotificationChannelAsync: jest.fn().mockResolvedValue(undefined),
    deleteNotificationChannelAsync: jest.fn().mockResolvedValue(undefined),
    getPermissionsAsync: jest.fn().mockResolvedValue({ granted: true }),
    requestPermissionsAsync: jest.fn().mockResolvedValue({ granted: true }),
    setNotificationHandler: jest.fn(),
    DEFAULT_ACTION_IDENTIFIER: "expo.modules.notifications.actions.DEFAULT",
    SchedulableTriggerInputTypes: { DATE: "date" },
    AndroidImportance: { MAX: 5, HIGH: 4 },
    AndroidNotificationVisibility: { PUBLIC: 1, PRIVATE: 0 },
    AndroidAudioUsage: { ALARM: 4 },
    AndroidAudioContentType: { SONIFICATION: 4 },
  };
});

jest.mock("../api", () => ({
  api: {
    POST: jest.fn().mockResolvedValue({ data: {}, error: undefined }),
    GET: jest.fn().mockResolvedValue({ data: undefined, error: "offline" }),
  },
}));

import {
  ACTIONS,
  CATEGORIES,
  CHANNELS,
  SNOOZE_MINUTES,
  respondToActions,
} from "../alarms";

const notifications = jest.requireMock("expo-notifications") as Record<string, never>;
const mockListeners = notifications.__listeners as unknown as Array<
  (response: unknown) => void
>;
const mockRemove = notifications.__remove as unknown as jest.Mock;
const mockedApi = (jest.requireMock("../api") as { api: Record<string, jest.Mock> }).api;
const mockPOST = mockedApi.POST;
const mockGET = mockedApi.GET;

const DEFAULT_ACTION = "expo.modules.notifications.actions.DEFAULT";

function fire(action: string, data: Record<string, unknown> | undefined) {
  for (const listener of mockListeners) {
    listener({
      actionIdentifier: action,
      notification: { request: { content: { data } } },
    });
  }
}

/** The handler's work happens in a detached promise; let it settle. */
const settle = () => new Promise((resolve) => setImmediate(resolve));

beforeEach(() => {
  mockListeners.length = 0;
  mockPOST.mockClear();
  mockGET.mockClear();
  mockRemove.mockClear();
  mockPOST.mockResolvedValue({ data: {}, error: undefined });
});

describe("the identifiers", () => {
  it("are versioned, like the channels", () => {
    // A category is registered per install, and a phone that saw an earlier
    // set of actions keeps them. A new id is the only way to ship a change.
    expect(CATEGORIES.reminder).toMatch(/-v\d+$/);
  });

  it("name the two actions the handler reads back", () => {
    expect(ACTIONS).toEqual({ done: "done", snooze: "snooze" });
  });
});

describe("Done", () => {
  it("completes the reminder named by a local alarm", async () => {
    respondToActions();
    fire(ACTIONS.done, { reminderId: "rem_1" });
    await settle();

    expect(mockPOST).toHaveBeenCalledWith("/v1/reminders/{reminder_id}/complete", {
      params: { path: { reminder_id: "rem_1" } },
    });
  });

  it("completes the reminder named by a pushed one", async () => {
    // The bug this exists for: the server writes snake case.
    respondToActions();
    fire(ACTIONS.done, { type: "reminder", reminder_id: "rem_2" });
    await settle();

    expect(mockPOST).toHaveBeenCalledWith("/v1/reminders/{reminder_id}/complete", {
      params: { path: { reminder_id: "rem_2" } },
    });
  });

  it("rebuilds the schedule afterwards", async () => {
    respondToActions();
    fire(ACTIONS.done, { reminderId: "rem_1" });
    await settle();

    // `resync` fetches the list; the alarm for this one has gone away.
    expect(mockGET).toHaveBeenCalledWith("/v1/reminders", expect.anything());
  });
});

describe("Snooze", () => {
  it("moves the reminder by the advertised number of minutes", async () => {
    respondToActions();
    fire(ACTIONS.snooze, { reminderId: "rem_1" });
    await settle();

    expect(mockPOST).toHaveBeenCalledWith("/v1/reminders/{reminder_id}/snooze", {
      params: { path: { reminder_id: "rem_1" } },
      body: { minutes: SNOOZE_MINUTES },
    });
  });

  it("advertises the same number it sends", () => {
    // The button says "Snooze 10m" and must not send 15.
    expect(SNOOZE_MINUTES).toBe(10);
  });
});

describe("what it does not act on", () => {
  it("ignores a tap on the notification body", async () => {
    // That means "open the app", and `_layout.tsx` routes it. Completing a
    // reminder somebody only wanted to look at would be worse than useless.
    respondToActions();
    fire(DEFAULT_ACTION, { reminderId: "rem_1" });
    await settle();

    expect(mockPOST).not.toHaveBeenCalled();
  });

  it("ignores an action it does not recognise", async () => {
    respondToActions();
    fire("some-future-action", { reminderId: "rem_1" });
    await settle();

    expect(mockPOST).not.toHaveBeenCalled();
  });

  it.each([
    ["no data at all", undefined],
    ["data without an id", { type: "reminder" } as Record<string, unknown>],
    ["an id that is not a string", { reminderId: 42 } as Record<string, unknown>],
    ["an empty id", { reminderId: "" } as Record<string, unknown>],
  ])("does nothing given %s", async (_label, data) => {
    respondToActions();
    fire(ACTIONS.done, data);
    await settle();

    expect(mockPOST).not.toHaveBeenCalled();
  });
});

describe("failures", () => {
  it("swallows a failed request rather than throwing into the background", async () => {
    mockPOST.mockRejectedValue(new Error("offline"));
    respondToActions();

    expect(() => fire(ACTIONS.done, { reminderId: "rem_1" })).not.toThrow();
    await settle();
    // The reminder is still in the list, which is the recoverable outcome.
    expect(mockPOST).toHaveBeenCalled();
  });
});

describe("unsubscribing", () => {
  it("returns a function that removes the listener", () => {
    const stop = respondToActions();
    stop();
    expect(mockRemove).toHaveBeenCalled();
  });
});

describe("obligations wear the same two buttons", () => {
  it("completes an obligation rather than a reminder", async () => {
    // The payload is what says which table the thing lives in. Sending a
    // reminder complete for an obligation id would 404 silently.
    respondToActions();
    fire(ACTIONS.done, { type: "obligation", obligation_id: "obl_1" });
    await settle();

    expect(mockPOST).toHaveBeenCalledWith("/v1/obligations/{obligation_id}/complete", {
      params: { path: { obligation_id: "obl_1" } },
    });
  });

  it("snoozes an obligation", async () => {
    respondToActions();
    fire(ACTIONS.snooze, { type: "obligation", obligation_id: "obl_1" });
    await settle();

    expect(mockPOST).toHaveBeenCalledWith("/v1/obligations/{obligation_id}/snooze", {
      params: { path: { obligation_id: "obl_1" } },
      body: { minutes: SNOOZE_MINUTES },
    });
  });

  it("does not also call the reminder endpoint", async () => {
    respondToActions();
    fire(ACTIONS.done, { type: "obligation", obligation_id: "obl_1" });
    await settle();

    const paths = mockPOST.mock.calls.map((call: unknown[]) => call[0]);
    expect(paths).not.toContain("/v1/reminders/{reminder_id}/complete");
    expect(paths).toHaveLength(1);
  });

  it("prefers the obligation when both ids somehow arrive", async () => {
    // The more specific claim wins. A payload carrying both is a server bug
    // rather than a case to split evenly.
    respondToActions();
    fire(ACTIONS.done, { obligation_id: "obl_1", reminderId: "rem_1" });
    await settle();

    expect(mockPOST).toHaveBeenCalledWith("/v1/obligations/{obligation_id}/complete", {
      params: { path: { obligation_id: "obl_1" } },
    });
    expect(mockPOST).toHaveBeenCalledTimes(1);
  });

  it("ignores an obligation payload with no id", async () => {
    respondToActions();
    fire(ACTIONS.done, { type: "obligation" });
    await settle();

    expect(mockPOST).not.toHaveBeenCalled();
  });
});

describe("the channels and categories the server names", () => {
  it("declares a channel for obligations", () => {
    // `OBLIGATION_CHANNEL` in the worker's sweep names this exact string. A
    // channel the device has never created falls back to a silent default,
    // which is a push that arrives with no sound and no explanation.
    expect(CHANNELS.obligation).toBe("obligations-v1");
  });

  it("declares a category for obligations", () => {
    expect(CATEGORIES.obligation).toBe("obligation-actions-v1");
  });

  it("gives obligations their own category, not the reminder one", () => {
    // The handler routes on the payload, but two categories keep the two
    // kinds independently versionable.
    expect(CATEGORIES.obligation).not.toBe(CATEGORIES.reminder);
  });
});
