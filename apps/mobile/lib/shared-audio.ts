/**
 * Judging a file somebody shared into the app.
 *
 * The phone's own dialer records the call; Tok-Tok never touches the call
 * audio. What arrives here is an ordinary file the person chose to send us
 * from the share sheet, and the only questions are whether the transcriber
 * can read it and what to call the thing once it is in.
 *
 * ## Why the format has to be checked here
 *
 * The server's allowlist is the real gate, and it is deliberately the set of
 * formats Gemini accepts rather than the set Android produces. Those are not
 * the same set, and the gap is not academic: several OEM dialers save call
 * recordings as AMR — a narrowband speech codec Gemini does not read at all.
 *
 * Left alone, that file uploads perfectly, occupies a worker, and comes back
 * failed with a sentence about the provider. Checked here, the person is told
 * before anything is uploaded, and told the useful thing: that it is their
 * recorder's format and not their recording that is the problem.
 *
 * ## Why the extension is consulted
 *
 * `ContentResolver.getType()` is usually right and sometimes says
 * `application/octet-stream`, which is the provider admitting it does not
 * know. Refusing a perfectly good `.m4a` over that would be refusing our own
 * ignorance, so the extension gets a say when the declared type is useless.
 * It is never allowed to *override* a real audio type — a file the system
 * calls `audio/mpeg` is mp3 whatever it happens to be named.
 */

/**
 * The formats the pipeline can actually transcribe.
 *
 * Mirrors `AUDIO_TYPES` in `services/api/toktok/modules/recordings/service.py`.
 * The server stays the authority — this list existing does not make it safe to
 * skip that check — but a copy here is what turns a failed upload into a
 * sentence before the upload.
 */
export const IMPORTABLE_TYPES = [
  'audio/mp4',
  'audio/m4a',
  'audio/mpeg',
  'audio/mp3',
  'audio/wav',
  'audio/x-wav',
  'audio/webm',
  'audio/ogg',
  'audio/flac',
  'audio/aac',
] as const;

/** Matches MAX_BYTES on the server. */
export const MAX_IMPORT_BYTES = 18 * 1024 * 1024;

/**
 * What a file extension implies, for when the system will not say.
 *
 * Only the formats above appear. An extension this does not know produces no
 * guess rather than a wrong one.
 */
const BY_EXTENSION: Record<string, string> = {
  m4a: 'audio/mp4',
  mp4: 'audio/mp4',
  aac: 'audio/aac',
  mp3: 'audio/mpeg',
  wav: 'audio/wav',
  ogg: 'audio/ogg',
  oga: 'audio/ogg',
  opus: 'audio/ogg',
  flac: 'audio/flac',
  webm: 'audio/webm',
};

/**
 * Formats a phone will hand over that the transcriber cannot read, named so
 * the refusal can say which one it was.
 *
 * AMR is the one that matters. It is the default for call recordings on
 * several OEM dialers, it is a speech codec so the recording itself is fine,
 * and there is nothing the person can do about it after the fact — which is
 * exactly why the message has to say so rather than implying they should try
 * again.
 */
const UNREADABLE: Record<string, string> = {
  'audio/amr': 'AMR',
  'audio/amr-wb': 'AMR',
  'audio/3gpp': '3GP',
  'audio/3gpp2': '3GP',
  'video/3gpp': '3GP',
  'audio/x-ms-wma': 'WMA',
  'audio/midi': 'MIDI',
  'audio/x-midi': 'MIDI',
};

const GENERIC = new Set(['application/octet-stream', 'application/unknown', '', 'null']);

/** A file as the share sheet describes it. */
export interface SharedFile {
  /** A `file://` or `content://` URI. */
  path: string | null;
  mimeType: string | null;
  fileName: string | null;
  size: number | null;
}

export type Verdict =
  | {
      ok: true;
      mimeType: string;
      /**
       * What the share sheet claimed, which may be nothing.
       *
       * Only for showing the person and for refusing something plainly too
       * large before eighteen megabytes are read into memory. The size sent to
       * the server is measured off the bytes at import time — the server
       * presigns an upload capped at exactly that number, so a claim that
       * disagrees with the file would produce a rejected PUT rather than a
       * wrong row.
       */
      claimedSize: number | null;
      title: string;
    }
  | { ok: false; reason: string };

function extensionOf(fileName: string | null): string {
  const match = /\.([A-Za-z0-9]+)$/.exec((fileName ?? '').trim());
  return match ? match[1].toLowerCase() : '';
}

/**
 * The type to send to the server, or `null` if this is not importable audio.
 *
 * Exported for its own tests: the precedence between a declared type and a
 * filename is the part that goes wrong, and it is easier to pin directly than
 * through the verdict.
 */
export function resolveAudioType({ mimeType, fileName }: Pick<SharedFile, 'mimeType' | 'fileName'>):
  | { type: string }
  | { unreadable: string }
  | null {
  const declared = (mimeType ?? '').trim().toLowerCase();

  if (UNREADABLE[declared]) return { unreadable: UNREADABLE[declared] };
  if ((IMPORTABLE_TYPES as readonly string[]).includes(declared)) return { type: declared };

  // A real type we simply do not take — "audio/vnd.something". Named as
  // itself, because there is nothing better to call it.
  if (declared.startsWith('audio/') && !GENERIC.has(declared)) {
    const guess = BY_EXTENSION[extensionOf(fileName)];
    if (guess) return { type: guess };
    return { unreadable: declared };
  }

  // The system had no idea, so the name gets a turn.
  const guess = BY_EXTENSION[extensionOf(fileName)];
  if (guess) return { type: guess };

  const named = UNREADABLE[`audio/${extensionOf(fileName)}`];
  if (named) return { unreadable: named };
  if (extensionOf(fileName) === 'amr') return { unreadable: 'AMR' };

  return null;
}

/**
 * A default name for an imported call.
 *
 * OEM recorders name files usefully — "Call recording Priya_251129_143512.m4a"
 * carries who and when — so the filename is a better title than anything
 * invented, once the extension and the recorder's own boilerplate are off it.
 * An empty result falls back to the caller's default rather than to a blank.
 */
export function titleFromFileName(fileName: string | null): string {
  const base = (fileName ?? '').replace(/\.[A-Za-z0-9]+$/, '');
  const cleaned = base
    .replace(/[_-]+/g, ' ')
    .replace(/\b(call|voice|auto)?\s*recording\b/gi, '')
    .replace(/\s+/g, ' ')
    .trim();
  return cleaned.slice(0, 200);
}

/**
 * Whether this file can be imported, and as what.
 *
 * Every refusal is a sentence about the file rather than a code, because the
 * person reading it has already done the only thing they can do — share the
 * recording — and needs to know whether to stop trying.
 */
export function judgeSharedFile(file: SharedFile, fallbackTitle: string): Verdict {
  if (!file.path) {
    return { ok: false, reason: 'That file could not be read from the app it was shared from.' };
  }

  const resolved = resolveAudioType(file);
  if (resolved === null) {
    return { ok: false, reason: 'That is not an audio file, so there is nothing to transcribe.' };
  }
  if ('unreadable' in resolved) {
    return {
      ok: false,
      reason:
        `Your phone saved that recording as ${resolved.unreadable}, which the ` +
        'transcriber cannot read. If your dialer can be set to record as M4A or ' +
        'MP3, recordings made after that will import.',
    };
  }

  // Zero is a real answer from a share that went wrong, and a recorder that
  // was still writing the file when it was shared.
  if (file.size !== null && file.size <= 0) {
    return { ok: false, reason: 'That recording is empty.' };
  }
  if (file.size !== null && file.size > MAX_IMPORT_BYTES) {
    return {
      ok: false,
      reason:
        'That recording is too long to transcribe in one piece — the limit is ' +
        `about an hour (${Math.floor(MAX_IMPORT_BYTES / (1024 * 1024))} MB).`,
    };
  }

  return {
    ok: true,
    mimeType: resolved.type,
    claimedSize: file.size,
    title: titleFromFileName(file.fileName) || fallbackTitle,
  };
}
