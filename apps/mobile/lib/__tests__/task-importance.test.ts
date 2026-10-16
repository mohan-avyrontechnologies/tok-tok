/**
 * The words on the importance picker.
 *
 * Tested because they are the safety mechanism rather than decoration.
 * `medical` is reminded every five minutes and overrides quiet hours, so a
 * picker that offers three category names without saying what they do leaves
 * a person agreeing to a 3 a.m. alarm about a slide deck.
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

  it('says out loud that medical overrides quiet hours', () => {
    // The one consequence somebody would be angry to discover at 3 a.m.
    expect(IMPORTANCE_EFFECTS.medical).toContain('quiet hours');
  });

  it('flags only medical as the one that can wake you', () => {
    expect(wakesYouUp('medical')).toBe(true);
    expect(wakesYouUp('important')).toBe(false);
    expect(wakesYouUp('normal')).toBe(false);
  });
});
