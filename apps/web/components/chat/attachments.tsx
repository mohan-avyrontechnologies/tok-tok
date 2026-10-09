'use client';

import { useEffect, useRef, useState } from 'react';

import type { components } from '@toktok/api-client';

import { AttachmentAnalysis } from '@/components/chat/attachment-analysis';
import { formatDuration } from '@/lib/recorder';
import { attachmentUrl, formatBytes } from '@/lib/upload';

type Attachment = components['schemas']['AttachmentOut'];
type VoiceNote = components['schemas']['VoiceNoteOut'];

export function AttachmentView({
  attachment,
  voice,
  mine,
}: {
  attachment: Attachment;
  voice?: VoiceNote | null;
  mine: boolean;
}) {
  // The file, and then — for the kinds Tok-Tok can read — the offer to read
  // it. Composed here rather than at the call site so every place that renders
  // an attachment gets the action, and so the two cannot drift apart.
  //
  // A voice note gets no analysis: `AttachmentAnalysis` returns null for
  // audio, because its words come from transcription rather than from reading
  // a file.
  return (
    <>
      {attachment.kind === 'audio' ? (
        <VoicePlayer attachment={attachment} voice={voice} mine={mine} />
      ) : attachment.kind === 'image' ? (
        <ImageView attachment={attachment} />
      ) : (
        <DocumentCard attachment={attachment} mine={mine} />
      )}
      <AttachmentAnalysis attachment={attachment} />
    </>
  );
}

// ---------------------------------------------------------------------------
// Images
// ---------------------------------------------------------------------------
function ImageView({ attachment }: { attachment: Attachment }) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  const meta = attachment.meta as
    | { width?: number; height?: number; thumbnail_key?: string }
    | undefined;
  // Reserving the right space stops the thread jumping as pictures load.
  const ratio = meta?.width && meta?.height ? meta.width / meta.height : 4 / 3;

  useEffect(() => {
    let cancelled = false;
    let retry: ReturnType<typeof setTimeout> | null = null;

    async function load() {
      const url = await attachmentUrl(attachment.id, 'thumbnail');
      if (cancelled) return;
      if (url) setSrc(url);
      else setFailed(true);
    }

    void load();

    // The thumbnail is generated out of band, so the person who just sent a
    // picture asks before it exists and the server falls back to the full
    // original. Without this retry they would keep the full-size download
    // for the life of the view — 950 KB where 7 KB would do, which is the
    // difference that matters on a phone.
    if (!meta?.thumbnail_key) {
      retry = setTimeout(() => void load(), 4000);
    }

    return () => {
      cancelled = true;
      if (retry) clearTimeout(retry);
    };
  }, [attachment.id, meta?.thumbnail_key]);

  async function openFull() {
    const url = await attachmentUrl(attachment.id, 'original');
    if (url) window.open(url, '_blank', 'noopener,noreferrer');
  }

  if (failed) {
    return (
      <p className="rounded-lg border border-rule-soft px-3 py-2 text-[13px] text-ink-soft">
        This picture is no longer available.
      </p>
    );
  }

  return (
    <button
      type="button"
      onClick={() => void openFull()}
      aria-label={attachment.original_filename ?? 'Open picture'}
      className="group relative block w-full max-w-[22rem] overflow-hidden rounded-lg border border-rule-soft bg-surface-raised"
      style={{ aspectRatio: String(ratio) }}
    >
      {src ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={src}
          alt={attachment.original_filename ?? ''}
          className="size-full object-cover transition-transform duration-200 group-hover:scale-[1.02]"
          onError={() => setFailed(true)}
        />
      ) : (
        <span className="absolute inset-0 animate-pulse bg-surface-raised" aria-hidden />
      )}
    </button>
  );
}

// ---------------------------------------------------------------------------
// Documents
// ---------------------------------------------------------------------------
function DocumentCard({ attachment, mine }: { attachment: Attachment; mine: boolean }) {
  const [busy, setBusy] = useState(false);

  async function download() {
    setBusy(true);
    const url = await attachmentUrl(attachment.id, 'original');
    setBusy(false);
    if (url) window.open(url, '_blank', 'noopener,noreferrer');
  }

  const isPdf = attachment.mime_type === 'application/pdf';

  return (
    <button
      type="button"
      onClick={() => void download()}
      disabled={busy}
      className={[
        'flex w-full max-w-[20rem] items-center gap-3 rounded-lg border px-3 py-2.5 text-left transition-colors',
        mine ? 'border-ink/10 hover:border-accent' : 'border-rule hover:border-accent',
      ].join(' ')}
    >
      <span
        aria-hidden
        className="flex size-9 shrink-0 items-center justify-center rounded-md bg-accent-wash text-accent-ink"
      >
        <svg viewBox="0 0 24 24" className="size-4.5" fill="none" stroke="currentColor" strokeWidth="1.8">
          <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
          <path d="M14 3v5h5" />
        </svg>
      </span>
      <span className="flex min-w-0 flex-col">
        <span className="truncate text-[13.5px] font-medium text-ink">
          {attachment.original_filename ?? (isPdf ? 'Document.pdf' : 'Attachment')}
        </span>
        <span className="text-[12px] text-ink-soft">
          {busy ? 'Opening…' : formatBytes(attachment.size_bytes)}
        </span>
      </span>
    </button>
  );
}

// ---------------------------------------------------------------------------
// Voice
// ---------------------------------------------------------------------------
function VoicePlayer({
  attachment,
  voice,
  mine,
}: {
  attachment: Attachment;
  voice?: VoiceNote | null;
  mine: boolean;
}) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [progress, setProgress] = useState(0);
  const [loading, setLoading] = useState(false);

  const peaks = voice?.waveform_peaks?.length ? voice.waveform_peaks : null;
  const durationMs = voice?.duration_ms ?? 0;

  // Down to a drawable number of bars. The shape is the shape of what was
  // actually said — these peaks came from the recorder's analyser.
  const bars = peaks ? bucket(peaks, 42) : Array.from({ length: 42 }, () => 0.35);

  useEffect(() => {
    return () => {
      audio.current?.pause();
      audio.current = null;
    };
  }, []);

  async function toggle() {
    if (playing) {
      audio.current?.pause();
      setPlaying(false);
      return;
    }

    if (!audio.current) {
      setLoading(true);
      const url = await attachmentUrl(attachment.id, 'original');
      setLoading(false);
      if (!url) return;

      const element = new Audio(url);
      element.onended = () => {
        setPlaying(false);
        setProgress(0);
      };
      element.ontimeupdate = () => {
        if (element.duration) setProgress(element.currentTime / element.duration);
      };
      audio.current = element;
    }

    await audio.current.play();
    setPlaying(true);
  }

  return (
    <div className="flex w-full max-w-[19rem] items-center gap-3">
      <button
        type="button"
        onClick={() => void toggle()}
        aria-label={playing ? 'Pause' : 'Play voice message'}
        className={[
          'flex size-9 shrink-0 items-center justify-center rounded-full transition-transform active:scale-95',
          mine ? 'bg-accent text-white' : 'bg-accent-wash text-accent-ink',
        ].join(' ')}
      >
        {loading ? (
          <span className="size-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" />
        ) : playing ? (
          <svg viewBox="0 0 24 24" className="size-4" fill="currentColor">
            <rect x="7" y="5" width="4" height="14" rx="1" />
            <rect x="13" y="5" width="4" height="14" rx="1" />
          </svg>
        ) : (
          <svg viewBox="0 0 24 24" className="size-4" fill="currentColor">
            <path d="M8 5.5v13l11-6.5z" />
          </svg>
        )}
      </button>

      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex h-8 items-center gap-[2px]" aria-hidden>
          {bars.map((value, index) => {
            // The played portion fills; the rest stays quiet.
            const played = index / bars.length <= progress;
            return (
              <span
                key={index}
                className="w-[3px] shrink-0 rounded-full transition-colors duration-100"
                style={{
                  height: `${Math.max(12, Math.min(100, value * 100))}%`,
                  backgroundColor: played
                    ? 'var(--tt-color-accent)'
                    : mine
                      ? 'var(--tt-color-ink-soft)'
                      : 'var(--tt-color-rule)',
                }}
              />
            );
          })}
        </div>
        <span className="font-mono text-[11px] tabular-nums text-ink-soft">
          {formatDuration(playing ? durationMs * (1 - progress) : durationMs)}
        </span>
      </div>
    </div>
  );
}

function bucket(values: number[], target: number): number[] {
  if (values.length <= target) return values;
  const size = values.length / target;
  return Array.from({ length: target }, (_, i) => {
    const start = Math.floor(i * size);
    const end = Math.floor((i + 1) * size);
    let sum = 0;
    for (let j = start; j < end; j += 1) sum += values[j] ?? 0;
    return sum / Math.max(1, end - start);
  });
}
