/**
 * The permission a place reminder cannot work without, and who asks for it.
 *
 * ## What was wrong
 *
 * Nothing in the place-reminder path had ever asked for background location.
 * Saving a place asks for foreground — a fix taken while somebody watches
 * the screen needs no more — and choosing "when I leave Home" asked for
 * nothing at all. The only background ask in the app was in the live-share
 * sheet, reached from a chat.
 *
 * So the feature could not work for anybody who had not happened to start a
 * live share and accept the stricter ask. `syncFences` read the grant, found
 * `whenInUse`, correctly registered nothing, and stopped — while the task
 * said "Reminds you · When I leave Home" and the Places screen said "1
 * waiting here". Confirmed on the device: `ACCESS_BACKGROUND_LOCATION:
 * granted=false`, with no `USER_SET` flag. Never granted, never asked.
 *
 * ## What is checked here
 *
 * The machine already has tests (`location-permissions.test.ts`). These are
 * about the two things that were missing: that the geofence capability
 * genuinely requires `always`, and that the two screens where a place
 * reminder is set now ask for it and say when they have not got it.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  capabilities,
  mayPrompt,
  needsBackground,
  reduceConsent,
  IDLE_CONSENT,
} from '@/lib/location/permissions';

describe('what a geofence needs', () => {
  it('is not available on foreground permission alone', () => {
    // The check `syncFences` makes. If this ever passes with `whenInUse`,
    // fences would be registered that cannot fire from a pocket — which is
    // every fence.
    expect(capabilities('whenInUse', true).has('geofence')).toBe(false);
    expect(capabilities('always', true).has('geofence')).toBe(true);
    // And the fact that drives all of it, stated on its own.
    expect(needsBackground('geofence')).toBe(true);
  });

  it('is unavailable when location services are off, however it was granted', () => {
    expect(capabilities('always', false).has('geofence')).toBe(false);
  });
});

describe('asking for it', () => {
  it('discloses before the system is allowed to prompt', () => {
    const begun = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'geofence',
      grant: 'undetermined',
    });

    expect(begun.step).toBe('discloseForeground');
    expect(mayPrompt(begun)).toBeNull();
  });

  it('goes on to the background ask once foreground is held', () => {
    // The step that decides whether this feature can ever work. A flow that
    // stopped at `ready` here would be the bug again: foreground granted,
    // nothing watched, nothing said.
    const begun = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'geofence',
      grant: 'whenInUse',
    });

    expect(begun.step).toBe('discloseBackground');
    const accepted = reduceConsent(begun, { type: 'accept' });
    expect(mayPrompt(accepted)).toBe('background');
  });

  it('asks nothing when it is already allowed all the time', () => {
    const begun = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'geofence',
      grant: 'always',
    });

    expect(begun.step).toBe('ready');
    expect(mayPrompt(begun)).toBeNull();
  });
});

describe('the two screens that set a place reminder', () => {
  const root = join(__dirname, '..', '..');
  const row = readFileSync(
    join(root, 'components', 'obligations', 'remind-where.tsx'),
    'utf-8',
  );
  const places = readFileSync(join(root, 'components', 'places-settings.tsx'), 'utf-8');

  it('both ask for the permission', () => {
    expect(row).toContain('usePlaceConsent');
    expect(places).toContain('usePlaceConsent');
  });

  it('the row says when a trigger is set but nothing is watching', () => {
    // "Reminds you · When I leave Home" on a phone that is watching nothing
    // is a promise the app is in no position to keep.
    expect(row).toContain('Not watching yet');
  });

  it('the places screen says it too', () => {
    // It said "1 waiting here" while watching nothing. Every word true, the
    // conclusion false.
    expect(places).toContain('Place reminders are not running');
  });

  it('asks only through the machine, never the platform directly', () => {
    // `requestBackgroundPermissionsAsync` reached from a screen would be a
    // prompt with no disclosure in front of it, which is both a policy
    // violation and the thing `reduceConsent` exists to make impossible.
    for (const source of [row, places]) {
      expect(source).not.toContain('requestBackgroundPermissionsAsync');
      expect(source).not.toContain('requestBackground(');
    }
  });

  it('registers the fences as soon as the permission is granted', () => {
    // Rather than waiting for the next foreground: the person granted it in
    // order to make a reminder work, for a place they may be standing in.
    const consent = readFileSync(
      join(root, 'components', 'location', 'place-consent.tsx'),
      'utf-8',
    );
    expect(consent).toContain('void syncFences()');
  });
});
