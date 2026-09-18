/**
 * Uploading a file.
 *
 * Three steps, and the middle one does not touch our API at all:
 *
 *   1. ask for a ticket
 *   2. POST the bytes straight to storage
 *   3. name the key when sending the message
 *
 * Progress comes from XMLHttpRequest rather than fetch, because fetch still
 * cannot report upload progress — and on a phone network, a 20 MB PDF with no
 * progress bar is indistinguishable from a hang.
 */
import { api, errorMessage } from './api';

export interface UploadResult {
  storageKey: string;
  kind: 'image' | 'audio' | 'document';
}

export class UploadError extends Error {}

export async function uploadFile(
  conversationId: string,
  file: File | Blob,
  options: { mimeType?: string; onProgress?: (fraction: number) => void } = {},
): Promise<UploadResult> {
  const mimeType = options.mimeType ?? file.type;
  if (!mimeType) throw new UploadError('That file has no recognisable type.');

  const ticket = await api.POST('/v1/media/conversations/{conversation_id}/uploads', {
    params: { path: { conversation_id: conversationId } },
    body: { mime_type: mimeType, size_bytes: file.size },
  });

  if (ticket.error || !ticket.data) {
    throw new UploadError(errorMessage(ticket.error, 'That file was not accepted.'));
  }

  const form = new FormData();
  for (const [key, value] of Object.entries(ticket.data.fields)) {
    form.append(key, value as string);
  }
  // The file part must come last: S3 ignores anything after it.
  form.append('file', file);

  await postWithProgress(ticket.data.upload_url, form, options.onProgress);

  return { storageKey: ticket.data.storage_key, kind: ticket.data.kind };
}

function postWithProgress(
  url: string,
  form: FormData,
  onProgress?: (fraction: number) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open('POST', url);

    request.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) onProgress(event.loaded / event.total);
    };
    request.onload = () => {
      // Storage answers 204 for a successful POST policy upload, 200 for some
      // implementations.
      if (request.status >= 200 && request.status < 300) resolve();
      else reject(new UploadError('The upload did not complete. Try again.'));
    };
    request.onerror = () => reject(new UploadError('The upload could not reach storage.'));
    request.onabort = () => reject(new UploadError('The upload was cancelled.'));

    request.send(form);
  });
}

/** A short-lived link for an attachment, or null if it could not be issued. */
export async function attachmentUrl(
  attachmentId: string,
  variant: 'original' | 'thumbnail' = 'original',
): Promise<string | null> {
  const result = await api
    .GET('/v1/media/attachments/{attachment_id}/url', {
      params: { path: { attachment_id: attachmentId }, query: { variant } },
    })
    .catch(() => null);
  if (!result || result.error || !result.data) return null;
  return result.data.url;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
