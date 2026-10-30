/**
 * Path A of call-aware recording: when a call ends and the phone's own
 * recorder made a file, notice it and import it.
 *
 * ## Shape
 *
 * The decisions live in `runCallImport`, which takes its effects — list the
 * folder, import a file, read the never-record list — as arguments, so every
 * branch below is exercised by jest with fakes. The thin impure wrappers at
 * the bottom bind those arguments to SAF and the recordings flow. This is
 * the same split `playback.ts` / `playback-store.ts` made, for the same
 * reason: the judgement is the part a silent defect in matters.
 *
 * ## When it runs
 *
 * Twice, covering the two lives of the app:
 *
 *  - **live**: the W1 receiver forwards `ended` into JS while the process
 *    exists; the Calls screen's listener calls `importEndedCall` with the
 *    event, and the poll schedule below gives the OEM recorder time to
 *    finalise its file.
 *  - **next launch**: the receiver's durable `lastCall` record is checked on
 *    app open against a watermark of the last call already handled, so a
 *    call that ended while Tok-Tok was dead is imported the next time it is
 *    opened. One call deep, stated honestly in the Settings copy — deeper
 *    history belongs to the phone's own recorder, which still has the files.
 *
 * ## What it refuses
 *
 * A number on the never-record list suppresses the import entirely — the
 * promise is about recordings, not about one capture mechanism — and a file
 * that matches no call window is left where it is: the cost of a wrong
 * import is somebody else's call filed under this one's name.
 */

import { matchRecordingToCall, type CandidateFile, type EndedCall } from '@/lib/call-import-match';
import { callTitle } from '@/lib/call-awareness';
import { isOptedOut } from '@/lib/phone';

/**
 * When to look for the file, in milliseconds after the call ends. The OEM
 * recorder finalises a beat after hang-up — Samsung within a second or two —
 * and the later polls cover a busy phone flushing slowly. After the last,
 * give up quietly and record that in the status: a silent miss should at
 * least be a *visible* silent miss in Settings.
 */
export const POLL_DELAYS_MS = [0, 15_000, 45_000, 120_000] as const;

export interface ImportEffects {
  /** The granted folder's current contents, or null when no grant exists. */
  listFolder: () => Promise<CandidateFile[] | null>;
  /** Upload one file through the ordinary import flow. */
  importFile: (args: {
    uri: string;
    mimeType: string;
    title: string;
    counterpartyText: string | null;
  }) => Promise<boolean>;
  /** The cached never-record list. */
  optouts: () => Promise<Array<{ number: string }>>;
  sleep: (ms: number) => Promise<void>;
}

export type ImportOutcome =
  | { kind: 'imported'; fileName: string }
  | { kind: 'skipped'; reason: 'never_record' | 'no_grant' | 'too_short' }
  | { kind: 'no_file_found' }
  | { kind: 'failed' };

/**
 * Calls shorter than this are pocket dials and wrong numbers. The native
 * recorders skip them too, so polling for their files would mostly find
 * nothing — and importing a three-second recording of "hello? hello?" helps
 * nobody's task list.
 */
export const MIN_CALL_MS = 10_000;

export async function runCallImport(call: EndedCall & { durationMs: number }, fx: ImportEffects): Promise<ImportOutcome> {
  if (call.durationMs < MIN_CALL_MS) {
    return { kind: 'skipped', reason: 'too_short' };
  }

  // The promise check comes before any folder read: a never-record number
  // must not even be *looked for*, so no code path can later forget which
  // side of the check it is on.
  if (call.number && isOptedOut(call.number, await fx.optouts())) {
    return { kind: 'skipped', reason: 'never_record' };
  }

  let sawFolder = false;
  for (let attempt = 0; attempt < POLL_DELAYS_MS.length; attempt += 1) {
    await fx.sleep(POLL_DELAYS_MS[attempt]);
    const files = await fx.listFolder();
    if (files === null) {
      // No grant. Said once with its own reason so Settings can render "set
      // up the folder" rather than "no file found", which would read as the
      // phone's recorder being broken.
      return { kind: 'skipped', reason: 'no_grant' };
    }
    sawFolder = true;
    const matched = matchRecordingToCall(files, call);
    if (matched) {
      const ok = await fx.importFile({
        uri: matched.uri,
        mimeType: mimeTypeFor(matched.name),
        title: callTitle(call.name, call.number),
        counterpartyText: call.name.trim() || call.number.trim() || null,
      });
      return ok ? { kind: 'imported', fileName: matched.name } : { kind: 'failed' };
    }
  }

  return sawFolder ? { kind: 'no_file_found' } : { kind: 'failed' };
}

/**
 * The container by extension, defaulting to `audio/mp4`.
 *
 * OEM recorders ship m4a (Samsung), amr and mp3 (MIUI history), ogg and wav
 * (others). The upload cares because the server's allow-list does; the
 * default is the overwhelmingly common case rather than a guess at the rare
 * ones.
 */
export function mimeTypeFor(fileName: string): string {
  const lower = fileName.toLowerCase();
  if (lower.endsWith('.amr')) return 'audio/amr';
  if (lower.endsWith('.mp3')) return 'audio/mpeg';
  if (lower.endsWith('.ogg')) return 'audio/ogg';
  if (lower.endsWith('.wav')) return 'audio/wav';
  if (lower.endsWith('.3gp') || lower.endsWith('.3ga')) return 'audio/3gpp';
  return 'audio/mp4';
}

/**
 * Where each OEM's recorder writes, as a SAF initial URI for the folder
 * picker. A hint only: the picker opens here when the folder exists and
 * somewhere sensible when it does not, and whatever the person actually
 * picks is what gets granted and believed from then on — the map never
 * overrides the grant, so a firmware that moves the folder costs one re-pick,
 * not a code change.
 */
export function oemFolderHint(brand: string | null | undefined): string | null {
  const PRIMARY = 'content://com.android.externalstorage.documents/document/primary%3A';
  switch ((brand ?? '').toLowerCase()) {
    case 'samsung':
      return `${PRIMARY}Recordings%2FCall`;
    case 'xiaomi':
    case 'redmi':
    case 'poco':
      return `${PRIMARY}MIUI%2Fsound_recorder%2Fcall_rec`;
    case 'oneplus':
    case 'oppo':
    case 'realme':
      return `${PRIMARY}Music%2FRecordings%2FCall%20Recordings`;
    default:
      return null;
  }
}
