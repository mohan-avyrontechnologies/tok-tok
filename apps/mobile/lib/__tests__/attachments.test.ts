/**
 * The media rules, checked against the server's.
 *
 * These matter more than most client-side validation. The expensive failure is
 * not a wrong error message — it is uploading tens of megabytes over somebody's
 * data plan and *then* being told no, when the answer was knowable before the
 * first byte left the phone.
 *
 * The limits and type tables are copied from `modules/media/rules.py`. When the
 * server's change, these are what fail.
 */

import {
  MAX_BYTES,
  PICKABLE_DOCUMENT_TYPES,
  MAX_VOICE_DURATION_MS,
  MAX_WAVEFORM_PEAKS,
  attachmentProblem,
  bucketPeaks,
  formatBytes,
  kindFor,
  messageTypeFor,
  normaliseMime,
  peakFromMetering,
} from '../attachments';

describe('normaliseMime', () => {
  it('drops parameters, as the server does', () => {
    expect(normaliseMime('image/jpeg; charset=utf-8')).toBe('image/jpeg');
  });

  it('lower-cases', () => {
    // Android content providers hand back upper-case types often enough.
    expect(normaliseMime('IMAGE/JPEG')).toBe('image/jpeg');
  });

  it('trims', () => {
    expect(normaliseMime('  application/pdf  ')).toBe('application/pdf');
  });

  it.each([null, undefined, ''])('survives %s', (value) => {
    expect(normaliseMime(value)).toBe('');
  });
});

describe('kindFor', () => {
  it.each([
    ['image/jpeg', 'image'],
    ['image/png', 'image'],
    ['image/webp', 'image'],
    ['image/gif', 'image'],
    ['audio/mp4', 'audio'],
    ['audio/webm', 'audio'],
    ['audio/wav', 'audio'],
    ['application/pdf', 'document'],
    ['text/plain', 'document'],
    ['text/csv', 'document'],
    ['application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'document'],
  ] as const)('%s is %s', (mime, kind) => {
    expect(kindFor(mime)).toBe(kind);
  });

  it('accepts audio/mp4, which is what this phone records', () => {
    // Not `audio/m4a`: the extension suggests it and the allowlist has no such
    // type. `voice.ts` learned this the hard way.
    expect(kindFor('audio/mp4')).toBe('audio');
    expect(kindFor('audio/m4a')).toBeNull();
  });

  it.each([
    'video/mp4',
    'application/zip',
    'application/x-msdownload',
    'image/svg+xml',
    'text/html',
  ])('refuses %s, because the server allowlists rather than blocklists', (mime) => {
    expect(kindFor(mime)).toBeNull();
  });

  it('refuses nothing at all', () => {
    expect(kindFor(null)).toBeNull();
    expect(kindFor('')).toBeNull();
  });
});

describe('attachmentProblem', () => {
  it('accepts an ordinary photo', () => {
    expect(attachmentProblem('image/jpeg', 2 * 1024 * 1024)).toBeNull();
  });

  it('refuses a type Tok-Tok does not send', () => {
    expect(attachmentProblem('video/mp4', 1000)).toBe('Tok-Tok cannot send that kind of file.');
  });

  it('refuses an empty file', () => {
    expect(attachmentProblem('image/png', 0)).toBe('That file is empty.');
  });

  it.each([
    ['image', 'image/png'],
    ['audio', 'audio/mp4'],
    ['document', 'application/pdf'],
  ] as const)('refuses a %s one byte over its cap', (kind, mime) => {
    const problem = attachmentProblem(mime, MAX_BYTES[kind] + 1);
    expect(problem).toContain('too large');
  });

  it.each([
    ['image', 'image/png'],
    ['audio', 'audio/mp4'],
    ['document', 'application/pdf'],
  ] as const)('accepts a %s exactly at its cap', (kind, mime) => {
    // Off by one here refuses a file the server would take, which is the
    // silent kind of wrong.
    expect(attachmentProblem(mime, MAX_BYTES[kind])).toBeNull();
  });

  it('applies the right cap per kind, not one shared cap', () => {
    const fifteenMb = 15 * 1024 * 1024;
    // Over the image cap, under the audio and document ones.
    expect(attachmentProblem('image/png', fifteenMb)).toContain('too large');
    expect(attachmentProblem('audio/mp4', fifteenMb)).toBeNull();
    expect(attachmentProblem('application/pdf', fifteenMb)).toBeNull();
  });

  it('lets a file through when the picker gave no size', () => {
    // A provider-backed file can arrive without one. The server checks the real
    // size against the ticket, so refusing here would block a good file over a
    // missing number.
    expect(attachmentProblem('application/pdf', null)).toBeNull();
    expect(attachmentProblem('application/pdf', undefined)).toBeNull();
  });
});

describe('messageTypeFor', () => {
  it('sends a picture as an image', () => {
    expect(messageTypeFor('image', false)).toBe('image');
  });

  it('sends a recording as a voice message', () => {
    expect(messageTypeFor('audio', true)).toBe('voice');
  });

  it('sends a picked audio file as a file, not a voice note', () => {
    // It has no waveform anybody measured and no duration anybody recorded, so
    // a voice player would promise something it cannot show.
    expect(messageTypeFor('audio', false)).toBe('file');
  });

  it('sends a document as a file', () => {
    expect(messageTypeFor('document', false)).toBe('file');
  });
});

describe('peakFromMetering', () => {
  it('reads the loudest input as full', () => {
    expect(peakFromMetering(0)).toBe(1);
  });

  it('reads silence as nothing', () => {
    expect(peakFromMetering(-160)).toBe(0);
  });

  it('puts an ordinary speaking level in the middle', () => {
    // -30 dBFS is conversational. Half-height bars are the point of the 60 dB
    // window: the full -160 range would leave speech as a flat line.
    expect(peakFromMetering(-30)).toBeCloseTo(0.5, 5);
  });

  it('clamps anything below the window to zero', () => {
    expect(peakFromMetering(-90)).toBe(0);
  });

  it('clamps a positive reading to one', () => {
    expect(peakFromMetering(6)).toBe(1);
  });

  it('treats a missing reading as silence', () => {
    // This is what an un-metered recorder gives, and it is why the recorder has
    // to be built with `isMeteringEnabled` — without it every peak is 0 and the
    // waveform is a flat line.
    expect(peakFromMetering(undefined)).toBe(0);
  });
});

describe('bucketPeaks', () => {
  it('leaves a short run alone', () => {
    expect(bucketPeaks([0.1, 0.2, 0.3], 10)).toEqual([0.1, 0.2, 0.3]);
  });

  it('copies rather than returning the same array', () => {
    const original = [0.1, 0.2];
    expect(bucketPeaks(original, 10)).not.toBe(original);
  });

  it('averages down to the target length', () => {
    expect(bucketPeaks([0, 1, 0, 1], 2)).toEqual([0.5, 0.5]);
  });

  it('never exceeds the server’s cap by default', () => {
    const long = Array.from({ length: 5000 }, (_, i) => (i % 10) / 10);
    expect(bucketPeaks(long)).toHaveLength(MAX_WAVEFORM_PEAKS);
  });

  it('keeps a loud moment visible instead of sampling past it', () => {
    // Averaging is the reason: picking every nth reading could land entirely in
    // the quiet part and lose the shout.
    const values = [0, 0, 0, 0, 0, 0, 0, 1];
    const [first, second] = bucketPeaks(values, 2);
    expect(first).toBe(0);
    expect(second).toBeGreaterThan(0);
  });

  it('returns nothing for a target of zero', () => {
    expect(bucketPeaks([0.5, 0.5], 0)).toEqual([]);
  });

  it('handles a target of one', () => {
    expect(bucketPeaks([0, 1], 1)).toEqual([0.5]);
  });
});

describe('formatBytes', () => {
  it.each([
    [512, '512 B'],
    [2048, '2 KB'],
    [1536 * 1024, '1.5 MB'],
  ] as const)('%s → %s', (bytes, shown) => {
    expect(formatBytes(bytes)).toBe(shown);
  });
});

describe('limits agree with the server', () => {
  it('caps a voice note at ten minutes', () => {
    // `VoiceNoteInput.duration_ms` has this as its maximum, so a longer
    // recording is refused outright rather than truncated.
    expect(MAX_VOICE_DURATION_MS).toBe(600_000);
  });

  it('caps the waveform at 512 peaks', () => {
    expect(MAX_WAVEFORM_PEAKS).toBe(512);
  });
});


describe('the legacy Office formats are not offered', () => {
  /**
   * They were, and nothing could read them.
   *
   * `.doc`, `.xls` and `.ppt` are OLE compound files. They sat on both
   * allowlists while `extract_text` handled PDF and text only, so one could be
   * attached, delivered and rendered — and then neither the thread nor the
   * Documents section could say a word about what was in it. They are refused
   * by name now, with an instruction to re-save, and removed from here so a
   * picker cannot offer a file the server will reject a moment later.
   */
  it.each([
    ['doc', 'application/msword'],
    ['xls', 'application/vnd.ms-excel'],
    ['ppt', 'application/vnd.ms-powerpoint'],
  ])('refuses a .%s', (_suffix, mime) => {
    expect(kindFor(mime)).toBeNull();
    expect(attachmentProblem(mime, 1000)).toBe('Tok-Tok cannot send that kind of file.');
  });

  it.each([
    ['docx', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'],
    ['xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'],
    ['pptx', 'application/vnd.openxmlformats-officedocument.presentationml.presentation'],
    ['csv', 'text/csv'],
  ])('still accepts a .%s', (_suffix, mime) => {
    expect(kindFor(mime)).toBe('document');
    expect(attachmentProblem(mime, 1000)).toBeNull();
  });

  it('offers exactly the document types the server reads', () => {
    // The two lists are copies of each other, and this is what notices when
    // one of them moves.
    expect([...PICKABLE_DOCUMENT_TYPES].sort()).toEqual(
      [
        'application/pdf',
        'application/vnd.openxmlformats-officedocument.presentationml.presentation',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'text/csv',
        'text/markdown',
        'text/plain',
      ].sort(),
    );
  });
});
