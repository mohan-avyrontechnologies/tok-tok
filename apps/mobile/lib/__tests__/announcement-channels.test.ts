/**
 * The channels an announcement can arrive on, and why there are eighteen of
 * them rather than six.
 *
 * On Android a notification's sound belongs to its channel, so the spoken
 * clip has to be chosen before the message exists. The server does the
 * choosing: it reads the recipient's language out of their row and names
 * `announce_meeting_te_in`. The phone creates the channels. Those are two
 * different places, and when they disagree Android says nothing at all — a
 * channel id it has never seen falls back to a silent default.
 *
 * Which is what shipped. The channel setup took a language and was called
 * from exactly one place with no argument, so every build created English
 * channels and nothing else, and a comment claimed the profile screen
 * called it again on a language change. Nothing did. Every announcement to
 * anybody reading Tok-Tok in Hindi or Telugu arrived mute — no sound, no
 * spoken line, nothing anywhere saying why, indistinguishable from the
 * whole feature being switched off.
 *
 * So the phone no longer tries to guess which language it will be announced
 * in. It creates every channel the server is capable of naming. These tests
 * pin that, because the failure it replaces was invisible from the phone,
 * invisible from the server, and invisible in English.
 */

import { ANNOUNCEMENT_LANGUAGES, ANNOUNCING, clipName } from '@toktok/contracts';

const channels: { id: string; options: Record<string, unknown> }[] = [];
const groups: string[] = [];

jest.mock('expo-notifications', () => ({
  AndroidImportance: { HIGH: 4, MAX: 5, DEFAULT: 3 },
  AndroidNotificationVisibility: { PRIVATE: 0, PUBLIC: 1 },
  AndroidAudioUsage: { ALARM: 4 },
  AndroidAudioContentType: { SONIFICATION: 4 },
  SchedulableTriggerInputTypes: { DATE: 'date' },
  setNotificationChannelAsync: jest.fn(async (id: string, options: Record<string, unknown>) => {
    channels.push({ id, options });
  }),
  setNotificationChannelGroupAsync: jest.fn(async (id: string) => {
    groups.push(id);
  }),
  setNotificationCategoryAsync: jest.fn(async () => {}),
  deleteNotificationChannelAsync: jest.fn(async () => {}),
  getPermissionsAsync: jest.fn(async () => ({ granted: true })),
  requestPermissionsAsync: jest.fn(async () => ({ granted: true })),
  setNotificationHandler: jest.fn(),
  addNotificationResponseReceivedListener: jest.fn(() => ({ remove: () => {} })),
  getPresentedNotificationsAsync: jest.fn(async () => []),
  dismissNotificationAsync: jest.fn(async () => {}),
  dismissAllNotificationsAsync: jest.fn(async () => {}),
}));

import { CHANNELS, prepareAnnouncementChannels } from '../alarms';

/** The nineteenth channel: silent, so the native speaker owns the sound. */
const SILENT_ANNOUNCE = CHANNELS.announceSilent;
const CHIME_ANNOUNCE = CHANNELS.announceChime;

beforeEach(async () => {
  channels.length = 0;
  groups.length = 0;
  await prepareAnnouncementChannels();
});

/** Every channel id the server can put in a push payload. */
const EVERY_NAMEABLE = ANNOUNCEMENT_LANGUAGES.flatMap((language) =>
  ANNOUNCING.map((category) => clipName(category, language)),
);

describe('the channels the phone creates', () => {
  it('covers every channel the server can name', () => {
    // The property that matters, stated as a property rather than a count:
    // the phone's set must be a superset of what the server can choose,
    // because the server chooses from a database row this phone does not
    // control and cannot be told about in time.
    const created = new Set(channels.map((channel) => channel.id));
    for (const id of EVERY_NAMEABLE) {
      expect(created.has(id)).toBe(true);
    }
  });

  it('covers the languages this phone is not set to', () => {
    // The regression, named. English worked, which is why this shipped:
    // every developer's phone, and every test anybody ran, was in English.
    expect(channels.map((c) => c.id)).toContain('announce_meeting_hi_in');
    expect(channels.map((c) => c.id)).toContain('announce_meeting_te_in');
  });

  /**
   * The eighteen sounding ones, which is what this file is mostly about.
   *
   * Separated from the nineteenth because the silent channel is the opposite
   * of them by design: it carries no clip precisely so the native speaker can
   * read the line aloud instead, name included, without the two sounding over
   * each other.
   */
  /** The eighteen spoken clips: one per category per language. */
  const clips = () =>
    channels.filter((c) => c.id !== SILENT_ANNOUNCE && c.id !== CHIME_ANNOUNCE);

  it('creates one per category per language and no more', () => {
    expect(clips()).toHaveLength(ANNOUNCING.length * ANNOUNCEMENT_LANGUAGES.length);
    expect(new Set(channels.map((c) => c.id)).size).toBe(channels.length);
  });

  it('gives each one its own clip as its sound', () => {
    // The sound is the whole feature. A channel created without one is a
    // notification that arrives silently and looks like nothing happened.
    for (const channel of clips()) {
      expect(channel.options.sound).toBe(`${channel.id}.wav`);
    }
  });

  it('also creates one chime channel, for a phone that speaks the line', () => {
    // The third answer to one question, and the first that gives nothing up.
    //
    // The clip alone could not say a name. A silent channel plus the native
    // speaker shipped as silence, because the service that would have spoken
    // does not reliably run. The clip *and* the speaker was audible and
    // played a bundled voice over the live one — two people saying the same
    // sentence at once.
    //
    // A tone has no words to collide with: it guarantees audibility the way
    // the clip did, and the voice that follows says what arrived.
    const chime = channels.filter((c) => c.id === CHIME_ANNOUNCE);
    expect(chime).toHaveLength(1);
    expect(chime[0]?.options.sound).toBe('announce_chime.wav');
    // Audible, and at the same importance as the clips. A chime nobody can
    // hear is the silent channel again under a different name.
    expect(chime[0]?.options.importance).toBe(4);
  });

  it('does not let the chime overrule Do Not Disturb', () => {
    // It is half a second and it is wordless, which makes it tempting. Do
    // Not Disturb is somebody saying they do not want to be interrupted, and
    // a feature that reads work messages out loud is the last one that
    // should argue.
    const chime = channels.find((c) => c.id === CHIME_ANNOUNCE);
    expect(chime?.options.bypassDnd).toBe(false);
  });

  it('keeps the chime out of the eighteen', () => {
    // A tone has no language and no category, which is exactly why there is
    // one of it. If it ever starts being named per language, the clips and
    // the chime have been conflated and the settings list doubles.
    expect(clips().map((c) => c.id)).not.toContain(CHIME_ANNOUNCE);
  });

  it('also creates one silent channel, for a phone that speaks', () => {
    // Created on every phone rather than only where an engine exists,
    // because the server picks the channel from the capability this device
    // last reported and the two can disagree for one push. A channel the
    // device has not created falls back to a silent default, which looks
    // like push being broken.
    const silent = channels.filter((c) => c.id === SILENT_ANNOUNCE);
    expect(silent).toHaveLength(1);
    expect(silent[0]!.options.sound).toBeNull();
  });

  it('puts them all in one group, so the settings list stays readable', () => {
    expect(groups).toHaveLength(1);
    for (const channel of channels) {
      expect(channel.options.groupId).toBe(groups[0]);
    }
  });

  it('names each one in its own language', () => {
    // Three sets of the same six categories are indistinguishable otherwise,
    // and a person looking for the one to turn off cannot find it.
    const meeting = channels.filter((c) => c.id.startsWith('announce_meeting_'));
    expect(meeting).toHaveLength(ANNOUNCEMENT_LANGUAGES.length);
    expect(new Set(meeting.map((c) => c.options.name)).size).toBe(meeting.length);
  });

  it('does not override Do Not Disturb', () => {
    // A feature that reads work messages out loud is the last one that
    // should decide somebody wanted interrupting after all.
    for (const channel of channels) {
      expect(channel.options.bypassDnd).toBe(false);
    }
  });
});

describe('the clip name both sides have to agree on', () => {
  it('is the channel id', () => {
    expect(clipName('meeting', 'te-IN')).toBe('announce_meeting_te_in');
  });

  it('lowercases and underscores the language tag', () => {
    // The server does `language.replace("-", "_").lower()`. A resource name
    // in `res/raw` cannot contain a hyphen or a capital, so this is forced
    // rather than chosen — and therefore has to match exactly.
    expect(clipName('urgent', 'HI-in')).toBe('announce_urgent_hi_in');
  });

  it('falls back to English for somebody with no language set', () => {
    // `preferred_language` has a default, but a null reaching here should
    // produce a channel that exists rather than `announce_task_`.
    expect(clipName('task', null)).toBe('announce_task_en_in');
    expect(clipName('task', undefined)).toBe('announce_task_en_in');
    expect(clipName('task', '')).toBe('announce_task_en_in');
  });

  it('is a legal Android resource name', () => {
    // Not pedantry: a name Android cannot turn into a `res/raw` identifier
    // silently has no sound, which is this bug again by another route.
    for (const id of EVERY_NAMEABLE) {
      expect(id).toMatch(/^[a-z][a-z0-9_]*$/);
    }
  });
});
