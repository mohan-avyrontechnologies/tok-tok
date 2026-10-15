# Background location: what we submit to Google Play

Everything here describes behaviour that exists in the code. Where a claim
and the code could drift, the file that decides it is named — a declaration
that stops being true is worse than one that was never made, because the next
review compares the form against a screen recording.

## The form

**Permission requested:** `ACCESS_BACKGROUND_LOCATION`

**Is background location required for the app's core functionality?**
No. Every feature that uses it is opt-in and off by default, and the app is
fully usable without it.

### Which feature requires background location

Three, and each is separately opt-in:

1. **Live location sharing.** A person shares their location into a
   conversation for 15 minutes, 1 hour or 8 hours. The recipients see it move
   on a map. Without background access the share stops the moment the phone
   is pocketed, which is the moment it becomes useful — the sender is
   typically walking or driving to meet the recipient.

2. **Location reminders.** "Remind me when I reach the office", "remind me
   when I leave home". The reminder fires on arriving at or leaving a saved
   place. A geofence that only runs while the app is open is not a geofence:
   nobody holds a phone open on a commute waiting for a reminder about the
   commute.

3. **Location history.** A per-user opt-in that records the person's own
   movements so they can see their own day as a timeline. Off by default,
   and separately gated from both of the above.

### Why foreground-only will not do

For all three the whole value is in the time the app is *not* on screen.
Foreground-only versions of these features are: a share that stops when you
put the phone away, a commute reminder that only fires if you stare at the
app for the commute, and a history with holes wherever the person was doing
something else. We offer the foreground-only versions anyway, to people who
decline — see "What happens when somebody says no".

### Video script

The recording must show, in order:

1. Open Tok-Tok, go to a conversation, tap the attachment button, tap
   **Share location**.
2. **Our own disclosure screen appears before any system dialog.** Read the
   text out: it names the feature and says location is collected even when
   the app is closed or not in use. Show that **Not now** is a real button.
3. Tap **Continue**. The Android foreground prompt appears. Grant
   *While using the app*.
4. Choose **Live, 1 hour**.
5. **A second disclosure appears**, specific to background. Read it out.
   Show **Not now** again.
6. Tap **Continue**. Android opens the settings page for *Allow all the
   time*. Grant it.
7. Return to the conversation. Show the live share banner and the **Stop
   sharing** button.
8. Lock the phone. Show the ongoing notification that says sharing is active.
9. Unlock, tap **Stop sharing**. Show that the banner and the notification
   both go.

The ordering in steps 2, 3, 5 and 6 is enforced by
`apps/mobile/lib/location/permissions.ts`: `mayPrompt` is the only thing that
authorises a platform call, and it returns non-null in exactly two states,
both of which are reachable only through an accepted disclosure.
`lib/__tests__/location-permissions.test.ts` is the test for that.

## The in-app disclosures, verbatim

These strings are the ones Play reviews. They live in
`apps/mobile/components/location/disclosures.tsx` and this file quotes them;
if they diverge, the component is right and this file is stale.

### Before the foreground request

> **Tok-Tok needs your location**
>
> To share where you are in a chat, and to remind you when you reach or leave
> a place.
>
> Your location is only collected while you are using one of these features.
> Nothing is recorded until you turn it on.
>
> [Not now] [Continue]

### Before the background request

> **Keep working when Tok-Tok is closed**
>
> To keep a live share updating after you put your phone away, and to fire
> place reminders while you are on your way, Tok-Tok **collects location data
> even when the app is closed or not in use**.
>
> You can stop a live share at any time, and turn this off in Settings →
> Location.
>
> [Not now] [Continue]

The sentence in bold is the one Play requires verbatim in substance. It is
not behind a link, not in the privacy policy, and not combined with any other
consent.

## What happens when somebody says no

Nothing breaks and nothing nags. Declining is a terminal answer for that
attempt and the app keeps working:

| Grant | What still works |
| --- | --- |
| Denied | Everything except location. No prompts unless the person taps a location feature again. |
| While in use | Drop a pin; share live while the app is open. |
| Allow all the time | All of it. |

The table is `capabilities()` in `permissions.ts`, and the tests assert that
`whenInUse` keeps pins and foreground sharing rather than refusing outright.

A person who declines is not asked again until they next tap something that
needs it.

## Data handling, for the Data safety form

**Collected:** approximate location, precise location.

**Purpose:** app functionality only. Not advertising, not analytics, not
personalisation, not fraud prevention.

**Shared with third parties:** no. Map tiles come from OpenFreeMap, which
receives tile requests — a tile covers roughly a city block and the request
is made by the map view, not by us sending a position anywhere. No location
is transmitted to any analytics or advertising SDK; the app contains none.

**Is collection optional?** Yes. Every location feature is off by default.

**Is data encrypted in transit?** Yes, HTTPS throughout.

**Can users request deletion?** Yes. Settings → Location → Delete all
location data removes every stored point immediately. Retention is also
automatic: 7, 30 or 90 days, defaulting to 7.

**Stored at rest:** on managed Postgres with volume encryption. We do not
claim application-level column encryption, because we do not do it — see the
note in `f3a9d1c04e77_location_places_shares_points_and_consent.py` for why
encrypting the coordinate columns would make the retention sweep and the
timeline unqueryable without buying protection the volume encryption does not
already give.

## The ongoing notification

Android requires a visible, persistent notification whenever a foreground
service holds location, and we show one for the whole duration of a live
share and while history recording is on. It carries a **Stop** action, so the
one-tap off is reachable without opening the app.

## What we deliberately do not do

- No location is read when every location feature is off. There is no
  "collect quietly and decide later": the absence of a settings row *is* the
  off state — see the migration note.
- No background collection for the pin feature, which needs none.
- No selling, sharing or brokering of location data. No third-party SDK in
  the app receives it.
- History is never shared with anybody by default. Sharing it with named
  contacts is a second, separate switch.
