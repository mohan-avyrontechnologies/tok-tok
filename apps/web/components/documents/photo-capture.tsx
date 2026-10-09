'use client';

/**
 * "Take photo", in a browser.
 *
 * Two routes to the same place, because one of them is not always there.
 *
 * **`getUserMedia`** gives a live preview the person frames themselves,
 * which is what a desktop with a webcam should do. It needs a secure
 * context — `https`, or localhost — so on a plain-http deployment the API
 * is not merely refused, it is `undefined`.
 *
 * **`<input capture="environment">`** is the fallback, and on a phone
 * browser it is arguably the better experience anyway: it opens the real
 * camera app, with that phone's own focus, exposure and shutter, instead of
 * a `<video>` element pretending to be one.
 *
 * Both end at the same place — a still, a look at it, and the two answers
 * worth offering. Retake costs nothing; Use is the only thing that spends a
 * vision call.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { CAPTURE_MIME, CAPTURE_QUALITY, capturedPhotoName } from '@toktok/contracts';

import { Button } from '@/components/ui/button';

/**
 * Why the camera could not be opened, in words worth showing.
 *
 * The names are the spec's, and they are worth separating: a refusal and an
 * absent camera both arrive as a failed promise, and telling somebody to
 * allow access when their laptop has no camera is useless advice.
 */
function reasonFor(error: unknown): string {
  const name = error instanceof Error ? error.name : '';
  switch (name) {
    case 'NotAllowedError':
    case 'SecurityError':
      return 'Camera access was blocked. Allow it in your browser’s address bar, then try again.';
    case 'NotFoundError':
    case 'OverconstrainedError':
      return 'No camera was found on this device. You can upload a photo as a file instead.';
    case 'NotReadableError':
      return 'The camera is already in use by another app.';
    default:
      return 'The camera could not be opened. You can upload a photo as a file instead.';
  }
}

export function PhotoCaptureButton({
  onUse,
  disabled = false,
  busy = false,
}: {
  onUse: (file: File) => Promise<unknown> | unknown;
  disabled?: boolean;
  busy?: boolean;
}) {
  const video = useRef<HTMLVideoElement | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const fallback = useRef<HTMLInputElement | null>(null);

  const [live, setLive] = useState(false);
  const [still, setStill] = useState<{ url: string; blob: Blob } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  /**
   * Hand the camera back.
   *
   * Every exit runs through here, and it is not housekeeping: a track left
   * running keeps the browser's recording indicator lit and the camera
   * claimed against every other app, with no visible reason why.
   */
  const release = useCallback(() => {
    stream.current?.getTracks().forEach((track) => track.stop());
    stream.current = null;
    setLive(false);
  }, []);

  // Including on unmount — navigating away from Documents mid-capture is the
  // likeliest way to orphan a track.
  useEffect(() => release, [release]);

  // Revoke the object URL when the still changes or goes away. Each one
  // pins its blob in memory until it is released, and a few retakes of a
  // phone-camera photograph is tens of megabytes.
  useEffect(() => {
    if (!still) return;
    return () => URL.revokeObjectURL(still.url);
  }, [still]);

  const start = useCallback(async () => {
    setProblem(null);
    setStill(null);

    // Not available at all: no secure context, or a browser without it.
    // Straight to the file input, which is also the better path on a phone.
    if (!navigator.mediaDevices?.getUserMedia) {
      fallback.current?.click();
      return;
    }

    try {
      const opened = await navigator.mediaDevices.getUserMedia({
        // A preference, not a demand — `exact` would fail outright on a
        // laptop, which has only a front camera and is a perfectly good
        // place to photograph a page.
        video: { facingMode: 'environment' },
        audio: false,
      });
      stream.current = opened;
      setLive(true);
    } catch (error) {
      setProblem(reasonFor(error));
    }
  }, []);

  // Attached after the element exists. Setting `srcObject` in the same tick
  // as `setLive(true)` would be setting it on a `<video>` that React has not
  // rendered yet.
  useEffect(() => {
    if (!live || !video.current || !stream.current) return;
    video.current.srcObject = stream.current;
    void video.current.play().catch(() => {
      // Autoplay refused. The element is muted and `playsInline`, so this is
      // rare; the frame simply stays dark and Close is still there.
    });
  }, [live]);

  function capture() {
    const element = video.current;
    if (!element) return;

    const canvas = document.createElement('canvas');
    // The source dimensions, not the displayed ones: the preview is sized by
    // CSS, and capturing at that size would upload a thumbnail of a bill.
    canvas.width = element.videoWidth;
    canvas.height = element.videoHeight;
    const context = canvas.getContext('2d');
    if (!context) return;
    context.drawImage(element, 0, 0, canvas.width, canvas.height);

    canvas.toBlob(
      (blob) => {
        if (!blob) {
          setProblem('That photo could not be saved. Try again.');
          return;
        }
        release();
        setStill({ url: URL.createObjectURL(blob), blob });
      },
      CAPTURE_MIME,
      CAPTURE_QUALITY,
    );
  }

  async function use() {
    if (!still) return;
    // Named here rather than wherever it lands: the server decides an upload
    // is an image from its suffix, so a blob sent as "blob" goes to the text
    // extractor and comes back unreadable.
    const file = new File([still.blob], capturedPhotoName(new Date()), { type: CAPTURE_MIME });
    setStill(null);
    await onUse(file);
  }

  function close() {
    release();
    setStill(null);
  }

  const open = live || still !== null;

  return (
    <>
      <input
        ref={fallback}
        type="file"
        accept="image/*"
        // The phone-browser route: this is what opens the camera app rather
        // than the file browser. Ignored by desktop browsers, which is why
        // it is safe to leave in place for both.
        capture="environment"
        className="hidden"
        onChange={(event) => {
          const picked = event.target.files?.[0];
          event.target.value = '';
          if (!picked) return;
          // Into the same preview as the live path, so Retake means the same
          // thing on a phone as it does on a laptop.
          setStill({ url: URL.createObjectURL(picked), blob: picked });
        }}
      />

      {/* Button and message in one column, so a dropped-in caller gets a
          sensible shape whatever its own layout is — this sits in a flex
          header, where a loose <p> would become a row item beside the
          button and squeeze it. */}
      <span className="inline-flex flex-col items-end gap-1">
        <Button variant="secondary" onClick={() => void start()} disabled={disabled}>
          Take photo
        </Button>
        {problem && (
          <p role="alert" className="max-w-[18rem] text-right text-[12.5px] text-danger">
            {problem}
          </p>
        )}
      </span>

      {open && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Take a photo"
          className="fixed inset-0 z-50 flex flex-col gap-3 bg-ground/95 p-4 backdrop-blur-sm"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-[17px] font-semibold text-ink">
              {still ? 'Use this photo?' : 'Take a photo'}
            </h2>
            <button
              type="button"
              onClick={close}
              className="rounded-md px-2 py-1 text-[14px] text-ink-soft hover:text-ink"
            >
              Close
            </button>
          </div>

          <p className="text-[13px] text-ink-soft">
            {still
              ? 'Check the whole page is in frame and the writing is legible.'
              : 'Fill the frame with the page, and hold still.'}
          </p>

          <div className="min-h-0 flex-1 overflow-hidden rounded-xl bg-surface">
            {still ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={still.url}
                alt="The photo you just took"
                className="h-full w-full object-contain"
              />
            ) : (
              <video
                ref={video}
                // `playsInline` keeps iOS Safari from taking the preview
                // fullscreen the moment it plays; `muted` is what lets it
                // autoplay at all.
                playsInline
                muted
                className="h-full w-full object-contain"
              />
            )}
          </div>

          <div className="flex gap-3">
            {still ? (
              <>
                <Button variant="secondary" onClick={() => void start()} className="flex-1">
                  Retake
                </Button>
                <Button onClick={() => void use()} loading={busy} className="flex-1">
                  {busy ? 'Reading the photo…' : 'Use photo'}
                </Button>
              </>
            ) : (
              <Button onClick={capture} className="flex-1">
                Capture
              </Button>
            )}
          </div>
        </div>
      )}
    </>
  );
}
