/**
 * What the delete confirmation says.
 *
 * The one piece of this feature with a consequence that the word on the
 * button does not imply: forgetting a place does not delete the reminders
 * waiting at it, it takes away the door they were waiting at. Those tasks
 * stay on the list and go quiet, which is a thing somebody would want to
 * know before tapping rather than after wondering why a reminder stopped.
 */
import { forgetWarning, PLACE_KINDS } from '../places';

const place = (task_count: number) => ({
  id: 'p1',
  label: 'Home',
  kind: 'home',
  latitude: 17.385,
  longitude: 78.4867,
  radius_m: 150,
  created_at: '2026-10-16T10:00:00Z',
  task_count,
});

describe('forgetWarning', () => {
  it('says nothing when nothing is waiting there', () => {
    // No warning before there is anything to warn about. A caution shown
    // every time is a caution nobody reads.
    expect(forgetWarning(place(0))).toBeNull();
  });

  it('conjugates the singular, rather than concatenating it', () => {
    // The first version of this read "1 reminder fire here", because a count
    // and a fixed verb do not make a sentence. This test asserted the broken
    // string and passed, which is worth remembering about tests written from
    // the implementation.
    const warning = forgetWarning(place(1)) ?? '';
    expect(warning).toContain('1 reminder fires here');
    expect(warning).toContain('It will stay');
  });

  it('conjugates the plural too', () => {
    const warning = forgetWarning(place(3)) ?? '';
    expect(warning).toContain('3 reminders fire here');
    expect(warning).toContain('They will stay');
  });

  it('says what actually happens to them', () => {
    // Not "they will be deleted", because they will not be.
    const warning = forgetWarning(place(2)) ?? '';
    expect(warning).toContain('stay on your list');
    expect(warning).toContain('stop reminding you');
  });

  it('treats a missing count as nothing to warn about', () => {
    // A server one version behind sends no count. Warning about an unknown
    // number would mean inventing one.
    expect(forgetWarning({ ...place(0), task_count: undefined } as never)).toBeNull();
  });
});

describe('PLACE_KINDS', () => {
  it('offers home and office as one tap each, and a third for the rest', () => {
    expect(PLACE_KINDS.map((k) => k.kind)).toEqual(['home', 'office', 'custom']);
  });
});
