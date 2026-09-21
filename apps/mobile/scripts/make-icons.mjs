/**
 * Draw the launcher icons from the mark the app already uses.
 *
 * Tok-Tok had no raster assets at all — the mark exists twice in code and
 * nowhere as a file: as an inline SVG in the web auth layout, and as a row of
 * `View` bars in `components/brand.tsx`. Neither can be handed to Android,
 * which wants PNGs. Rather than invent a new logo, this redraws the same
 * glyph — microphone body, flanking waveform bars, stand — at icon sizes, in
 * the same accent-tile-with-white-mark treatment the `Wordmark` component
 * uses.
 *
 * Run it when the mark or the palette changes:
 *
 *     node scripts/make-icons.mjs
 *
 * Checked-in output, deliberately: an icon that only exists after someone
 * remembers to run a script is an icon that goes missing from a clean clone.
 */

import { mkdir, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import sharp from 'sharp';

const here = dirname(fileURLToPath(import.meta.url));
const assets = join(here, '..', 'assets');

// From `packages/tokens`. Repeated rather than imported because this script
// runs before anything is built, and two colour literals are cheaper than a
// build dependency.
const ACCENT = '#B0570C';
const WHITE = '#FFFFFF';

/**
 * The mark, on a 24-unit grid.
 *
 * The same drawing as the web auth layout: the upright is the microphone,
 * the four short bars either side are the waveform it is hearing, and the
 * cradle and post beneath are its stand. The bars are held at 65% so the
 * microphone reads first — Android keeps the alpha channel for themed icons,
 * so that survives monochrome too.
 *
 * One number differs from the web copy. There the cradle is `a5 5` and the
 * post runs 19→21, which puts the post *inside* the bowl: at 20px it is a
 * hairline nobody sees, but blown up to 1024 the stand disappears and leaves
 * a stray dot in the cradle. A radius of 6 makes the bowl shallower so the
 * post clears it and the stand reads as a stand.
 */
const glyph = (stroke) => `
  <g fill="none" stroke="${stroke}" stroke-width="2" stroke-linecap="round">
    <path d="M12 3v10" />
    <path d="M8 6v4M16 6v4M4 9v2M20 9v2" opacity="0.65" />
    <path d="M7 16a6 6 0 0 0 10 0M12 19v3" />
  </g>`;

/** The glyph centred on a square canvas, scaled to `fraction` of its width. */
function centred(size, fraction, stroke) {
  const drawn = size * fraction;
  const offset = (size - drawn) / 2;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
    <g transform="translate(${offset} ${offset}) scale(${drawn / 24})">${glyph(stroke)}</g>
  </svg>`;
}

const png = (svg, file) =>
  sharp(Buffer.from(svg)).png().toFile(join(assets, file)).then(() => console.log('wrote', file));

await mkdir(assets, { recursive: true });

// The icon proper: full-bleed accent, white mark. Square — Android applies
// its own mask, and iOS rounds the corners itself.
await png(
  `<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
    <rect width="1024" height="1024" fill="${ACCENT}" />
    <g transform="translate(236 236) scale(${552 / 24})">${glyph(WHITE)}</g>
  </svg>`,
  'icon.png',
);

// The adaptive foreground is masked to the central 66% by the launcher, and
// parallaxes within that. 44% keeps the mark clear of every mask shape any
// OEM ships, including the aggressive circles.
await png(centred(1024, 0.44, WHITE), 'adaptive-icon.png');

// Android 13 themed icons recolour a single layer, so this one is drawn in
// flat white and tinted by the system. Same geometry as the foreground, so a
// themed launcher and a normal one show the mark at the same size.
await png(centred(1024, 0.44, WHITE), 'adaptive-icon-monochrome.png');

// The splash mark repeats the `Wordmark` treatment — an accent tile with the
// mark in white — because that is what the app opens into. A bare accent
// glyph would vanish against the light splash background and glare against
// the dark one; the tile reads on both.
await png(
  `<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
    <rect x="212" y="212" width="600" height="600" rx="150" fill="${ACCENT}" />
    <g transform="translate(362 362) scale(${300 / 24})">${glyph(WHITE)}</g>
  </svg>`,
  'splash-icon.png',
);
