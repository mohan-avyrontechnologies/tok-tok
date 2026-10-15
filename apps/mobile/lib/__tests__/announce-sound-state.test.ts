/**
 * Turning four system readings into a sentence.
 *
 * These exist because of a report of complete silence that the app could not
 * explain. Every check it *could* make came back clean — the switch was on,
 * the channel existed at the right importance, the clip was bundled — and a
 * device log eventually showed the notification stream at 0 of 15. The app
 * had nothing to apologise for and no way to say so.
 *
 * The case worth protecting is the last one: an unreadable value must make
 * no claim at all. A screen that says "your volume is off" about a volume it
 * never read is worse than one that says nothing.
 */
import { soundProblems } from '../announce-health';

const fine = { notificationVolume: 7, ringerMode: 2, interruptionFilter: 1 };

describe('soundProblems', () => {
  it('finds nothing wrong with a phone that will make a sound', () => {
    expect(soundProblems(fine)).toEqual([]);
  });

  it('names the notification volume, which is the one nobody checks', () => {
    expect(soundProblems({ ...fine, notificationVolume: 0 })).toEqual(['volume-zero']);
  });

  it('treats vibrate as its own problem, separate from the volume', () => {
    // A phone on vibrate reports its notification volume unchanged and plays
    // none of it. Two switches, one outcome, different fixes.
    expect(soundProblems({ ...fine, ringerMode: 1 })).toEqual(['ringer-quiet']);
    expect(soundProblems({ ...fine, ringerMode: 0 })).toEqual(['ringer-quiet']);
  });

  it('names Do Not Disturb in any of its strengths', () => {
    for (const filter of [2, 3, 4]) {
      expect(soundProblems({ ...fine, interruptionFilter: filter })).toEqual(['dnd-on']);
    }
  });

  it('reports every reason at once, volume first', () => {
    expect(
      soundProblems({ notificationVolume: 0, ringerMode: 0, interruptionFilter: 3 }),
    ).toEqual(['volume-zero', 'ringer-quiet', 'dnd-on']);
  });

  it('claims nothing when the readings are unavailable', () => {
    // No module, or a build of it without this function. "Unknown" must not
    // become "fine" and must not become "broken".
    expect(soundProblems(null)).toEqual([]);
  });

  it('claims nothing about a value the platform declined to answer', () => {
    expect(
      soundProblems({ notificationVolume: -1, ringerMode: -1, interruptionFilter: -1 }),
    ).toEqual([]);
  });
});
