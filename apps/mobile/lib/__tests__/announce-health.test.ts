/**
 * Why an announcement that is switched on is still not heard.
 *
 * The chain from "on" to "audible" is long and every link in it fails
 * silently: permission, the channel's existence, the channel's importance,
 * the channel's sound, and — outside anything the app can read — the
 * notification stream's volume. A device log settled one real case:
 *
 *     STREAM_NOTIFICATION   Muted: true   streamVolume: 0 / 15
 *     STREAM_ALARM          Muted: false  streamVolume: 11 / 15
 *
 * Everything in the app was correct. The phone's notification volume was
 * off, and the app had no way to say so.
 *
 * These pin two things: that each detectable fault is reported, and — more
 * easily lost — that nothing is invented when the check could not run or
 * when the person has simply turned the feature off.
 */

import { readFileSync } from 'node:fs';

import {
  HIGH_IMPORTANCE,
  announceProblemMessage,
  announceProblems,
  VOLUME_CAVEAT,
} from '../announce-health';

const HEALTHY = { importance: HIGH_IMPORTANCE, sound: 'custom' };

describe('when nothing is wrong', () => {
  it('says nothing', () => {
    expect(announceProblems(true, true, HEALTHY)).toEqual([]);
  });
});

describe('when the feature is off', () => {
  it.each([
    ['no permission', false, HEALTHY],
    ['no channel', true, null],
    ['a silenced channel', true, { importance: 2, sound: null }],
  ])('stays quiet about %s', (_label, permitted, channel) => {
    // Somebody who turned announcements off does not need telling that the
    // feature they turned off would not work. That is nagging, and it is
    // what makes people stop reading warnings that matter.
    expect(announceProblems(false, permitted as boolean, channel)).toEqual([]);
  });
});

describe('when notifications are refused', () => {
  it('says so and says nothing else', () => {
    // One cause, one message. With notifications off there is no channel to
    // inspect, and reporting three faults that are all the same fault reads
    // as noise.
    expect(announceProblems(true, false, null)).toEqual(['notifications-off']);
    expect(announceProblems(true, false, HEALTHY)).toEqual(['notifications-off']);
  });

  it('points at the place that can fix it', () => {
    expect(announceProblemMessage('notifications-off')).toContain('Settings');
  });
});

describe('when the build has no channel', () => {
  it('is reported', () => {
    expect(announceProblems(true, true, null)).toEqual(['channel-missing']);
    expect(announceProblems(true, true, { importance: null, sound: null })).toEqual([
      'channel-missing',
    ]);
  });

  it('does not send anybody to Settings', () => {
    // There is no setting to change: the channel is created by the app, so
    // a build without one needs a newer build. Sending somebody to look for
    // a switch that cannot exist is the mistake the microphone message
    // already taught us not to repeat.
    const message = announceProblemMessage('channel-missing');
    expect(message).not.toContain('Settings');
    expect(message).toContain('latest version');
  });
});

describe('when the channel has been turned down', () => {
  it('notices a lowered importance', () => {
    // Android only ever lowers a channel on the person's instruction, so
    // this is their own decision being reported back rather than a fault.
    expect(announceProblems(true, true, { importance: 4, sound: 'custom' })).toEqual([
      'channel-silenced',
    ]);
  });

  it('notices a removed sound at full importance', () => {
    // Same silence, different switch, and worth its own detection because
    // the channel still looks healthy by importance alone.
    expect(announceProblems(true, true, { importance: HIGH_IMPORTANCE, sound: null })).toEqual([
      'channel-silenced',
    ]);
  });

  it('reports it once, not twice', () => {
    // A channel that is both lowered and muted is one problem with one fix.
    expect(announceProblems(true, true, { importance: 2, sound: null })).toEqual([
      'channel-silenced',
    ]);
  });

  it('names the setting rather than the mechanism', () => {
    const message = announceProblemMessage('channel-silenced');
    expect(message).toContain('Spoken announcements');
    expect(message).not.toMatch(/channel|importance/i);
  });
});

describe('the volume caveat', () => {
  it('does not claim to have detected anything', () => {
    // The notification stream's volume needs `AudioManager.getStreamVolume`,
    // which is native and has no Expo binding. An app that asserts a fact it
    // cannot check is worse than one that says what to look at.
    expect(VOLUME_CAVEAT).not.toMatch(/\bis off\b|\bis muted\b|turned down/i);
    expect(VOLUME_CAVEAT).toMatch(/will only hear/i);
  });

  it('says which volume, because there are three', () => {
    // The commonest shape of this failure is a phone that is loud for media
    // and alarms and silent for notifications. "Turn up the volume" is
    // useless advice to somebody whose phone is already loud.
    expect(VOLUME_CAVEAT).toMatch(/notification/i);
    expect(VOLUME_CAVEAT).toMatch(/alarm/i);
  });
});

describe('every problem has something to say', () => {
  it.each(['notifications-off', 'channel-missing', 'channel-silenced'] as const)(
    '%s has its own sentence',
    (problem) => {
      expect(announceProblemMessage(problem).length).toBeGreaterThan(20);
    },
  );

  it('gives no two problems the same sentence', () => {
    const said = (['notifications-off', 'channel-missing', 'channel-silenced'] as const).map(
      announceProblemMessage,
    );
    expect(new Set(said).size).toBe(said.length);
  });
});

describe('the importance value this compares against', () => {
  it('is the one expo actually reports', () => {
    /**
     * Expo does not pass Android's importance through. The native serializer
     * converts it — `NotificationImportance.fromNativeValue(...).getEnumValue()`
     * — onto its own enum, where HIGH is 6 and Android's own HIGH is 4. The
     * device dump for a healthy channel reads `mImportance=4`; the same
     * channel read from JavaScript reads 6.
     *
     * Hardcoding the wrong one of those does not fail loudly. It shows
     * "announcements are silenced" to every person whose setup is perfect,
     * which is worse than showing nothing: a warning that cries wolf is how
     * the real one gets ignored. So this reads the number out of expo's own
     * type declaration rather than trusting the constant.
     */
    const declaration = readFileSync(
      require.resolve(
        'expo-notifications/build/NotificationChannelManager.types.d.ts',
      ),
      'utf8',
    );
    const block = /enum AndroidImportance \{([\s\S]*?)\}/.exec(declaration);
    expect(block).not.toBeNull();
    const high = /HIGH = (\d+)/.exec(block![1]!);
    expect(high).not.toBeNull();
    expect(Number(high![1])).toBe(HIGH_IMPORTANCE);
  });
});
