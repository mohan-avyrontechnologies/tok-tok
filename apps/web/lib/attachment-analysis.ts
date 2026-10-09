/**
 * Having Tok-Tok read a file somebody sent.
 *
 * `POST /v1/documents/attachments/{id}` is idempotent: the first request pays
 * for the reading, every later one returns the stored copy with a 200 instead
 * of a 201. So this is safe to call again — which is what makes "tap to
 * understand" workable in a group, where several people will tap the same
 * picture and only the first costs anything.
 *
 * ## Why nothing loads on its own
 *
 * The analysis is on demand, by decision. A thread that asked for every
 * attachment as it scrolled into view would spend a vision call on every
 * photograph anybody ever sent, and on a chat product most of them nobody
 * wants described. There is also no endpoint that answers "has this been read
 * already" without reading it, deliberately: that would be a second thing to
 * keep in step with the first.
 *
 * The consequence is visible and acceptable: somebody who opens a thread
 * where a colleague already ran the analysis still sees the action rather than
 * the summary, and tapping it returns the stored reading immediately and for
 * nothing.
 */
import type { components } from '@toktok/api-client';

import { api, errorMessage } from './api';

export type Analysis = components['schemas']['DocumentOut'];
type Attachment = components['schemas']['AttachmentOut'];

/**
 * What the action should say, or null when there is nothing to offer.
 *
 * Audio is the null case. A voice note's words come from transcription rather
 * than from reading a file, which is a different pipeline that does not exist
 * yet — and an action that returned a description of an audio waveform would
 * be worse than no action.
 */
export function analysisAction(kind: Attachment['kind']): string | null {
  if (kind === 'image') return 'Understand this image';
  if (kind === 'document') return 'Summarize this document';
  return null;
}

/** Whether Tok-Tok can read this kind of attachment at all. */
export function isAnalysable(kind: Attachment['kind']): boolean {
  return analysisAction(kind) !== null;
}

export class AnalysisError extends Error {}

/**
 * Read the attachment, or hand back the reading that already exists.
 *
 * Throws `AnalysisError` with a sentence fit to show somebody. Every caller is
 * a bubble in a conversation, and every failure ends the same way: the person
 * is told it could not be read and offered the action again.
 */
export async function analyseAttachment(attachmentId: string): Promise<Analysis> {
  const result = await api.POST('/v1/documents/attachments/{attachment_id}', {
    params: { path: { attachment_id: attachmentId } },
  });

  if (result.error || !result.data) {
    // A 404 here means the conversation is not this person's to read, which
    // the server reports as missing rather than forbidden so that nothing is
    // disclosed about whether the file exists. The message says what the
    // person can act on instead of repeating that distinction.
    throw new AnalysisError(errorMessage(result.error, 'That file could not be read.'));
  }

  return result.data as Analysis;
}

/**
 * Whether an analysis can be asked questions.
 *
 * A file with no readable text — a scan the model could not make out, an
 * image of nothing — comes back `failed` with a sentence saying why. It is
 * stored rather than discarded so the person can see it arrived and see why it
 * cannot answer, which is better than an action that silently did nothing.
 */
export function isAnswerable(analysis: Analysis): boolean {
  return analysis.status === 'ready';
}
