/**
 * What may be attached, how big, and what shape a voice note's waveform takes.
 *
 * Every table and limit here is a copy of one in
 * `services/api/toktok/modules/media/rules.py`. The server decides — it issues
 * the upload ticket and refuses anything it does not like — and these exist so
 * the phone can refuse *first*. That ordering is the whole point on a mobile
 * network: without it, a 40 MB video is uploaded to storage over somebody's
 * data plan and only then rejected, which costs them real money for an answer
 * that was knowable before the first byte left.
 *
 * Pure, so the rules can be tested without a picker, a recorder or a network.
 */

/** The three buckets the server sorts types into. */
export type AttachmentKind = 'image' | 'audio' | 'document';

/** Mirrors `IMAGE_TYPES`. */
const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'image/gif'] as const;

/**
 * Mirrors `AUDIO_TYPES`.
 *
 * `audio/mp4` is the one that matters here: it is what this phone records, and
 * what `voice.ts` already learned to state explicitly — the `.m4a` extension
 * alone would suggest `audio/m4a`, which the server's allowlist does not have.
 */
const AUDIO_TYPES = [
  'audio/webm',
  'audio/ogg',
  'audio/mpeg',
  'audio/mp4',
  'audio/wav',
  'audio/aac',
] as const;

/**
 * Mirrors `DOCUMENT_TYPES`.
 *
 * The legacy binary Office formats are deliberately absent, and were removed
 * from the server's list at the same time: `application/msword` (.doc),
 * `application/vnd.ms-excel` (.xls) and `application/vnd.ms-powerpoint` (.ppt)
 * are OLE compound files that nothing in the product can extract a word from.
 * Offering them here while `extract_text` refuses them by name would mean a
 * picker that cheerfully accepts a file and a 422 a moment later.
 */
const DOCUMENT_TYPES = [
  'application/pdf',
  'text/plain',
  'text/csv',
  'text/markdown',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'application/vnd.openxmlformats-officedocument.presentationml.presentation',
] as const;

/** Mirrors `MAX_BYTES`. The reasons differ per kind, which is why they differ. */
export const MAX_BYTES: Record<AttachmentKind, number> = {
  image: 10 * 1024 * 1024,
  audio: 25 * 1024 * 1024,
  document: 50 * 1024 * 1024,
};

/** Mirrors `MAX_VOICE_DURATION_MS`, and `VoiceNoteInput.duration_ms`'s maximum. */
export const MAX_VOICE_DURATION_MS = 10 * 60 * 1000;

/** Mirrors `MAX_WAVEFORM_PEAKS`, which is also `waveform_peaks`' maxItems. */
export const MAX_WAVEFORM_PEAKS = 512;

/** What the picker offers. Images first, because that is what people send. */
export const PICKABLE_IMAGE_TYPES: readonly string[] = IMAGE_TYPES;
export const PICKABLE_DOCUMENT_TYPES: readonly string[] = DOCUMENT_TYPES;

/**
 * Normalise a type the way `UploadTicketRequest.check_type` does.
 *
 * A picker hands back things like `image/jpeg; charset=utf-8` or `IMAGE/JPEG`,
 * and the server lower-cases and drops the parameters before matching. Doing
 * the same here keeps the two from disagreeing about a file that is perfectly
 * fine.
 */
export function normaliseMime(mimeType: string | null | undefined): string {
  return (mimeType ?? '').split(';')[0]!.trim().toLowerCase();
}

/** Which bucket a type belongs to, or null if Tok-Tok does not accept it. */
export function kindFor(mimeType: string | null | undefined): AttachmentKind | null {
  const normalised = normaliseMime(mimeType);
  if ((IMAGE_TYPES as readonly string[]).includes(normalised)) return 'image';
  if ((AUDIO_TYPES as readonly string[]).includes(normalised)) return 'audio';
  if ((DOCUMENT_TYPES as readonly string[]).includes(normalised)) return 'document';
  return null;
}

/**
 * Why this file cannot be sent, or null if it can.
 *
 * Returns a sentence rather than a code, because every caller does the same
 * thing with it — shows it to the person who just chose the file.
 */
export function attachmentProblem(
  mimeType: string | null | undefined,
  sizeBytes: number | null | undefined,
): string | null {
  const kind = kindFor(mimeType);
  if (!kind) return 'Tok-Tok cannot send that kind of file.';

  // A picker can hand back a null size for a provider-backed file. Letting it
  // through is right: the server checks the real size against the ticket, so
  // refusing here would block a legitimate file over a missing number.
  if (sizeBytes === null || sizeBytes === undefined) return null;
  if (sizeBytes <= 0) return 'That file is empty.';

  const cap = MAX_BYTES[kind];
  if (sizeBytes > cap) {
    return `That ${kind === 'document' ? 'file' : kind} is too large. The limit is ${formatBytes(cap)}.`;
  }
  return null;
}

/**
 * The `type` to send the message as.
 *
 * Only a recording — something that carries a duration and peaks — is a voice
 * message. An audio *file* somebody picked is a file: it has no waveform to
 * draw and no duration anybody measured, and rendering it as a voice note would
 * promise a player that cannot say how long it is. The web composer draws the
 * same distinction in the same words.
 */
export function messageTypeFor(kind: AttachmentKind, isRecording: boolean): 'image' | 'voice' | 'file' {
  if (kind === 'image') return 'image';
  if (kind === 'audio' && isRecording) return 'voice';
  return 'file';
}

/**
 * One metering reading, as a 0–1 peak.
 *
 * `metering` is dBFS: 0 is as loud as the input goes and -160 is silence. The
 * window is the last 60 dB rather than the whole range, so an ordinary speaking
 * voice moves the bars instead of only a shout — the same mapping `voice.ts`
 * uses for its live meter, kept identical so a recording looks while it is
 * being made the way it looks afterwards.
 *
 * `undefined` means metering is off and reads as silence. That is worth knowing
 * about rather than guessing at: the recorder must be built with
 * `isMeteringEnabled`, and without it every peak is 0.
 */
export function peakFromMetering(metering: number | undefined): number {
  const db = typeof metering === 'number' ? metering : -160;
  return Math.max(0, Math.min(1, (db + 60) / 60));
}

/**
 * Reduce a run of peaks to at most `target` of them, averaging each bucket.
 *
 * Needed twice over: the server refuses more than 512, and no phone draws more
 * than a few dozen bars legibly. Averaging rather than sampling, because
 * sampling every nth reading can miss a loud syllable entirely and makes the
 * same recording look different depending on where the samples landed.
 */
export function bucketPeaks(values: readonly number[], target = MAX_WAVEFORM_PEAKS): number[] {
  if (target <= 0) return [];
  if (values.length <= target) return [...values];

  const size = values.length / target;
  return Array.from({ length: target }, (_, index) => {
    const start = Math.floor(index * size);
    const end = Math.max(start + 1, Math.floor((index + 1) * size));
    let sum = 0;
    for (let i = start; i < end; i += 1) sum += values[i] ?? 0;
    return sum / (end - start);
  });
}

/** Bytes as something a person reads. Same thresholds as the web's helper. */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
