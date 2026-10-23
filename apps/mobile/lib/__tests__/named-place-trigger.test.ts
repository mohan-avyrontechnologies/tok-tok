/**
 * A place trigger when the task named a place of its own.
 *
 * Reported: "Meet friend near High-Tech City on the way to the office" was
 * set to "When I am near **Home**". Home was the only saved place, and the
 * picker treated "one place is not a choice" as licence to select it — so a
 * task that said exactly where it belonged was attached somewhere else, and
 * the row then stated that confidently.
 *
 * That shortcut was correct while every place was one somebody had saved: with
 * only Home saved and nothing named, Home is what they meant. It stopped
 * being correct the moment a task could carry a place of its own, and the
 * failure is the worst shape available — a reminder pointed at the wrong door,
 * looking exactly like a working feature.
 */
import { canOffer, needsPlace, readyToConfirm } from '../task-triggers';

describe('offering a place trigger', () => {
  it('is possible with nothing saved, when the task named a place', () => {
    // Without this a task saying "near High-Tech City" could not be given a
    // place trigger at all on a phone with nothing saved yet — which is most
    // phones, and exactly the case named places exist for.
    expect(canOffer('arrive', { placeCount: 0, hasDeadline: false, namedPlace: true })).toBe(true);
    expect(canOffer('leave', { placeCount: 0, hasDeadline: false, namedPlace: true })).toBe(true);
  });

  it('is still impossible with nothing saved and nothing named', () => {
    // A choice that leads nowhere. The fix is on a different screen, and the
    // row says so rather than offering a button that cannot work.
    expect(canOffer('arrive', { placeCount: 0, hasDeadline: false })).toBe(false);
    expect(canOffer('arrive', { placeCount: 0, hasDeadline: false, namedPlace: false })).toBe(
      false,
    );
  });

  it('is possible with a saved place and no name, as before', () => {
    expect(canOffer('arrive', { placeCount: 1, hasDeadline: false })).toBe(true);
  });

  it('leaves the non-place triggers alone', () => {
    // `time` still needs a deadline and `none` still needs nothing. A named
    // place is not a reason to offer a time trigger.
    expect(canOffer('time', { placeCount: 0, hasDeadline: false, namedPlace: true })).toBe(false);
    expect(canOffer('time', { placeCount: 0, hasDeadline: true, namedPlace: true })).toBe(true);
    expect(canOffer('none', { placeCount: 0, hasDeadline: false })).toBe(true);
  });
});

describe('what still has to be true before sending', () => {
  it('a place trigger needs a chosen place, named or not', () => {
    // The guard that makes the picker's new behaviour safe: declining to
    // auto-select means `place_id` stays null until somebody picks, and this
    // is what stops that null being sent.
    expect(readyToConfirm('arrive', { placeId: null, hasDeadline: false })).toBe(false);
    expect(readyToConfirm('arrive', { placeId: 'plc_1', hasDeadline: false })).toBe(true);
  });

  it('agrees with needsPlace about which triggers are involved', () => {
    expect(needsPlace('arrive')).toBe(true);
    expect(needsPlace('leave')).toBe(true);
    expect(needsPlace('time')).toBe(false);
    expect(needsPlace('none')).toBe(false);
  });
});
