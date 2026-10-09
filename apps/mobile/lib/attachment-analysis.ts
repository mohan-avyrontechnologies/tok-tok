/**
 * Having Tok-Tok read a file somebody sent.
 *
 * `POST /v1/documents/attachments/{id}` is idempotent: the first request pays
 * for the reading, every later one returns the stored copy with a 200 rather
 * than a 201. So this is safe to call again — which is what makes "tap to
 * understand" workable in a group, where several people will tap the same
 * picture and only the first costs anything.
 *
 * ## Why nothing loads on its own
 *
 * The analysis is on demand, by decision. A thread that asked for every
 * attachment as it scrolled into view would spend a vision call on every
 * photograph anybody ever sent, and on a phone that is also somebody's data.
 * There is deliberately no endpoint answering "has this been read already"
 * without reading it: that would be a second thing to keep in step with the
 * first.
 *
 * The visible consequence is acceptable: opening a thread where somebody else
 * already ran the analysis still shows the action, and tapping it returns the
 * stored reading immediately and for nothing.
 *
 * Mirrors `apps/web/lib/attachment-analysis.ts`. The two are separate because
 * there is no shared client package for this yet, and the strings differ by
 * platform convention anyway.
 */
import type { components } from '@toktok/api-client';

import { api, errorMessage } from './api';

export type Analysis = components['schemas']['DocumentOut'];
type AttachmentKind = components['schemas']['AttachmentOut']['kind'];

/**
 * What the action should say, or null when there is nothing to offer.
 *
 * Audio is the null case. A voice note's words come from transcription rather
 * than from reading a file — a different pipeline, and not one that exists
 * yet — and an action returning a description of an audio waveform would be
 * worse than no action at all.
 */
export function analysisAction(kind: AttachmentKind): string | null {
  if (kind === 'image') return 'Understand this image';
  if (kind === 'document') return 'Summarize this document';
  return null;
}

/** Whether Tok-Tok can read this kind of attachment at all. */
export function isAnalysable(kind: AttachmentKind): boolean {
  return analysisAction(kind) !== null;
}

export class AnalysisError extends Error {}

/**
 * Read the attachment, or hand back the reading that already exists.
 *
 * Throws `AnalysisError` carrying a sentence fit to show somebody. Every
 * caller is a bubble in a conversation, and every failure ends the same way:
 * the person is told it could not be read, and offered the action again.
 */
export async function analyseAttachment(attachmentId: string): Promise<Analysis> {
  try {
    const result = await api.POST('/v1/documents/attachments/{attachment_id}', {
      params: { path: { attachment_id: attachmentId } },
    });

    if (result.error || !result.data) {
      // A 404 here means this conversation is not the person's to read. The
      // server reports that as missing rather than forbidden so nothing is
      // disclosed about whether the file exists, and this says what they can
      // act on instead of repeating the distinction.
      throw new AnalysisError(errorMessage(result.error, 'That file could not be read.'));
    }
    return result.data as Analysis;
  } catch (cause) {
    if (cause instanceof AnalysisError) throw cause;
    throw new AnalysisError('Could not reach Tok-Tok. Check your connection.');
  }
}

/**
 * Whether an analysis can be asked questions.
 *
 * A file with no readable text — a scan the model could not make out, a
 * picture of nothing — comes back `failed` with a sentence saying why. It is
 * kept rather than discarded so somebody can see it arrived and see why it
 * cannot answer, which beats an action that silently did nothing.
 */
export function isAnswerable(analysis: Analysis): boolean {
  return analysis.status === 'ready';
}
