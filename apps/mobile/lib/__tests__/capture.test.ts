/**
 * Naming a photograph so the server recognises it as one.
 *
 * The subject is `@toktok/contracts`, shared by both cameras, tested from
 * here because this is the repository's only jest runner.
 *
 * The failure this guards against is quiet at every step. A capture named
 * without `.jpg` is not an image to `modules/documents/service.py` — the
 * dispatch is `filename.lower().endswith(IMAGE_SUFFIXES)` — so it goes to
 * the text extractor, which finds nothing in a JPEG, and the upload comes
 * back as a document that could not be read. The person is told their photo
 * is unreadable. It was perfectly readable; it was addressed wrongly.
 */

import {
  CAPTURE_EXTENSION,
  CAPTURE_MIME,
  CAPTURE_QUALITY,
  capturedPhotoName,
} from '@toktok/contracts';

/** What `IMAGE_SUFFIXES` in documents/service.py contains. */
const SERVER_IMAGE_SUFFIXES = ['.png', '.jpg', '.jpeg', '.gif', '.webp'];

const AT = new Date(2026, 9, 10, 14, 5, 3); // 10 Oct 2026, 14:05:03 local

describe('the capture constants line up with the server', () => {
  it('uses an extension the server treats as an image', () => {
    expect(SERVER_IMAGE_SUFFIXES).toContain(CAPTURE_EXTENSION);
  });

  it('encodes to the type that extension implies', () => {
    // `image_mime` maps the suffix to what the vision model is told, and
    // falls back to image/png for anything unrecognised. A JPEG announced
    // as a PNG is the quieter half of the same mistake.
    expect(CAPTURE_MIME).toBe('image/jpeg');
  });

  it('keeps quality high enough for small print', () => {
    // People photograph bills and forms here. Over-compression costs a
    // misread digit, which is worse than a slower upload.
    expect(CAPTURE_QUALITY).toBeGreaterThanOrEqual(0.8);
    expect(CAPTURE_QUALITY).toBeLessThanOrEqual(1);
  });
});

describe('capturedPhotoName', () => {
  it('ends with the extension the server looks for', () => {
    expect(capturedPhotoName(AT).endsWith(CAPTURE_EXTENSION)).toBe(true);
  });

  it('passes the server’s own test for an image', () => {
    // The literal check from `is_image`, run against what we produce.
    const name = capturedPhotoName(AT).toLowerCase();
    expect(SERVER_IMAGE_SUFFIXES.some((suffix) => name.endsWith(suffix))).toBe(true);
  });

  it('says when it was taken, in local time', () => {
    expect(capturedPhotoName(AT)).toBe('Photo 2026-10-10 14.05.03.jpg');
  });

  it('pads single digits so the list sorts the way it reads', () => {
    // '2026-1-2' sorts after '2026-10-1' as a string, which puts January
    // after October in a list of filenames.
    expect(capturedPhotoName(new Date(2026, 0, 2, 9, 8, 7))).toBe('Photo 2026-01-02 09.08.07.jpg');
  });

  it('gives two photos taken a second apart different names', () => {
    const first = capturedPhotoName(new Date(2026, 9, 10, 14, 5, 3));
    const second = capturedPhotoName(new Date(2026, 9, 10, 14, 5, 4));
    expect(first).not.toBe(second);
  });

  it('uses no character a filesystem or a URL would object to', () => {
    // It travels as a multipart filename and comes back in a JSON list.
    // Colons are the obvious trap — the natural way to write a time, and
    // not allowed in a filename on Windows.
    expect(capturedPhotoName(AT)).not.toMatch(/[:/\\?%*|"<>]/);
  });

  it('is only one dot deep, so the suffix is unambiguous', () => {
    // `rsplit(".", 1)` is how `image_mime` finds the suffix. A name like
    // `Photo 10.10.2026.jpg` still ends correctly, but a name ending in a
    // stray dot would not.
    const name = capturedPhotoName(AT);
    expect(name.endsWith('.')).toBe(false);
    expect(name.split('.').pop()).toBe('jpg');
  });
});
