/**
 * Putting a file into storage, from a phone.
 *
 * Three steps, and the middle one never touches our API:
 *
 *   1. ask for a ticket — `POST /v1/media/conversations/{id}/uploads`
 *   2. POST the bytes straight to storage with the ticket's presigned policy
 *   3. name the returned key when sending the message
 *
 * The same three the web does. What differs is step 2, and it differs in a way
 * that is not obvious and has already cost this codebase a round of debugging.
 *
 * ## The multipart part shape
 *
 * Expo's `fetch` builds the multipart body itself, and its converter accepts
 * only three things: a string, a `Blob`, or an object exposing `bytes()`. React
 * Native's classic `{ uri, name, type }` file descriptor — which RN's own
 * XMLHttpRequest *does* understand — is none of those, and throws
 * "Unsupported FormDataPart implementation". `voice.ts`, `recordings.ts` and
 * `documents.ts` all carry a comment about this; this module is where chat
 * attachments get it right too.
 *
 * `name` and `type` are stated rather than inferred from the path, and both are
 * load-bearing. The filename is what makes the receiving end treat the part as
 * a file at all, and the content type has to be a string the server's allowlist
 * actually contains — `audio/mp4`, never `audio/m4a`, which is what the
 * extension alone would have produced.
 *
 * ## No progress reporting
 *
 * The web reports upload progress because it can: `XMLHttpRequest` exposes it
 * and fetch does not. Expo's fetch does not either, so there is no honest
 * number to show here. A fake progress bar is worse than a spinner — it implies
 * knowledge of how far along a 40 MB upload is, and then sits at 90% while the
 * connection dies. The composer shows that something is uploading and which
 * file; it does not pretend to know how much is left.
 */
import { File } from 'expo-file-system';

import { api, errorMessage } from './api';
import { attachmentProblem, kindFor, normaliseMime, type AttachmentKind } from './attachments';

/** What step 3 needs from step 2. */
export interface Uploaded {
  storageKey: string;
  kind: AttachmentKind;
  filename: string | null;
  mimeType: string;
}

/** Something a picker or recorder handed us, ready to upload. */
export interface Pickable {
  uri: string;
  /** As reported by the picker; normalised and checked before use. */
  mimeType: string | null | undefined;
  name?: string | null;
  size?: number | null;
}

export class UploadError extends Error {}

/**
 * Ticket, bytes, key.
 *
 * Throws `UploadError` with a sentence fit to show somebody. The caller is
 * always a screen, and every failure here ends the same way — the person is
 * told their file did not send.
 */
export async function uploadAttachment(
  conversationId: string,
  file: Pickable,
): Promise<Uploaded> {
  const mimeType = normaliseMime(file.mimeType);
  const kind = kindFor(mimeType);

  // Checked before the ticket, not after the upload. The server would refuse
  // the ticket anyway; doing it here is what keeps an oversized file off
  // somebody's data plan.
  const problem = attachmentProblem(mimeType, file.size ?? null);
  if (problem || !kind) throw new UploadError(problem ?? 'Tok-Tok cannot send that kind of file.');

  const handle = new File(file.uri);

  // The real size, not the picker's claim. A content-provider URI can report
  // nothing, and the ticket's policy is written against the number we send —
  // get it wrong and storage rejects the POST for a reason the person cannot
  // act on.
  let sizeBytes = file.size ?? null;
  if (sizeBytes === null || sizeBytes === undefined) {
    try {
      sizeBytes = handle.size ?? null;
    } catch {
      sizeBytes = null;
    }
  }
  if (!sizeBytes || sizeBytes <= 0) throw new UploadError('That file could not be read.');

  const recheck = attachmentProblem(mimeType, sizeBytes);
  if (recheck) throw new UploadError(recheck);

  const ticket = await api.POST('/v1/media/conversations/{conversation_id}/uploads', {
    params: { path: { conversation_id: conversationId } },
    body: { mime_type: mimeType, size_bytes: sizeBytes },
  });
  if (ticket.error || !ticket.data) {
    throw new UploadError(errorMessage(ticket.error, 'That file was not accepted.'));
  }

  const filename = file.name?.trim() || defaultName(kind, mimeType);

  const form = new FormData();
  for (const [key, value] of Object.entries(ticket.data.fields)) form.append(key, value);
  // The file part must come last: S3's POST policy ignores anything after it.
  form.append('file', {
    name: filename,
    type: mimeType,
    // Read lazily, only when the body is serialised — a 50 MB document should
    // not sit in memory while the form is being assembled.
    bytes: () => handle.bytes(),
  } as unknown as Blob);

  let response: Response;
  try {
    response = await fetch(ticket.data.upload_url, { method: 'POST', body: form });
  } catch {
    throw new UploadError('The upload could not reach storage. Check your connection.');
  }
  // Storage answers 204 for a successful POST policy upload, 200 for some
  // implementations.
  if (!response.ok) throw new UploadError('The upload did not complete. Try again.');

  return {
    storageKey: ticket.data.storage_key,
    kind: ticket.data.kind,
    filename,
    mimeType,
  };
}

/**
 * A short-lived link for an attachment, or null if one could not be issued.
 *
 * Never throws: every caller is rendering a bubble, and a picture that cannot
 * be fetched should degrade to a placeholder rather than take the thread down
 * with it.
 */
export async function attachmentUrl(
  attachmentId: string,
  variant: 'original' | 'thumbnail' = 'original',
): Promise<string | null> {
  try {
    const result = await api.GET('/v1/media/attachments/{attachment_id}/url', {
      params: { path: { attachment_id: attachmentId }, query: { variant } },
    });
    if (result.error || !result.data) return null;
    return result.data.url;
  } catch {
    return null;
  }
}

/**
 * A name for something that arrived without one.
 *
 * A recording has no filename and neither does a photo from some providers. The
 * server stores this only for display and as the download filename — it never
 * builds the storage key from it — but "Attachment" with no extension is a file
 * nobody can open once downloaded.
 */
function defaultName(kind: AttachmentKind, mimeType: string): string {
  const extension = EXTENSIONS[mimeType] ?? 'bin';
  if (kind === 'image') return `photo.${extension}`;
  if (kind === 'audio') return `voice-note.${extension}`;
  return `attachment.${extension}`;
}

/** The subset of the server's `EXTENSIONS` this app can produce or pick. */
const EXTENSIONS: Record<string, string> = {
  'image/jpeg': 'jpg',
  'image/png': 'png',
  'image/webp': 'webp',
  'image/gif': 'gif',
  'audio/webm': 'webm',
  'audio/ogg': 'ogg',
  'audio/mpeg': 'mp3',
  'audio/mp4': 'm4a',
  'audio/wav': 'wav',
  'audio/aac': 'aac',
  'application/pdf': 'pdf',
  'text/plain': 'txt',
  'text/csv': 'csv',
  'text/markdown': 'md',
  'application/msword': 'doc',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document': 'docx',
  'application/vnd.ms-excel': 'xls',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': 'xlsx',
  'application/vnd.ms-powerpoint': 'ppt',
  'application/vnd.openxmlformats-officedocument.presentationml.presentation': 'pptx',
};
