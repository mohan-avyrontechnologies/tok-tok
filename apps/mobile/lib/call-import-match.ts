/**
 * Matching a file in the native recorder's folder to the call that just
 * ended — the judgement at the heart of Path A, kept pure so it can be
 * tested against every OEM quirk without a phone.
 *
 * ## What there is to match on
 *
 * SAF metadata gives a name, a size and a modified time; it does not give
 * audio duration, so despite the plan's first draft the duration cannot be a
 * criterion here — it is measured later, by the player, after the file is
 * already chosen. What remains:
 *
 *  - **the time window** — a call recording is finalised at hang-up, so its
 *    mtime lands between the call's start and shortly after its end. This is
 *    the hard filter; nothing outside it is considered at all, because the
 *    cost of a wrong import is somebody else's call under this call's name.
 *  - **the filename** — OEM recorders embed the number or the contact's
 *    name ("Call recording Hari_251030_124001.m4a",
 *    "Call@+919876543210_...m4a"). Used to *rank*, never to qualify: a
 *    filename format is firmware fashion, and the next update changes it.
 *
 * ## Ties
 *
 * Newest wins. Two files inside one call's window is a dual-SIM edge or a
 * recorder restart, and the later file is the finished one.
 */

import { normaliseNumber } from '@/lib/phone';

export interface CandidateFile {
  uri: string;
  /** The display name SAF reports — the OEM's filename. */
  name: string;
  /** Epoch millis. SAF's modificationTime, already scaled by the caller. */
  modifiedAt: number;
  sizeBytes: number;
}

export interface EndedCall {
  startedAt: number;
  endedAt: number;
  number: string;
  name: string;
}

/**
 * How long after hang-up a recorder may take to finalise its file and still
 * be believed. Samsung lands within a second or two; the margin covers a
 * busy phone flushing slowly. Beyond it, a file is more plausibly the *next*
 * call than a slow write of this one.
 */
export const FINALISE_GRACE_MS = 180_000;

/**
 * Tolerance before the call's start, for recorders that stamp creation time
 * rather than completion and clocks that disagree with telephony's by a few
 * seconds.
 */
export const EARLY_GRACE_MS = 5_000;

export function matchRecordingToCall(
  files: readonly CandidateFile[],
  call: EndedCall,
): CandidateFile | null {
  const windowStart = call.startedAt - EARLY_GRACE_MS;
  const windowEnd = call.endedAt + FINALISE_GRACE_MS;

  const inWindow = files.filter(
    (file) =>
      file.sizeBytes > 0 && file.modifiedAt >= windowStart && file.modifiedAt <= windowEnd,
  );
  if (inWindow.length === 0) return null;

  const scored = inWindow
    .map((file) => ({ file, score: filenameAffinity(file.name, call) }))
    .sort(
      (a, b) =>
        // Higher affinity first; newest first within a rank.
        b.score - a.score || b.file.modifiedAt - a.file.modifiedAt,
    );

  return scored[0].file;
}

/**
 * 2 when the filename names the call's number, 1 when it names the contact,
 * 0 otherwise. Number beats name because numbers do not have namesakes.
 */
export function filenameAffinity(filename: string, call: EndedCall): number {
  const fileDigits = normaliseNumber(filename).replace(/^\+/, '');
  const callDigits = normaliseNumber(call.number).replace(/^\+/, '');
  if (callDigits.length >= 7 && fileDigits.includes(callDigits.slice(-10))) {
    return 2;
  }
  const name = call.name.trim().toLowerCase();
  if (name && filename.toLowerCase().includes(name)) {
    return 1;
  }
  return 0;
}
