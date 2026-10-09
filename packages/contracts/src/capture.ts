/**
 * Naming a photograph taken inside the app.
 *
 * Shared because the rule is not about either platform — it is about what
 * the server does with the name it is given, and both cameras have to get
 * that right in the same way.
 *
 * ## Why the extension is load-bearing
 *
 * `modules/documents/service.py` dispatches on the filename, not on the
 * upload's content type:
 *
 *     IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
 *     def is_image(filename): return filename.lower().endswith(IMAGE_SUFFIXES)
 *
 * So a capture named `photo` or `capture-1760000000` is not an image as far
 * as the pipeline is concerned: it goes to the text extractor, which finds
 * nothing readable in a JPEG, and comes back as a document that could not
 * be read. Nothing in that failure mentions the name.
 *
 * `image_mime` then maps the suffix to the type the vision model is told,
 * and **defaults to `image/png`** for anything it does not recognise. A
 * JPEG announced as a PNG is the second, quieter half of the same mistake.
 *
 * ## Why a readable timestamp
 *
 * The name survives into the Documents list and is the only thing
 * distinguishing one photograph from another there. `IMG_0001` from a
 * counter that resets, or a millisecond epoch, are both worse than the
 * moment it was taken.
 */

/** The type both cameras encode to, and the one the suffix below implies. */
export const CAPTURE_MIME = 'image/jpeg';

/**
 * The extension that makes the server treat the upload as a photograph.
 *
 * `.jpg` rather than `.jpeg`: both are in `IMAGE_SUFFIXES` and both map to
 * `image/jpeg`, so this is only a matter of which looks less like a
 * filename nobody chose.
 */
export const CAPTURE_EXTENSION = '.jpg';

/**
 * JPEG quality for a captured page.
 *
 * Tuned for the thing people actually photograph here — a bill, a form, a
 * page of notes — where the cost of too much compression is a model
 * misreading a digit, and the cost of too little is a slow upload on a
 * phone's data. High enough that small print survives.
 */
export const CAPTURE_QUALITY = 0.9;

/** Two digits, because a filename with `2026-10-9` in it sorts wrongly. */
function pad(value: number): string {
  return String(value).padStart(2, '0');
}

/**
 * What to call a photograph taken at this moment.
 *
 * Local time on purpose: this name is read by the person who took it, and
 * "the photo I took at half past two" is how they will look for it. The
 * date is written big-endian so the list sorts the way it reads.
 *
 * @param takenAt Passed in rather than read from the clock, so the caller
 *   owns the time and this stays a pure function worth testing.
 */
export function capturedPhotoName(takenAt: Date): string {
  const stamp =
    `${takenAt.getFullYear()}-${pad(takenAt.getMonth() + 1)}-${pad(takenAt.getDate())}` +
    ` ${pad(takenAt.getHours())}.${pad(takenAt.getMinutes())}.${pad(takenAt.getSeconds())}`;
  return `Photo ${stamp}${CAPTURE_EXTENSION}`;
}
