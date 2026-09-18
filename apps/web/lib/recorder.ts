/**
 * Voice recording.
 *
 * The waveform is drawn from a real AnalyserNode, not random bars. That
 * matters beyond honesty: when someone holds the microphone and sees the bars
 * respond to their own voice, they know it is listening — and when the bars
 * stay flat, they know the microphone is muted before they have said a
 * sentence into nothing.
 *
 * The same peaks are downsampled and sent with the message, so the recipient's
 * playback waveform is the shape of what was actually said rather than a
 * decorative pattern.
 */

/** Matches MAX_WAVEFORM_PEAKS on the server. */
const MAX_PEAKS = 512;
const ANALYSER_FFT = 1024;

export interface Recording {
  blob: Blob;
  mimeType: string;
  durationMs: number;
  /** Downsampled 0..1 amplitudes, at most MAX_PEAKS of them. */
  peaks: number[];
}

export class RecorderError extends Error {}

/** Formats chose by browser support: Opus where possible, else whatever works. */
function pickMimeType(): string {
  const candidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
  for (const candidate of candidates) {
    if (typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(candidate)) {
      return candidate;
    }
  }
  return 'audio/webm';
}

export class VoiceRecorder {
  private stream: MediaStream | null = null;
  private recorder: MediaRecorder | null = null;
  private context: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private chunks: Blob[] = [];
  private peaks: number[] = [];
  private startedAt = 0;
  private frame: number | null = null;

  /** Live level 0..1, polled by the UI each animation frame. */
  level = 0;

  async start(onLevel?: (level: number) => void): Promise<void> {
    if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
      throw new RecorderError('This browser cannot record audio.');
    }

    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    } catch {
      // Denied, dismissed, or no device — all the same to the person holding
      // the button, and all fixed the same way.
      throw new RecorderError(
        'Tok-Tok needs permission to use your microphone. Allow it and try again.',
      );
    }

    this.context = new AudioContext();
    const source = this.context.createMediaStreamSource(this.stream);
    this.analyser = this.context.createAnalyser();
    this.analyser.fftSize = ANALYSER_FFT;
    source.connect(this.analyser);

    const mimeType = pickMimeType();
    this.recorder = new MediaRecorder(this.stream, { mimeType });
    this.chunks = [];
    this.peaks = [];
    this.recorder.ondataavailable = (event) => {
      if (event.data.size > 0) this.chunks.push(event.data);
    };
    // Timeslice so a long recording is not held entirely in one blob.
    this.recorder.start(250);
    this.startedAt = performance.now();

    const buffer = new Uint8Array(this.analyser.frequencyBinCount);
    const sample = () => {
      if (!this.analyser) return;
      this.analyser.getByteTimeDomainData(buffer);

      // RMS of the waveform around the 128 midpoint: a fair measure of
      // loudness, unlike peak amplitude which spikes on any click.
      let sum = 0;
      for (const value of buffer) {
        const centred = (value - 128) / 128;
        sum += centred * centred;
      }
      const rms = Math.sqrt(sum / buffer.length);
      // Gentle curve so a normal speaking voice fills most of the bar.
      this.level = Math.min(1, rms * 3.2);
      this.peaks.push(this.level);
      onLevel?.(this.level);

      this.frame = requestAnimationFrame(sample);
    };
    this.frame = requestAnimationFrame(sample);
  }

  async stop(): Promise<Recording> {
    const recorder = this.recorder;
    if (!recorder) throw new RecorderError('Nothing is being recorded.');

    const durationMs = Math.max(1, Math.round(performance.now() - this.startedAt));
    const mimeType = recorder.mimeType || 'audio/webm';

    const blob = await new Promise<Blob>((resolve) => {
      recorder.onstop = () => resolve(new Blob(this.chunks, { type: mimeType }));
      recorder.stop();
    });

    const peaks = downsample(this.peaks, MAX_PEAKS);
    this.cleanup();
    return { blob, mimeType: mimeType.split(';')[0] ?? 'audio/webm', durationMs, peaks };
  }

  cancel(): void {
    try {
      this.recorder?.stop();
    } catch {
      // Already stopped; nothing to do.
    }
    this.cleanup();
  }

  private cleanup(): void {
    if (this.frame !== null) cancelAnimationFrame(this.frame);
    this.frame = null;
    // Releasing the tracks is what turns off the browser's recording
    // indicator. Leaving them open would keep the microphone light on.
    this.stream?.getTracks().forEach((track) => track.stop());
    void this.context?.close();
    this.stream = null;
    this.recorder = null;
    this.context = null;
    this.analyser = null;
    this.level = 0;
  }
}

/** Average into buckets, so the shape survives but the payload stays small. */
export function downsample(values: number[], target: number): number[] {
  if (values.length === 0) return [];
  if (values.length <= target) return values.map(round);

  const bucketSize = values.length / target;
  const out: number[] = [];
  for (let i = 0; i < target; i += 1) {
    const start = Math.floor(i * bucketSize);
    const end = Math.floor((i + 1) * bucketSize);
    let sum = 0;
    for (let j = start; j < end; j += 1) sum += values[j] ?? 0;
    out.push(round(sum / Math.max(1, end - start)));
  }
  return out;
}

function round(value: number): number {
  return Math.round(value * 1000) / 1000;
}

export function formatDuration(ms: number): string {
  const total = Math.round(ms / 1000);
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${seconds.toString().padStart(2, '0')}`;
}
