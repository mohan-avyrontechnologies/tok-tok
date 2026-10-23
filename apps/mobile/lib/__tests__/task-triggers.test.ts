/**
 * What the confirm card may offer, and what it may send.
 *
 * The rule — a place trigger needs a place, a time trigger needs a time — is
 * checked in three places for three different reasons: here to decide what to
 * show, on the server to answer with a sentence, and in the table so no path
 * at all can store a fence that cannot fire. These are the first of the
 * three, and the ones a person actually experiences.
 */
import {
  canOffer,
  needsPlace,
  readyToConfirm,
  triggerLabel,
  triggerOf,
  TRIGGERS,
} from '../task-triggers';

describe('triggerOf', () => {
  it('keeps the four it knows', () => {
    for (const known of TRIGGERS) expect(triggerOf(known)).toBe(known);
  });

  it('falls back to no reminder for anything else', () => {
    // A server one version ahead, or a model that invented a word. Silence is
    // the only safe default: firing on the wrong edge is a reminder to bring
    // the tiffin delivered on the way *out* of the house.
    for (const junk of ['onArrival', 'ARRIVE', '', null, undefined]) {
      expect(triggerOf(junk)).toBe('none');
    }
  });
});

describe('what is offered', () => {
  it('hides place triggers when nothing has been saved', () => {
    // A choice that leads nowhere, whose fix is on another screen.
    const none = { placeCount: 0, hasDeadline: true };
    expect(canOffer('arrive', none)).toBe(false);
    expect(canOffer('leave', none)).toBe(false);
  });

  it('offers place triggers once there is somewhere to point', () => {
    const one = { placeCount: 1, hasDeadline: false };
    expect(canOffer('arrive', one)).toBe(true);
    expect(canOffer('leave', one)).toBe(true);
  });

  it('hides the time trigger when nobody said a time', () => {
    // The extraction only sets a deadline when one was actually spoken.
    // Offering "at the time it is due" with no time would mean inventing the
    // deadline as well as the trigger.
    expect(canOffer('time', { placeCount: 2, hasDeadline: false })).toBe(false);
    expect(canOffer('time', { placeCount: 0, hasDeadline: true })).toBe(true);
  });

  it('always offers no reminder', () => {
    // Most tasks are a line in a list and want no notification at all.
    expect(canOffer('none', { placeCount: 0, hasDeadline: false })).toBe(true);
  });
});

describe('what may be sent', () => {
  it('refuses a place trigger with no place chosen', () => {
    expect(readyToConfirm('arrive', { placeId: null, hasDeadline: true })).toBe(false);
    expect(readyToConfirm('arrive', { placeId: 'p1', hasDeadline: false })).toBe(true);
  });

  it('refuses a time trigger with no deadline', () => {
    expect(readyToConfirm('time', { placeId: null, hasDeadline: false })).toBe(false);
    expect(readyToConfirm('time', { placeId: null, hasDeadline: true })).toBe(true);
  });

  it('lets an untriggered task through with nothing attached', () => {
    expect(readyToConfirm('none', { placeId: null, hasDeadline: false })).toBe(true);
  });
});

describe('the words on the card', () => {
  it('names the place, so the choice is checkable at a glance', () => {
    // "When I arrive" is not checkable by somebody with a home and an office.
    expect(triggerLabel('arrive', 'Home')).toBe('When I am near Home');
    expect(triggerLabel('leave', 'Office')).toBe('When I leave Office');
  });

  it('never promises to be punctual about arriving', () => {
    // This said "When I reach Home", and that is a promise the app is in no
    // position to keep: Android's geofencing delivered the same crossing
    // twice 52 seconds apart on the test device, and a fence around a
    // neighbourhood — which is what a geocoded place gets — is 800 m wide.
    // "Near" survives both. "Reach" is wrong by time and by distance.
    //
    // The server says the same thing in `core/named_places.py::NEAR_WORDING`
    // and these two have to agree, because the confirmation card quotes the
    // server's phrasing and the row quotes this one.
    const arriving = triggerLabel('arrive', 'Manikonda');

    expect(arriving).toContain('near');
    for (const promise of ['reach', 'as I pass', 'the moment']) {
      expect(arriving).not.toContain(promise);
    }
  });

  it('still says something useful before a place is chosen', () => {
    // And still does not promise arrival. "When I arrive" was the old
    // placeless wording and carries the same implication as "reach".
    expect(triggerLabel('arrive', null)).toBe('When I get there');
  });

  it('has a word for every trigger', () => {
    for (const trigger of TRIGGERS) {
      expect(triggerLabel(trigger, 'Home').length).toBeGreaterThan(0);
    }
  });

  it('agrees with needsPlace about which ones take a place', () => {
    expect(needsPlace('arrive')).toBe(true);
    expect(needsPlace('leave')).toBe(true);
    expect(needsPlace('time')).toBe(false);
    expect(needsPlace('none')).toBe(false);
  });
});
