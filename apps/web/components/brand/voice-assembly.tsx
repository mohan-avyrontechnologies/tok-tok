'use client';

import { useEffect, useRef } from 'react';

/**
 * The hero on the auth screens.
 *
 * It tells the product's own story rather than decorating the page: scattered
 * particles of sound **converge** into a waveform, the waveform **resolves**,
 * and routing lines reach out to the people the message was meant for. That is
 * what Tok-Tok does — speak, and it works out who you meant — compressed into
 * about three seconds.
 *
 * Canvas rather than DOM: a hundred elements animating at 60fps is a hundred
 * elements for the compositor to track, and this needs to stay smooth on a
 * mid-range phone while the person is trying to sign in.
 *
 * Four things it must not do, in order of how badly they would matter:
 *
 *   1. Delay the form. It runs beside the form, never over it, and nothing
 *      about signing in waits for it.
 *   2. Shift the layout. The container reserves its space by aspect ratio
 *      before a single pixel is painted.
 *   3. Ignore prefers-reduced-motion. Those users get the finished frame —
 *      the same picture, without the movement.
 *   4. Burn battery in a background tab. The loop stops when the page is
 *      hidden and resumes where it left off.
 */

interface Palette {
  accent: string;
  accentSoft: string;
  inkSoft: string;
}

const PARTICLES = 72;
const BARS = 36;
const NODES = 3;

// Milestones, in milliseconds from the first frame.
const CONVERGE_START = 180;
const CONVERGE_END = 1500;
const SETTLE_END = 2000;
const ROUTE_START = 1850;
const ROUTE_END = 2750;

/** Deterministic pseudo-random: the same scatter every load, so the opening
 *  beat is designed rather than accidental. */
function seeded(index: number, salt: number): number {
  const value = Math.sin(index * 127.1 + salt * 311.7) * 43758.5453;
  return value - Math.floor(value);
}

const easeOutCubic = (t: number) => 1 - (1 - t) ** 3;
const easeInOutCubic = (t: number) =>
  t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;
const clamp01 = (value: number) => Math.min(1, Math.max(0, value));

/** Progress through a window, eased. */
function phase(elapsed: number, start: number, end: number, ease = easeOutCubic): number {
  return ease(clamp01((elapsed - start) / (end - start)));
}

function readPalette(element: HTMLElement): Palette {
  const styles = getComputedStyle(element);
  const read = (name: string, fallback: string) =>
    styles.getPropertyValue(name).trim() || fallback;
  return {
    accent: read('--tt-color-accent', '#B0570C'),
    accentSoft: read('--tt-color-accent-wash', '#F6E7D6'),
    inkSoft: read('--tt-color-ink-soft', '#5E7275'),
  };
}

export function VoiceAssembly({ className = '' }: { className?: string }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const frameRef = useRef<number | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const context = canvas?.getContext('2d');
    if (!canvas || !context) return;

    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
    let palette = readPalette(canvas);
    let width = 0;
    let height = 0;
    // Wall-clock start, adjusted when the tab is hidden so the animation does
    // not jump forward while nobody is watching.
    let started = performance.now();
    let hiddenAt: number | null = null;

    function resize() {
      if (!canvas) return;
      const rect = canvas.getBoundingClientRect();
      width = rect.width;
      height = rect.height;
      if (width === 0 || height === 0) return;

      // Cap the device pixel ratio: beyond 2 the extra pixels cost real time
      // on phones and nobody can see the difference.
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      context!.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    /** The waveform's resting shape. Fixed, so it reads as a voice rather
     *  than as noise. */
    function barHeight(index: number): number {
      const t = index / (BARS - 1);
      const envelope = Math.sin(t * Math.PI) ** 0.7;
      const detail =
        Math.sin(index * 0.9) * 0.45 + Math.sin(index * 2.3 + 1.1) * 0.3 + 0.45;
      return Math.max(0.08, envelope * detail);
    }

    function draw(elapsed: number) {
      if (!canvas || !context) return;
      // A hidden or not-yet-laid-out canvas has no box to draw into. Bailing
      // here keeps the loop from burning a frame's work on nothing.
      if (width === 0 || height === 0) return;
      context.clearRect(0, 0, width, height);

      // Layout is derived from the box, so one drawing routine serves the tall
      // desktop panel and the short mobile strip.
      const padX = width * 0.08;
      const waveWidth = width * 0.52;
      const waveLeft = padX;
      const midY = height * 0.52;
      const maxBar = Math.min(height * 0.34, 96);
      const barGap = waveWidth / BARS;
      const barWidth = Math.max(2, Math.min(barGap * 0.42, 5));

      const converge = phase(elapsed, CONVERGE_START, CONVERGE_END);
      const settle = phase(elapsed, CONVERGE_END - 200, SETTLE_END);
      const routing = phase(elapsed, ROUTE_START, ROUTE_END, easeInOutCubic);
      const idle = Math.max(0, elapsed - ROUTE_END) / 1000;

      // --- the scatter, converging -------------------------------------
      // Each particle travels from its own starting point to a bar, on its
      // own slightly different schedule. Uniform timing would read as a
      // slide; staggered timing reads as things finding their places.
      if (converge < 1) {
        for (let i = 0; i < PARTICLES; i += 1) {
          const lag = seeded(i, 3) * 0.45;
          const own = clamp01((converge - lag) / (1 - lag || 1));
          const target = i % BARS;
          const targetX = waveLeft + target * barGap + barGap / 2;
          const targetY = midY - barHeight(target) * maxBar * 0.5;

          const startX = waveLeft + seeded(i, 1) * waveWidth * 1.15 - waveWidth * 0.08;
          const startY = midY + (seeded(i, 2) - 0.5) * height * 0.85;

          const x = startX + (targetX - startX) * easeOutCubic(own);
          const y = startY + (targetY - startY) * easeOutCubic(own);

          context.globalAlpha = 0.15 + 0.5 * (1 - own);
          context.fillStyle = palette.accent;
          context.beginPath();
          context.arc(x, y, 1.6 - own * 0.6, 0, Math.PI * 2);
          context.fill();
        }
        context.globalAlpha = 1;
      }

      // --- the waveform, assembled --------------------------------------
      for (let i = 0; i < BARS; i += 1) {
        const rest = barHeight(i);
        // Once settled it breathes, each bar slightly out of step with its
        // neighbours so the whole thing never pulses as one block.
        const breath = 1 + Math.sin(idle * 1.6 + i * 0.38) * 0.14 * settle;
        const h = rest * maxBar * settle * breath;
        if (h <= 0.5) continue;

        const x = waveLeft + i * barGap + barGap / 2 - barWidth / 2;
        const fade = 0.35 + 0.65 * Math.sin((i / (BARS - 1)) * Math.PI);

        context.globalAlpha = fade * settle;
        context.fillStyle = palette.accent;
        context.beginPath();
        context.roundRect(x, midY - h, barWidth, h * 2, barWidth);
        context.fill();
      }
      context.globalAlpha = 1;

      // --- routing, reaching out ----------------------------------------
      // The point of the whole animation: the voice does not just exist, it
      // goes somewhere in particular.
      const originX = waveLeft + waveWidth;
      const nodeX = width - padX * 1.1;
      // Both the fan's spread and the node size scale with the box. Scaling
      // only the spread — as a fixed radius would force — collapses the three
      // recipients into one overlapping stack in the short mobile band.
      const nodeRadius = Math.max(2.5, Math.min(7, height * 0.05));
      const fan = Math.min(height * 0.34, 88);

      for (let n = 0; n < NODES; n += 1) {
        const spread = (n - (NODES - 1) / 2) / Math.max(1, NODES - 1);
        const nodeY = midY + spread * fan;
        const own = clamp01((routing - n * 0.14) / (1 - (NODES - 1) * 0.14));
        if (own <= 0) continue;

        const controlX = originX + (nodeX - originX) * 0.55;
        const endX = originX + (nodeX - originX) * own;
        const endY = midY + (nodeY - midY) * own;

        context.strokeStyle = palette.inkSoft;
        context.globalAlpha = 0.45 * own;
        context.lineWidth = 1.25;
        context.beginPath();
        context.moveTo(originX, midY);
        context.quadraticCurveTo(controlX, midY, endX, endY);
        context.stroke();

        if (own > 0.85) {
          const settled = clamp01((own - 0.85) / 0.15);

          // A pulse travelling the line, staggered per recipient — a message
          // on its way rather than a decorative blink.
          const travel = ((idle * 0.55 + n * 0.33) % 1) ** 0.9;
          if (idle > 0) {
            const px = originX + (nodeX - originX) * travel;
            const py = midY + (nodeY - midY) * travel;
            context.globalAlpha = Math.sin(travel * Math.PI) * 0.75;
            context.fillStyle = palette.accent;
            context.beginPath();
            context.arc(px, py, nodeRadius * 0.34, 0, Math.PI * 2);
            context.fill();
          }

          const radius = nodeRadius * settled;
          context.globalAlpha = settled;
          context.fillStyle = palette.accentSoft;
          context.beginPath();
          context.arc(nodeX, nodeY, radius, 0, Math.PI * 2);
          context.fill();

          context.strokeStyle = palette.accent;
          context.lineWidth = Math.max(1, nodeRadius * 0.21);
          context.globalAlpha = settled * 0.95;
          context.beginPath();
          context.arc(nodeX, nodeY, radius, 0, Math.PI * 2);
          context.stroke();
        }
      }
      context.globalAlpha = 1;
    }

    function loop(now: number) {
      draw(now - started);
      frameRef.current = requestAnimationFrame(loop);
    }

    function start() {
      resize();
      if (reduceMotion.matches) {
        // The finished picture, held still. Same information, no movement.
        draw(ROUTE_END + 1);
        return;
      }
      started = performance.now();
      frameRef.current = requestAnimationFrame(loop);
    }

    function stop() {
      if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
      frameRef.current = null;
    }

    function onVisibility() {
      if (document.hidden) {
        hiddenAt = performance.now();
        stop();
      } else if (!reduceMotion.matches) {
        // Resume where it was rather than restarting: coming back to a tab
        // should not replay the opening.
        if (hiddenAt !== null) started += performance.now() - hiddenAt;
        hiddenAt = null;
        if (frameRef.current === null) frameRef.current = requestAnimationFrame(loop);
      }
    }

    function onMotionPreferenceChange() {
      stop();
      start();
    }

    function onThemeChange() {
      palette = readPalette(canvas!);
      if (reduceMotion.matches) draw(ROUTE_END + 1);
    }

    const observer = new ResizeObserver(() => {
      resize();
      if (reduceMotion.matches) draw(ROUTE_END + 1);
    });
    observer.observe(canvas);

    // The palette lives in CSS variables, so it changes when the theme does —
    // by an explicit toggle or by the system.
    const themeQuery = window.matchMedia('(prefers-color-scheme: dark)');
    const themeObserver = new MutationObserver(onThemeChange);
    themeObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme', 'class'],
    });

    start();
    document.addEventListener('visibilitychange', onVisibility);
    reduceMotion.addEventListener('change', onMotionPreferenceChange);
    themeQuery.addEventListener('change', onThemeChange);

    return () => {
      stop();
      observer.disconnect();
      themeObserver.disconnect();
      document.removeEventListener('visibilitychange', onVisibility);
      reduceMotion.removeEventListener('change', onMotionPreferenceChange);
      themeQuery.removeEventListener('change', onThemeChange);
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      // Decorative: it restates what the heading beside it already says, so
      // announcing it would only add noise for a screen reader.
      aria-hidden
      role="presentation"
      className={`block w-full ${className}`}
    />
  );
}
