/**
 * Path A's judgement: which file is this call's recording, and when must the
 * import refuse to happen at all.
 *
 * The two costly mistakes point opposite ways. Importing the wrong file puts
 * somebody else's call under this call's name; refusing too eagerly makes
 * the feature look broken on exactly the phones it exists for. These tests
 * pin both edges, plus the one that is a promise rather than a feature: a
 * never-record number is never even looked for.
 */
import type { CandidateFile, EndedCall } from '../call-import-match';
import { filenameAffinity, matchRecordingToCall } from '../call-import-match';
import { normaliseNumber, numbersMatch, isOptedOut } from '../phone';

jest.mock('call-capture', () => ({
  getCallAwareness: jest.fn(),
  probeMicDuringCall: jest.fn(),
}));

import {
  mimeTypeFor,
  oemFolderHint,
  runCallImport,
  MIN_CALL_MS,
  POLL_DELAYS_MS,
  type ImportEffects,
} from '../call-import';

const CALL: EndedCall & { durationMs: number } = {
  startedAt: 1_000_000,
  endedAt: 1_300_000, // five minutes
  durationMs: 300_000,
  number: '+919876543210',
  name: 'Hari',
};

function file(overrides: Partial<CandidateFile>): CandidateFile {
  return {
    uri: 'content://x/doc/1',
    name: 'Call recording 251030.m4a',
    modifiedAt: CALL.endedAt + 2_000,
    sizeBytes: 500_000,
    ...overrides,
  };
}

// ---------------------------------------------------------------- the twin

describe('the phone-number twin mirrors the server suite case for case', () => {
  // Same cases as services/api/tests/test_phone_numbers.py, so a drift
  // between the two implementations of one rule fails in CI, not on a call.
  it('three spellings of one caller', () => {
    expect(numbersMatch('+919876543210', '09876543210')).toBe(true);
    expect(numbersMatch('+91 98765 43210', '9876543210')).toBe(true);
  });
  it('short suffixes do not collide', () => {
    expect(numbersMatch('4321098', '999 432 1098')).toBe(false);
  });
  it('short numbers match only exactly', () => {
    expect(numbersMatch('1909', '1909')).toBe(true);
    expect(numbersMatch('1909', '1908')).toBe(false);
  });
  it('empty matches nothing, including empty', () => {
    expect(numbersMatch('', '')).toBe(false);
    expect(isOptedOut('', [{ number: '' }])).toBe(false);
  });
  it('normalises the same way', () => {
    expect(normaliseNumber('+91 98765-43210')).toBe('+919876543210');
    expect(normaliseNumber('(040) 2345.6789')).toBe('04023456789');
  });
});

// -------------------------------------------------------------- the matcher

describe('matching a file to the call', () => {
  it('takes the file inside the window', () => {
    const outside = file({ name: 'yesterday.m4a', modifiedAt: CALL.startedAt - 3_600_000 });
    const inside = file({ name: 'now.m4a' });
    expect(matchRecordingToCall([outside, inside], CALL)?.name).toBe('now.m4a');
  });

  it('refuses everything outside the window, however well named', () => {
    // The filename names the exact number — and the mtime says last week.
    // A filename is firmware fashion; the window is the hard filter.
    const stale = file({
      name: 'Call@+919876543210_20261023.m4a',
      modifiedAt: CALL.startedAt - 7 * 24 * 3_600_000,
    });
    expect(matchRecordingToCall([stale], CALL)).toBeNull();
  });

  it('prefers the file naming the number over the one naming the contact', () => {
    const byName = file({ name: 'Call recording Hari_251030.m4a', modifiedAt: CALL.endedAt + 9_000 });
    const byNumber = file({ name: 'Call@9876543210_251030.m4a', modifiedAt: CALL.endedAt + 1_000 });
    // The number file is OLDER — affinity outranks recency.
    expect(matchRecordingToCall([byName, byNumber], CALL)?.name).toContain('9876543210');
  });

  it('breaks rank ties by newest', () => {
    const early = file({ name: 'a.m4a', modifiedAt: CALL.endedAt + 1_000 });
    const late = file({ name: 'b.m4a', modifiedAt: CALL.endedAt + 5_000 });
    expect(matchRecordingToCall([early, late], CALL)?.name).toBe('b.m4a');
  });

  it('ignores empty files — a recorder that crashed left one', () => {
    expect(matchRecordingToCall([file({ sizeBytes: 0 })], CALL)).toBeNull();
  });

  it('affinity: number beats name beats nothing', () => {
    expect(filenameAffinity('Call@09876543210.m4a', CALL)).toBe(2);
    expect(filenameAffinity('Call recording hari_x.m4a', CALL)).toBe(1);
    expect(filenameAffinity('Call recording 251030.m4a', CALL)).toBe(0);
  });
});

// ---------------------------------------------------------- the orchestrator

function effects(overrides: Partial<ImportEffects>): ImportEffects & {
  imported: Array<{ title: string; counterpartyText: string | null }>;
} {
  const imported: Array<{ title: string; counterpartyText: string | null }> = [];
  return {
    imported,
    listFolder: async () => [file({})],
    importFile: async (args) => {
      imported.push({ title: args.title, counterpartyText: args.counterpartyText });
      return true;
    },
    optouts: async () => [],
    sleep: async () => {},
    ...overrides,
  };
}

describe('the import run', () => {
  it('imports the matched file with the contact in the title', async () => {
    const fx = effects({});
    const outcome = await runCallImport(CALL, fx);
    expect(outcome.kind).toBe('imported');
    expect(fx.imported[0].title).toBe('Call with Hari');
    expect(fx.imported[0].counterpartyText).toBe('Hari');
  });

  it('never even lists the folder for a never-record number', async () => {
    const listFolder = jest.fn();
    const fx = effects({
      listFolder,
      optouts: async () => [{ number: '09876543210' }], // different spelling
    });
    const outcome = await runCallImport(CALL, fx);
    expect(outcome).toEqual({ kind: 'skipped', reason: 'never_record' });
    expect(listFolder).not.toHaveBeenCalled();
  });

  it('keeps polling through the schedule until the file appears', async () => {
    let polls = 0;
    const fx = effects({
      listFolder: async () => {
        polls += 1;
        return polls < 3 ? [] : [file({})];
      },
    });
    const outcome = await runCallImport(CALL, fx);
    expect(outcome.kind).toBe('imported');
    expect(polls).toBe(3);
  });

  it('gives up visibly when nothing ever appears', async () => {
    const fx = effects({ listFolder: async () => [] });
    expect(await runCallImport(CALL, fx)).toEqual({ kind: 'no_file_found' });
  });

  it('reports a missing grant as its own reason, not as a missing file', async () => {
    const fx = effects({ listFolder: async () => null });
    expect(await runCallImport(CALL, fx)).toEqual({ kind: 'skipped', reason: 'no_grant' });
  });

  it('skips pocket dials', async () => {
    const fx = effects({});
    const outcome = await runCallImport({ ...CALL, durationMs: MIN_CALL_MS - 1 }, fx);
    expect(outcome).toEqual({ kind: 'skipped', reason: 'too_short' });
  });

  it('polls exactly the published schedule', () => {
    expect(POLL_DELAYS_MS).toEqual([0, 15_000, 45_000, 120_000]);
  });
});

// ------------------------------------------------------------------ plumbing

describe('containers and folders', () => {
  it('maps the common OEM extensions and defaults to mp4', () => {
    expect(mimeTypeFor('x.m4a')).toBe('audio/mp4');
    expect(mimeTypeFor('x.AMR')).toBe('audio/amr');
    expect(mimeTypeFor('x.mp3')).toBe('audio/mpeg');
    expect(mimeTypeFor('x.unknown')).toBe('audio/mp4');
  });

  it('hints the picker per brand and stays quiet for strangers', () => {
    expect(oemFolderHint('samsung')).toContain('Recordings%2FCall');
    expect(oemFolderHint('Xiaomi')).toContain('call_rec');
    expect(oemFolderHint('oneplus')).toContain('Call%20Recordings');
    expect(oemFolderHint('motorola')).toBeNull();
    expect(oemFolderHint(null)).toBeNull();
  });
});
