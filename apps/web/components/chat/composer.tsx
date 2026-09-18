'use client';

import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';

import { Button } from '@/components/ui/button';
import { RecorderError, VoiceRecorder, formatDuration, type Recording } from '@/lib/recorder';
import { UploadError, formatBytes, uploadFile } from '@/lib/upload';

export interface OutgoingFile {
  file: File | Blob;
  mimeType: string;
  filename?: string;
  kind: 'image' | 'audio' | 'document';
  voice?: { durationMs: number; peaks: number[] };
}

export function Composer({
  conversationId,
  placeholder,
  onSendText,
  onSendFile,
  onTyping,
  disabled,
}: {
  conversationId: string;
  placeholder: string;
  onSendText: (body: string) => void | Promise<void>;
  onSendFile: (outgoing: OutgoingFile, storageKey: string) => void | Promise<void>;
  onTyping: (value: string) => void;
  disabled?: boolean;
}) {
  const [draft, setDraft] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState<{ name: string; progress: number } | null>(null);

  const [recording, setRecording] = useState(false);
  const [level, setLevel] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const recorder = useRef<VoiceRecorder | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopTimer = useCallback(() => {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
  }, []);

  useEffect(() => {
    return () => {
      stopTimer();
      recorder.current?.cancel();
    };
  }, [stopTimer]);

  async function send(outgoing: OutgoingFile) {
    setError(null);
    setUploading({ name: outgoing.filename ?? 'Voice message', progress: 0 });
    try {
      const { storageKey } = await uploadFile(conversationId, outgoing.file, {
        mimeType: outgoing.mimeType,
        onProgress: (fraction) =>
          setUploading({ name: outgoing.filename ?? 'Voice message', progress: fraction }),
      });
      await onSendFile(outgoing, storageKey);
    } catch (cause) {
      setError(
        cause instanceof UploadError || cause instanceof Error
          ? cause.message
          : 'That file did not send.',
      );
    } finally {
      setUploading(null);
      if (fileInput.current) fileInput.current.value = '';
    }
  }

  function handleFile(file: File) {
    // An attached audio file is a file, not a voice note. A voice note is a
    // recording: it carries a duration and a waveform, which an arbitrary
    // mp3 dropped into the composer does not. Treating them the same would
    // send it as a voice message with no duration, which the server refuses.
    const kind = file.type.startsWith('image/') ? 'image' : 'document';
    void send({ file, mimeType: file.type, filename: file.name, kind });
  }

  async function startRecording() {
    setError(null);
    const instance = new VoiceRecorder();
    try {
      await instance.start(setLevel);
    } catch (cause) {
      setError(cause instanceof RecorderError ? cause.message : 'Could not start recording.');
      return;
    }
    recorder.current = instance;
    setRecording(true);
    setElapsed(0);
    timer.current = setInterval(() => setElapsed((value) => value + 100), 100);
  }

  async function finishRecording() {
    const instance = recorder.current;
    if (!instance) return;
    stopTimer();
    setRecording(false);

    let result: Recording;
    try {
      result = await instance.stop();
    } catch {
      setError('That recording could not be saved.');
      return;
    } finally {
      recorder.current = null;
      setLevel(0);
    }

    // Anything shorter than this is a mis-tap, not a message.
    if (result.durationMs < 500) {
      setError('Hold the microphone a little longer to record.');
      return;
    }

    void send({
      file: result.blob,
      mimeType: result.mimeType,
      kind: 'audio',
      voice: { durationMs: result.durationMs, peaks: result.peaks },
    });
  }

  function cancelRecording() {
    stopTimer();
    recorder.current?.cancel();
    recorder.current = null;
    setRecording(false);
    setLevel(0);
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const body = draft.trim();
    if (!body) return;
    setDraft('');
    setError(null);
    await onSendText(body);
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="border-t border-rule bg-surface px-4 py-3 sm:px-8"
      onDragOver={(event) => event.preventDefault()}
      onDrop={(event) => {
        event.preventDefault();
        const file = event.dataTransfer.files?.[0];
        if (file) handleFile(file);
      }}
    >
      <div className="mx-auto flex max-w-[46rem] flex-col gap-2">
        {error && (
          <p role="alert" className="text-[13px] text-danger">
            {error}
          </p>
        )}

        {uploading && (
          <div className="flex items-center gap-3">
            <span className="truncate text-[12.5px] text-ink-soft">{uploading.name}</span>
            <span className="h-1 flex-1 overflow-hidden rounded-full bg-surface-raised">
              <span
                className="block h-full rounded-full bg-accent transition-[width] duration-150"
                style={{ width: `${Math.round(uploading.progress * 100)}%` }}
              />
            </span>
            <span className="font-mono text-[11px] tabular-nums text-ink-soft">
              {Math.round(uploading.progress * 100)}%
            </span>
          </div>
        )}

        {recording ? (
          <RecordingSurface
            level={level}
            elapsed={elapsed}
            onCancel={cancelRecording}
            onFinish={() => void finishRecording()}
          />
        ) : (
          <div className="flex items-end gap-2">
            <input
              ref={fileInput}
              type="file"
              className="sr-only"
              accept="image/jpeg,image/png,image/webp,image/gif,application/pdf,text/plain,text/csv,.doc,.docx,.xls,.xlsx,.ppt,.pptx"
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) handleFile(file);
              }}
            />
            <button
              type="button"
              onClick={() => fileInput.current?.click()}
              disabled={disabled || Boolean(uploading)}
              aria-label="Attach a file"
              title="Attach a file"
              className="flex size-11 shrink-0 items-center justify-center rounded-full border border-rule text-ink-mid transition-colors hover:border-accent hover:text-ink disabled:opacity-50"
            >
              <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="1.8">
                <path d="M21 11.5 12.5 20a5 5 0 0 1-7-7l8-8a3.5 3.5 0 0 1 5 5l-8 8a2 2 0 0 1-3-3l7.5-7.5" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>

            <input
              value={draft}
              onChange={(event) => {
                setDraft(event.target.value);
                onTyping(event.target.value);
              }}
              placeholder={placeholder}
              aria-label="Message"
              disabled={disabled}
              className="h-11 flex-1 rounded-full border border-rule bg-ground px-4 text-[15px] text-ink transition-[border-color,box-shadow] duration-150 placeholder:text-ink-soft/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25 disabled:opacity-60"
            />

            {draft.trim() ? (
              <Button type="submit" className="shrink-0 rounded-full">
                Send
              </Button>
            ) : (
              <button
                type="button"
                onClick={() => void startRecording()}
                disabled={disabled || Boolean(uploading)}
                aria-label="Record a voice message"
                title="Record a voice message"
                className="flex size-11 shrink-0 items-center justify-center rounded-full bg-accent text-white shadow-[0_1px_2px_rgba(13,27,30,0.12),0_8px_20px_-12px_rgba(176,87,12,0.5)] transition-transform hover:brightness-110 active:scale-95 disabled:opacity-50"
              >
                <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="2">
                  <rect x="9" y="3" width="6" height="11" rx="3" />
                  <path d="M6 11a6 6 0 0 0 12 0M12 17v4" strokeLinecap="round" />
                </svg>
              </button>
            )}
          </div>
        )}
      </div>
    </form>
  );
}

/**
 * The recording surface.
 *
 * Bars are driven by the analyser's live level, so they respond to the
 * speaker's own voice — which is how someone knows the microphone is working
 * before they have talked into nothing for ten seconds.
 */
function RecordingSurface({
  level,
  elapsed,
  onCancel,
  onFinish,
}: {
  level: number;
  elapsed: number;
  onCancel: () => void;
  onFinish: () => void;
}) {
  const BARS = 32;
  return (
    <div className="tt-rise flex items-center gap-3 rounded-full border border-accent bg-accent-wash px-4 py-2">
      <span
        aria-hidden
        className="size-2.5 shrink-0 animate-pulse rounded-full bg-danger"
        title="Recording"
      />
      <span className="font-mono text-[12.5px] tabular-nums text-accent-ink">
        {formatDuration(elapsed)}
      </span>

      <div className="flex h-8 flex-1 items-center justify-center gap-[3px]" aria-hidden>
        {Array.from({ length: BARS }, (_, index) => {
          // A gentle envelope so the middle of the bank reacts most, which
          // reads as a voice rather than a level meter.
          const envelope = Math.sin((index / (BARS - 1)) * Math.PI) * 0.6 + 0.4;
          const height = Math.max(10, Math.min(100, level * envelope * 160));
          return (
            <span
              key={index}
              className="w-[3px] rounded-full bg-accent transition-[height] duration-75"
              style={{ height: `${height}%` }}
            />
          );
        })}
      </div>

      <span aria-live="polite" className="sr-only">
        Recording, {formatDuration(elapsed)}
      </span>

      <button
        type="button"
        onClick={onCancel}
        className="shrink-0 text-[13px] font-medium text-ink-soft hover:text-ink"
      >
        Cancel
      </button>
      <button
        type="button"
        onClick={onFinish}
        className="flex size-9 shrink-0 items-center justify-center rounded-full bg-accent text-white transition-transform active:scale-95"
        aria-label="Send voice message"
      >
        <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2.2">
          <path d="m5 12 5 5L20 7" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
    </div>
  );
}
