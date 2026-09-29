/**
 * What the app is allowed to claim about recording a cellular call.
 *
 * The native module decides what is possible; these decide what is *said*
 * about it, which is the half that can be wrong in a way nobody notices. A
 * sentence that implies a permission prompt exists, or that trying again
 * might work, sends somebody hunting for a switch Android does not have.
 *
 * `not_privileged` is the answer on every ordinary install, so it gets the
 * most scrutiny here.
 */

jest.mock('call-capture', () => ({ getAvailability: jest.fn() }));

import { describeCallCapture, NOT_PRIVILEGED } from '../call-capture';
import type { CallCaptureAvailability } from '../call-capture';

const availability = (over: Partial<CallCaptureAvailability>): CallCaptureAvailability => ({
  available: false,
  reason: 'not_privileged',
  everPossible: false,
  ...over,
});

describe('a phone that can never record its own calls', () => {
  it('does not offer a button that could never be pressed', () => {
    const state = describeCallCapture(availability({ reason: 'not_privileged' }));

    expect(state.offer).toBe(false);
    expect(state.enabled).toBe(false);
  });

  it('still explains itself rather than the feature just being absent', () => {
    const state = describeCallCapture(availability({ reason: 'not_privileged' }));

    expect(state.explanation).toBe(NOT_PRIVILEGED);
  });

  it('never suggests a setting, a permission or trying again', () => {
    // The failure mode this whole file exists to prevent. There is no runtime
    // prompt for CAPTURE_AUDIO_OUTPUT, no developer option, and no role that
    // grants it — so any sentence hinting otherwise sends somebody looking
    // for something that does not exist.
    expect(NOT_PRIVILEGED).not.toMatch(/try again/i);
    expect(NOT_PRIVILEGED).not.toMatch(/grant|allow permission|enable permission/i);
    expect(NOT_PRIVILEGED).not.toMatch(/settings/i);
  });

  it('points at the route that does work', () => {
    // Being told "no" is only half an answer when there is a way to get the
    // same result.
    expect(NOT_PRIVILEGED).toMatch(/share/i);
    expect(NOT_PRIVILEGED).toMatch(/transcript|summary/i);
  });

  it('says why, in terms of how the app was installed', () => {
    expect(NOT_PRIVILEGED).toMatch(/system software|built into/i);
  });
});

describe('a phone that could, but not right now', () => {
  it('offers the control and leaves it disabled until there is a call', () => {
    const state = describeCallCapture(
      availability({ reason: 'no_active_call', everPossible: true }),
    );

    expect(state.offer).toBe(true);
    expect(state.enabled).toBe(false);
    expect(state.explanation).toMatch(/start or answer a call/i);
  });

  it('says nothing extra when it is simply ready', () => {
    // A screen that always has a sentence to show trains people to stop
    // reading it.
    const state = describeCallCapture(
      availability({ available: true, reason: 'ok', everPossible: true }),
    );

    expect(state.offer).toBe(true);
    expect(state.enabled).toBe(true);
    expect(state.explanation).toBeNull();
  });

  it('distinguishes a privileged phone whose platform still refused', () => {
    // Different from `not_privileged`: the install is privileged and the
    // device declined anyway, which some OEM builds do. Telling that person
    // their app is not a system app would be false.
    const state = describeCallCapture(
      availability({ reason: 'source_unavailable', everPossible: true }),
    );

    expect(state.explanation).toMatch(/does not provide call audio/i);
    expect(state.explanation).not.toBe(NOT_PRIVILEGED);
  });
});

describe('platforms with no such concept', () => {
  it('shows nothing at all rather than an explanation nobody needs', () => {
    // iOS has no call audio API whatsoever. A sentence about Android
    // privileges on an iPhone is noise.
    const state = describeCallCapture(
      availability({ reason: 'unsupported_platform', everPossible: false }),
    );

    expect(state.offer).toBe(false);
    expect(state.explanation).toBeNull();
  });
});
