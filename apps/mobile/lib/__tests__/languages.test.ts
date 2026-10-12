/**
 * Folding a language tag, and deciding two tags mean the same thing.
 *
 * Shared by both platforms, tested here because this is the only jest runner
 * in the repository.
 *
 * `sameLanguage` is the one that costs something when it is wrong, and it is
 * wrong invisibly in both directions. Say no when the answer is yes and a
 * reader is sent through a translation model to be handed back their own
 * words — paid for, slower, and very likely worse than what they wrote. Say
 * yes when the answer is no and a message stays in a language they cannot
 * read, with the app showing no sign that anything was meant to happen.
 *
 * The tags are not tidy, which is the whole reason this exists. The
 * recogniser reports "te"; a browser reports "en-US"; a profile holds
 * "te-IN". None of those is an unknown language.
 */

import {
  DEFAULT_LANGUAGE,
  LANGUAGES,
  languageLabel,
  normaliseLanguage,
  sameLanguage,
} from '@toktok/contracts';

describe('the languages on offer', () => {
  it('leads with the fallback', () => {
    // English is first because it is what an unresolvable tag becomes. A
    // picker that buried it would put the default at the bottom of the list.
    expect(LANGUAGES[0]!.tag).toBe(DEFAULT_LANGUAGE);
  });

  it('names each one in its own script', () => {
    // The label people actually read. "Telugu" is no use to somebody looking
    // for తెలుగు, and this control is precisely where they are looking.
    expect(LANGUAGES.map((language) => language.nativeName)).toEqual([
      'English',
      'हिन्दी',
      'తెలుగు',
    ]);
  });

  it('offers no duplicates', () => {
    expect(new Set(LANGUAGES.map((l) => l.tag)).size).toBe(LANGUAGES.length);
  });
});

describe('normaliseLanguage', () => {
  it('passes a known tag through', () => {
    expect(normaliseLanguage('te-IN')).toBe('te-IN');
  });

  it('folds the bare code the recogniser reports', () => {
    // Saarika answers with "te", not "te-IN". This is the fold that decides
    // whether a Telugu message to a Telugu reader is translated needlessly.
    expect(normaliseLanguage('te')).toBe('te-IN');
    expect(normaliseLanguage('hi')).toBe('hi-IN');
    expect(normaliseLanguage('en')).toBe('en-IN');
  });

  it('folds the regional English a browser reports', () => {
    expect(normaliseLanguage('en-US')).toBe('en-IN');
    expect(normaliseLanguage('en-GB')).toBe('en-IN');
  });

  it('ignores case and underscores', () => {
    // Android hands out "te_IN"; some APIs shout. Neither is a new language.
    expect(normaliseLanguage('TE-in')).toBe('te-IN');
    expect(normaliseLanguage('te_IN')).toBe('te-IN');
  });

  it('tries the primary subtag of something longer', () => {
    expect(normaliseLanguage('te-IN-Telu')).toBe('te-IN');
  });

  it('degrades to the default rather than throwing', () => {
    // An unrecognised language on an incoming message should show in English,
    // not break the thread it arrived in.
    expect(normaliseLanguage('kl-GL')).toBe(DEFAULT_LANGUAGE);
    expect(normaliseLanguage(null)).toBe(DEFAULT_LANGUAGE);
    expect(normaliseLanguage(undefined)).toBe(DEFAULT_LANGUAGE);
    expect(normaliseLanguage('')).toBe(DEFAULT_LANGUAGE);
    expect(normaliseLanguage('   ')).toBe(DEFAULT_LANGUAGE);
  });
});

describe('sameLanguage', () => {
  it('sees through the spellings of one language', () => {
    expect(sameLanguage('te', 'te-IN')).toBe(true);
    expect(sameLanguage('en-US', 'en-IN')).toBe(true);
    expect(sameLanguage('TE_in', 'te-IN')).toBe(true);
  });

  it('keeps two languages apart', () => {
    expect(sameLanguage('te-IN', 'hi-IN')).toBe(false);
    expect(sameLanguage('en-IN', 'te-IN')).toBe(false);
  });

  it('treats a missing tag as the default', () => {
    // A message with no declared language and a reader set to English are
    // the same language, so nothing is translated. That is correct: there is
    // nothing to translate *from*.
    expect(sameLanguage(null, 'en-IN')).toBe(true);
    expect(sameLanguage(null, 'te-IN')).toBe(false);
  });
});

describe('languageLabel', () => {
  it('labels in the language itself', () => {
    expect(languageLabel('te-IN')).toBe('తెలుగు');
    expect(languageLabel('hi')).toBe('हिन्दी');
  });

  it('labels something unknown as the default rather than blank', () => {
    expect(languageLabel('kl-GL')).toBe('English');
  });
});
