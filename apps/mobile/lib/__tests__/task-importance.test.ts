/**
 * The words on the importance picker.
 *
 * Tested because they are a promise about what the phone will do rather than
 * decoration. A picker offering three category names and no consequences
 * leaves somebody choosing between words.
 *
 * The promise changed. `medical` used to override quiet hours and this file
 * pinned the warning that said so; nothing overrides quiet hours now, so the
 * warning would have been a lie on a picker that has just become reachable
 * from every row. What is pinned instead is the reassurance, for the same
 * reason the warning was: it is the thing somebody wants to know before
 * choosing the most insistent setting.
 */
import {
  DEFAULT_IMPORTANCE,
  IMPORTANCE_EFFECTS,
  IMPORTANCE_LABELS,
  IMPORTANCES,
  importanceOf,
  wakesYouUp,
} from '../task-importance';

describe('importanceOf', () => {
  it('keeps the three it knows', () => {
    for (const known of IMPORTANCES) {
      expect(importanceOf(known)).toBe(known);
    }
  });

  it('falls back to the quiet one for anything else', () => {
    // A server one version ahead, or a model that invented a word. The quiet
    // default is the only safe direction: the alternative is a phone that
    // ignores quiet hours because of a typo.
    for (const junk of ['urgent', 'MEDICAL', '', null, undefined]) {
      expect(importanceOf(junk)).toBe(DEFAULT_IMPORTANCE);
    }
  });
});

describe('the copy', () => {
  it('has a label and an effect for every importance', () => {
    for (const importance of IMPORTANCES) {
      expect(IMPORTANCE_LABELS[importance]).toBeTruthy();
      expect(IMPORTANCE_EFFECTS[importance]).toBeTruthy();
    }
  });

  it('describes what each one does, not what it is called', () => {
    // The thing somebody is actually agreeing to is a frequency.
    expect(IMPORTANCE_EFFECTS.normal).toContain('15 minutes');
    expect(IMPORTANCE_EFFECTS.important).toContain('5 minutes');
  });

  it('says what medical does about quiet hours, which is respect them', () => {
    // Still mentions them, and now says the opposite thing. This assertion
    // used to read `toContain('quiet hours')` and passed either way — which
    // is how copy goes stale without a test noticing.
    expect(IMPORTANCE_EFFECTS.medical).toContain('waits for your quiet hours');
  });

  it('says nothing can wake you, because nothing can', () => {
    // `ignores_quiet_hours` returns false for every importance on the
    // server. A phone that warned about an alarm the server will not send
    // would be scaring people out of the setting they need.
    for (const importance of IMPORTANCES) {
      expect(wakesYouUp(importance)).toBe(false);
    }
  });
});
