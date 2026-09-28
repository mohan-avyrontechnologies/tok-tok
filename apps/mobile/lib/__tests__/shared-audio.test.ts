/**
 * What arrives from a share sheet, and what to do about it.
 *
 * The cases here are the ones a real Android phone actually produces. The
 * AMR ones are not hypothetical — several OEM dialers save call recordings in
 * it, and it is the one format where the recording is perfectly good and the
 * import still has to be refused, so the message matters more than the
 * refusal.
 */

import {
  IMPORTABLE_TYPES,
  MAX_IMPORT_BYTES,
  judgeSharedFile,
  resolveAudioType,
  titleFromFileName,
} from '../shared-audio';

const file = (over: Partial<Parameters<typeof judgeSharedFile>[0]> = {}) => ({
  path: 'file:///cache/Call recording Priya_251129_143512.m4a',
  mimeType: 'audio/mp4',
  fileName: 'Call recording Priya_251129_143512.m4a',
  size: 2_400_000,
  ...over,
});

describe('resolveAudioType', () => {
  it('takes a declared type the pipeline supports', () => {
    for (const type of IMPORTABLE_TYPES) {
      expect(resolveAudioType({ mimeType: type, fileName: 'x' })).toEqual({ type });
    }
  });

  it('names AMR rather than shrugging at it', () => {
    // The case that matters. Xiaomi and several others default to this.
    expect(resolveAudioType({ mimeType: 'audio/amr', fileName: 'call.amr' })).toEqual({
      unreadable: 'AMR',
    });
    expect(resolveAudioType({ mimeType: 'audio/amr-wb', fileName: 'call.awb' })).toEqual({
      unreadable: 'AMR',
    });
  });

  it('falls back to the extension when the provider says octet-stream', () => {
    // A file manager that will not commit to a type. Refusing a good .m4a over
    // that is refusing our own ignorance.
    expect(
      resolveAudioType({ mimeType: 'application/octet-stream', fileName: 'call.m4a' }),
    ).toEqual({ type: 'audio/mp4' });
    expect(resolveAudioType({ mimeType: null, fileName: 'call.MP3' })).toEqual({
      type: 'audio/mpeg',
    });
  });

  it('spots AMR by extension when the type is missing too', () => {
    expect(resolveAudioType({ mimeType: null, fileName: 'call.amr' })).toEqual({
      unreadable: 'AMR',
    });
  });

  it('does not let a filename override a real audio type', () => {
    // A file the system calls audio/mpeg is mp3 whatever somebody named it.
    expect(resolveAudioType({ mimeType: 'audio/mpeg', fileName: 'weird.amr' })).toEqual({
      type: 'audio/mpeg',
    });
  });

  it('rescues a supported file hiding behind an exotic audio type', () => {
    // Some providers report vendor types for ordinary files.
    expect(
      resolveAudioType({ mimeType: 'audio/x-m4a', fileName: 'Call recording.m4a' }),
    ).toEqual({ type: 'audio/mp4' });
  });

  it('reports an audio type it cannot place as itself', () => {
    expect(resolveAudioType({ mimeType: 'audio/vnd.rn-realaudio', fileName: 'x.ra' })).toEqual({
      unreadable: 'audio/vnd.rn-realaudio',
    });
  });

  it('is not fooled into treating a photo as a recording', () => {
    expect(resolveAudioType({ mimeType: 'image/jpeg', fileName: 'shot.jpg' })).toBeNull();
    expect(resolveAudioType({ mimeType: 'text/plain', fileName: 'notes.txt' })).toBeNull();
    expect(resolveAudioType({ mimeType: null, fileName: null })).toBeNull();
  });
});

describe('titleFromFileName', () => {
  it('keeps what an OEM recorder put in the name', () => {
    // The filename carries who and when, which is better than anything we
    // could invent.
    expect(titleFromFileName('Call recording Priya_251129_143512.m4a')).toBe(
      'Priya 251129 143512',
    );
  });

  it('strips the recorder boilerplate without eating the name', () => {
    expect(titleFromFileName('Voice recording 004.m4a')).toBe('004');
    expect(titleFromFileName('auto recording_Amit.mp3')).toBe('Amit');
  });

  it('gives back nothing when there is nothing but boilerplate', () => {
    // Which is what lets the caller substitute its own default rather than
    // showing somebody a blank field.
    expect(titleFromFileName('call recording.m4a')).toBe('');
    expect(titleFromFileName(null)).toBe('');
  });

  it('does not exceed what the server will store', () => {
    expect(titleFromFileName(`${'n'.repeat(400)}.m4a`)).toHaveLength(200);
  });
});

describe('judgeSharedFile', () => {
  it('accepts an ordinary call recording', () => {
    const verdict = judgeSharedFile(file(), 'Shared call');

    expect(verdict).toEqual({
      ok: true,
      mimeType: 'audio/mp4',
      claimedSize: 2_400_000,
      title: 'Priya 251129 143512',
    });
  });

  it('falls back to the supplied default title', () => {
    const verdict = judgeSharedFile(
      file({ fileName: 'call recording.m4a' }),
      'Shared call',
    );

    expect(verdict.ok && verdict.title).toBe('Shared call');
  });

  it('refuses AMR with something the person can act on', () => {
    const verdict = judgeSharedFile(
      file({ mimeType: 'audio/amr', fileName: 'call.amr' }),
      'Shared call',
    );

    expect(verdict.ok).toBe(false);
    // Names the format, blames the recorder rather than the recording, and
    // says what would make the *next* one work. "Try again" would be a lie.
    expect(!verdict.ok && verdict.reason).toContain('AMR');
    expect(!verdict.ok && verdict.reason).toMatch(/M4A or\s+MP3/);
  });

  it('refuses a file with no readable path', () => {
    // The sending app handed over a URI it never granted us.
    const verdict = judgeSharedFile(file({ path: null }), 'Shared call');

    expect(verdict.ok).toBe(false);
    expect(!verdict.ok && verdict.reason).toMatch(/shared from/i);
  });

  it('refuses something that is not audio at all', () => {
    const verdict = judgeSharedFile(
      file({ mimeType: 'image/png', fileName: 'screenshot.png' }),
      'Shared call',
    );

    expect(verdict.ok).toBe(false);
    expect(!verdict.ok && verdict.reason).toMatch(/not an audio file/i);
  });

  it('refuses an empty file', () => {
    // A recorder still writing when it was shared.
    expect(judgeSharedFile(file({ size: 0 }), 'Shared call').ok).toBe(false);
  });

  it('refuses one too long for a single transcription, in minutes not megabytes', () => {
    const verdict = judgeSharedFile(file({ size: MAX_IMPORT_BYTES + 1 }), 'Shared call');

    expect(verdict.ok).toBe(false);
    // Somebody who recorded a two-hour call needs to know the limit is the
    // call, not the file.
    expect(!verdict.ok && verdict.reason).toMatch(/about an hour/);
  });

  it('accepts one of exactly the maximum size', () => {
    expect(judgeSharedFile(file({ size: MAX_IMPORT_BYTES }), 'Shared call').ok).toBe(true);
  });

  it('accepts a file whose size the share sheet never reported', () => {
    // Unknown size is normal. It is measured off the bytes at import time,
    // which is the number the presigned upload is capped at.
    const verdict = judgeSharedFile(file({ size: null }), 'Shared call');

    expect(verdict.ok).toBe(true);
    expect(verdict.ok && verdict.claimedSize).toBeNull();
  });
});

describe('the client and server allowlists', () => {
  it('names only formats the server also accepts', () => {
    // Mirrors AUDIO_TYPES in services/api/toktok/modules/recordings/service.py.
    // Drifting wider here means offering an import the server then refuses;
    // the point of the copy is to fail before the upload, not to disagree.
    expect([...IMPORTABLE_TYPES].sort()).toEqual(
      [
        'audio/aac',
        'audio/flac',
        'audio/m4a',
        'audio/mp3',
        'audio/mp4',
        'audio/mpeg',
        'audio/ogg',
        'audio/wav',
        'audio/webm',
        'audio/x-wav',
      ].sort(),
    );
  });

  it('agrees with the server about the size limit', () => {
    expect(MAX_IMPORT_BYTES).toBe(18 * 1024 * 1024);
  });
});
