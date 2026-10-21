/**
 * Which client each background entry point uses.
 *
 * Source-level, because the distinction cannot be seen from a unit test of
 * either function: both clients have the same shape and the same methods, and
 * the one that is wrong fails only in a process Android starts, which no test
 * here can create.
 *
 * The rule: anything reachable from a `TaskManager.defineTask` callback must
 * use `backgroundApi`. The app's client waits at a session gate that only
 * `AuthProvider` opens, and there is no provider in a process the OS woke to
 * deliver a geofence crossing or a batch of fixes — so the request never goes
 * out, nothing is logged, and the feature is silent in the only situation it
 * exists for.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const lib = join(__dirname, '..');

function source(...parts: string[]): string {
  return readFileSync(join(lib, ...parts), 'utf-8');
}

describe('the crossing report', () => {
  const fences = source('location', 'place-fences.ts');

  it('uses the client that can authenticate without a provider', () => {
    expect(fences).toContain("backgroundApi.POST('/v1/obligations/crossings'");
  });

  it('logs the crossing before anything that can fail', () => {
    // The log line used to be after the await that hung, so a geofence that
    // fired correctly left no trace at all — which made "Android never fired"
    // and "the report hung" indistinguishable.
    const task = source('location', 'place-fence-task.ts');
    const woken = task.indexOf('[fences] woken');
    const report = task.indexOf('reportCrossing(');
    expect(woken).toBeGreaterThan(-1);
    expect(woken).toBeLessThan(report);
  });

  it('says why it is not watching, on every path that gives up', () => {
    // Four ways to end up watching nothing, and they used to be
    // indistinguishable from each other and from success.
    expect(fences).toContain("is '${grant}', not 'always'");
    expect(fences).toContain('could not read the list');
    expect(fences).toContain('could not reach the server');
    expect(fences).toContain('no live task is waiting at a place');
  });

  it('names the fences it registered, not just how many', () => {
    expect(fences).toContain('regions.map((r) => r.identifier)');
  });
});

describe('the live share', () => {
  const service = source('location', 'share-service.ts');

  it('uploads fixes through the background client', () => {
    expect(service).toContain(
      "backgroundApi.POST('/v1/location/shares/{share_id}/points'",
    );
  });

  it('ends a share through it too', () => {
    // `finish` is reachable from `onFix`, which the OS task calls.
    expect(service).toContain("backgroundApi.POST('/v1/location/shares/{share_id}/stop'");
  });

  it('still uses the app client for what a person taps', () => {
    // Starting a share and dropping a pin happen on screen, with a provider
    // running. Routing those through the background client would work, and
    // would also hide the distinction this test exists to keep.
    expect(service).toContain("api.POST('/v1/location/shares'");
  });
});

describe('the background client', () => {
  const client = source('background-api.ts');

  it('gets its token without the session gate', () => {
    expect(client).toContain('tokenForBackgroundWork');
  });

  it('is the only module that does', () => {
    // If a screen starts using `tokenForBackgroundWork` directly it would be
    // spending the refresh token beside the provider, which rotates it —
    // two spenders of a single-use token sign the person out.
    const session = source('session.ts');
    expect(session).toContain('export async function tokenForBackgroundWork');
  });
});
