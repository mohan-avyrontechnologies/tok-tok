# Tok-Tok

An AI voice-routed chat platform. You speak in your own language, and Tok-Tok
works out who the message is for and delivers it there.

**Status: P7 — voice routing, end to end.** Hold the microphone, say a thought
and who it is for, and the message arrives there. Recording, transcription,
intent extraction, recipient resolution, confirmation and delivery are now one
flow with an undo window on the end. Recognition, synthesis and translation
still run through stub adapters until real credentials exist — the seams are
real, the vendors are not yet, and with no engine configured the panel asks for
typed words rather than passing placeholder text off as heard speech.

---

## Architecture in one paragraph

One backend, three eventual clients. **No product logic lives in the web app** —
Next.js renders and calls an API; it never owns a database query, a permission
check or an AI call. FastAPI serves REST `/v1` and Socket.IO from a single ASGI
application, so both protocols share a process and one authentication path. When
the Android and iOS apps arrive they become new consumers of the same contract
rather than a second implementation of the same product.

```
apps/web  ──┐
(later)     ├──▶  FastAPI + Socket.IO  ──▶  Postgres · Redis · S3 · ARQ workers
apps/mobile ┘          (services/api)              └──▶  ASR · Claude · TTS · FCM
```

## Layout

```
apps/web            Next.js 15 · React 19 · Tailwind v4
services/api        FastAPI · REST + Socket.IO on one ASGI app
  toktok/modules/     one package per capability (13 of them)
  toktok/core/        framework-free domain logic — no FastAPI import
  toktok/providers/   Protocol + one adapter per vendor
  toktok/db/          SQLAlchemy models and session
  toktok/realtime/    socket server and the event contract
services/worker     ARQ consumers for the async AI pipeline
packages/tokens     design tokens → CSS vars (web) and JS objects (native)
packages/api-client generated TypeScript REST client
packages/contracts  generated socket types and event names
infra/              docker-compose and Alembic migrations
```

`core/` and `providers/` are the two boundaries worth defending. Nothing in
`core/` may import FastAPI, and nothing outside `providers/` may import a vendor
SDK — that is what keeps the domain testable and the vendors swappable.

## Running it

Prerequisites: Docker, Node 22+, Python 3.11+ (3.12 recommended), and `uv`
(`pip install --user uv`; invoke as `python -m uv` if it is not on PATH).

```bash
cp .env.example .env          # defaults match the compose file — no edits needed
npm install                   # JS workspace
python -m uv sync --all-packages   # Python workspace

npm run infra:up              # postgres · redis · minio · mailpit
npm run db:migrate            # apply migrations

npm run build --workspace @toktok/tokens   # tokens must build before the web app
npm run generate              # regenerate the TS client from the Python models
```

### Running the two services

The frontend and the backend are separate services and always have been. They
share nothing but the HTTP and Socket.IO contract, which is exactly what makes
the mobile apps a drop-in later. Run each in its own terminal and restart
either without touching the other:

```bash
npm run dev:api        # FastAPI  -> http://localhost:8000  (docs at /docs)
npm run dev:worker     # ARQ consumers
npm run dev:web        # Next.js  -> http://localhost:3000
```

The frontend finds the backend through `apps/web/.env.local`
(`NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_WS_URL`) — Next.js reads env from its own
directory, not the repository root, so copy `apps/web/.env.example` there.

The backend's `TOKTOK_CORS_ORIGINS` must list the frontend's origin exactly.
It is deliberately a short allowlist rather than `*`, because the session
cookie is sent with credentials and a wildcard would let any page on the
machine use it.

**If port 3000 is already taken**, Next.js quietly starts on the next free
port. Local development accepts any `localhost` origin for exactly this
reason — otherwise every request fails with a bare `ERR_FAILED` that says
nothing about CORS being the cause. Staging and production keep the strict
allowlist, where the origin genuinely is a security boundary.

`GET /ready` reports Postgres, Redis and object storage individually and returns
503 if any is down, so a load balancer and a deploy gate both see the failure.

### Everyday commands

| Command | What it does |
| --- | --- |
| `npm run py:test` | pytest (set `TOKTOK_TEST_INFRA=1` to include integration tests) |
| `npm run py:lint` / `py:format` | Ruff |
| `npm run py:typecheck` | mypy, strict |
| `npm run typecheck` | TypeScript across every workspace |
| `npm run generate` | regenerate the client from the Pydantic models |
| `npm run generate:check` | fail if the committed client is stale (CI runs this) |
| `npm run db:revision -- "message"` | autogenerate a migration |
| `npm run infra:reset` | tear down infra **and delete its volumes** |
| `npm run api:lan` | the API on `0.0.0.0`, so a phone on the same Wi-Fi can reach it |
| `npm run mobile:build:apk` | EAS release APK for Android (see below) |

## Building an installable Android APK

`apps/mobile` runs in Expo Go for day-to-day work. To put Tok-Tok on a phone
that has no development server attached, EAS builds a release APK:

```
cd apps/mobile
npx eas-cli login          # once
npx eas-cli init           # once, writes the project id into app.json
npm run build:apk          # or: npx eas-cli build --platform android --profile preview
```

EAS builds in the cloud and hands back a download link and a QR code. Install
the `.apk` directly — nothing goes near the Play Store.

Two profiles, both producing APKs rather than the AAB the Play Store would
want:

| Profile | Backend |
| --- | --- |
| `preview` | `EXPO_PUBLIC_API_URL` pinned in `eas.json` — a laptop on the LAN |
| `production` | `EXPO_PUBLIC_API_URL` you supply — a deployed, ideally HTTPS, URL |

Neither sets a release `channel`, because `expo-updates` is not installed and
a channel without it configures nothing. Bump `android.versionCode` in
`app.json` by hand when you want an upgrade rather than a reinstall; the same
code reinstalls fine over itself.

### The backend address is the whole problem

A development build defaults to `10.0.2.2:8000`, the Android emulator's alias
for the host's loopback. An installed APK on a real phone resolves that to
nothing, and the failure looks like a spinner and a network error rather than
a misconfiguration.

So `app.config.ts` refuses to build one. Any EAS build outside the
`development` profile must set `EXPO_PUBLIC_API_URL`, and the value may not
be a loopback address:

```
Tok-Tok: EXPO_PUBLIC_API_URL is http://localhost:8000, which is an address
that only means "this same device". Installed on a phone it reaches nothing.
```

That is a build-time failure with a sentence attached, which is cheaper than
the same discovery made on a phone twenty minutes later.

Pointing the APK at a laptop on the same Wi-Fi takes two things: the LAN
address in `eas.json`, and a backend actually listening on it —
`npm run api:lan` binds `0.0.0.0`, where the default `npm run api:dev` binds
`127.0.0.1` and is unreachable from anywhere else. A DHCP lease moves, so
check the address still matches before blaming the app.

Android has blocked plain HTTP since API 28. When the configured URL is
`http://`, the build grants the cleartext permission; point it at `https://`
and the APK carries no such permission at all.

### What is in the APK

Only two values are baked in — the API and websocket URLs, both `EXPO_PUBLIC_`
and both public by nature. Every vendor key stays on the server, which is
where the ASR, LLM and translation adapters live. An `EXPO_PUBLIC_` variable
is inlined into the JavaScript bundle in readable form, so nothing secret may
ever use that prefix.

### Notifications that arrive with the app closed

Two mechanisms, and they are not alternatives.

**Local alarms** are scheduled on the phone by `lib/alarms.ts` for every future
reminder, held by Android's alarm manager. They fire with the app killed, the
network down and the server unreachable, because nothing outside the device is
involved.

**Firebase push** is what the device could not have scheduled: a message
arriving while the app is closed, and a reminder created on another device
while this phone was asleep. It needs configuration on both sides, and without
it the app still works — reminders still ring, messages simply wait until the
app is next opened.

On the **device**, put Firebase's `google-services.json` (Firebase console ->
Project settings -> Your apps -> Android, package `com.toktok.app`) in
`apps/mobile/`. It is gitignored; for EAS builds upload it once with

    eas secret:create --scope project --name GOOGLE_SERVICES_JSON       --type file --value ./google-services.json

and reference it from the build profile. `app.config.ts` wires it in when it is
present and prints a warning naming what will not work when it is not.

On the **server**, the worker sends. Set `TOKTOK_PUSH_DRIVER=firebase` and
`TOKTOK_FIREBASE_CREDENTIALS` to the service account key from the *same*
Firebase project (Project settings -> Service accounts -> Generate new private
key) — that is a different file from `google-services.json`, and supplying the
wrong one is the usual first mistake. The value is accepted as raw JSON, as a
path, or base64-encoded; use base64 wherever a dashboard textarea would reflow
the newlines inside `private_key`, because a PEM with its line breaks gone will
not parse and the error says nothing about why.

Push goes only to people who are **not** currently connected — someone with the
app open already got the socket event, and a system notification on top of the
in-app banner is noise. Muted conversations are skipped. A reminder that both
rings locally and arrives over the network uses the reminder's id as the
notification tag on both paths, so Android replaces rather than stacks it.

### Icons

There were no raster assets; the mark existed only as inline SVG on the web
and as `View` bars in `components/brand.tsx`. `npm run icons --workspace
@toktok/mobile` redraws the launcher icon, adaptive foreground, Android 13
monochrome layer and splash mark from the same geometry. The output is
committed, because an icon that only appears after someone remembers to run a
script is an icon that goes missing from a clean clone.

## How the two languages stay in sync

The backend is Python and the clients are TypeScript, so types cannot simply be
imported across the boundary. They are **generated** instead:

1. Pydantic models are the source of truth.
2. FastAPI emits OpenAPI 3.1; socket payloads export as JSON Schema (they never
   appear in the OpenAPI document, because they are not HTTP).
3. `npm run generate` turns both into TypeScript under
   `packages/*/src/generated/`.

Generated files are never hand-edited, and CI runs `generate:check`, which fails
if regeneration would produce a diff. A field renamed on the server without
regenerating breaks the build rather than production.

## Decisions taken without you

You approved P0 before answering the five open questions, so these are the
defaults in place. Each is cheap to change now and stated here so none of them
becomes an accident:

- **Languages** — `en-IN`, `hi-IN`, `te-IN` seeded in `TOKTOK_SUPPORTED_LANGUAGES`.
  Nothing depends on the list yet; P6 turns it into a real registry.
- **Sign-in** — email and password, with Argon2id hashing and a 10-character
  minimum. The schema supports email *or* phone behind a check constraint, so
  phone OTP fits later without a migration.
- **Hosting** — nothing assumes a platform. Compose locally, and the API,
  worker and web app are three ordinary processes.
- **AI providers** — every provider defaults to a stub adapter, so the whole
  stack runs with no vendor keys. Real adapters arrive with P5.
- **Encryption** — the design assumes the server can read message content,
  because transcription and understanding require it. This rules out end-to-end
  encryption in the Signal sense. Raise it now if that is not acceptable; it is
  close to a rewrite later.

A shared-environment guard refuses to start with the placeholder JWT secret,
a secret under 32 characters, or debug enabled when `TOKTOK_ENV` is `staging`
or `production`.

## How sessions work

Access tokens are short-lived (15 minutes) and live only in a JavaScript
variable — never localStorage, never a readable cookie. The long-lived refresh
token is delivered differently per platform, in exactly one place
(`_respond` in `toktok/modules/auth/router.py`):

- **Web** gets an httpOnly cookie scoped to `/v1/auth`. The page cannot read
  it, so a script injected into the app can act while it runs but cannot walk
  away with a durable session.
- **Native** gets the token in the response body and stores it in the platform
  keychain, because there is no cookie jar we control.

Refresh tokens rotate: presenting one revokes it and issues a replacement.
Three cases are distinguished, and the difference matters:

| What came back | Meaning | What happens |
| --- | --- | --- |
| A token revoked by signing out | A stale client retrying | Rejected. Other sessions untouched. |
| A rotated token, within 15s | Two of the user's own requests raced | Rejected. Other sessions untouched. |
| A rotated token, after 15s | Stolen token or cloned device | **Every session for that user ends.** |

The middle row exists because a client can honestly race itself — React
StrictMode double-invokes effects, two tabs restore at once, a request times
out and retries. Without the grace window, a user's own app signs them out of
every device. The web client also single-flights its refresh so concurrent
callers share one request.

## How messages stay consistent

Three properties carry the whole chat surface, and each is enforced in one
place:

**Sequences are gapless and unique per conversation.** `seq` is what clients
sync against, so a duplicate means someone sees a message twice and a hole
means someone misses one forever. Assignment is a single atomic
`UPDATE … SET last_seq = last_seq + 1 RETURNING`, which takes a row lock — not
a read followed by a write, which hands two concurrent senders the same number.

**Send is idempotent.** The client mints the message id (a ULID) before
sending and reuses it on every retry, so a message that may or may not have
arrived can be retried safely down either the socket or the HTTP fallback.

**Catching up is one query.** A client returning from offline asks
`GET /v1/conversations/{id}/messages?after_seq=N` and replays exactly the gap.
The web client merges history, live pushes and its own optimistic sends by id,
so overlapping sources cannot produce duplicates.

Deletes are soft for the same reason: removing the row would leave a hole in
every client's sync position.

Presence and typing live in Redis with a TTL, never in Postgres — a pod that
dies without running its disconnect handlers cannot leave someone shown as
online forever, because the entry simply expires.

## Groups

Three rules are worth knowing because they are easy to get subtly wrong:

- **An admin cannot remove a peer or the owner.** Rank must be *strictly*
  greater. Two admins who can each remove the other turn a disagreement into
  a race, and an admin removing the owner would leave a group nobody can
  manage.
- **Ownership never disappears.** When an owner leaves, it passes to the
  longest-standing admin, or failing that the longest-standing member.
  Transfers demote the old owner in the same statement, so there is never a
  moment with two owners.
- **Roles are the owner's alone to hand out**, and the owner cannot demote
  themselves — that is a transfer, which is a deliberate separate action.

Invite links are bounded on three axes (expiry, use count, revocation),
because a link that gets forwarded once otherwise lives forever. Every failure
to join returns the same message, so a stranger cannot use the error to learn
that a group exists.

### System messages are structured, not prose

When someone is added or a group is renamed, the timeline records
`{"event": "members_added", "actor_id": …, "target_ids": […]}` — never a
sentence. Storing "Abhilash added Uday" in English would make it impossible to
show that line in Telugu to a Telugu reader, which is the whole point of this
product. The client renders the event in the reader's own language; the same
database row reads differently for different members of the same group.

## Files

Bytes never pass through the API. An upload is three steps:

1. The client asks for a **ticket**. We check the type and size it *claims*,
   mint a storage key it does not get to choose, and return a presigned POST.
2. The client uploads **straight to storage**.
3. The client sends a message naming the key. The server then **asks storage
   what is actually there** and validates that.

Step 3 is the one that must not be skipped: a client that claimed a 2 KB PNG
in step 1 can still have uploaded a 40 MB executable in step 2. Everything
step 1 was told is a claim; only `head_object` is evidence.

Types are an **allowlist**, never a blocklist — a blocklist is a promise to
have thought of every dangerous format in advance, which nobody can keep. SVG
is excluded on purpose: it is a document that can carry script, not an inert
picture.

Because the server builds the storage key as
`conversations/{conversation}/{uploader}/…`, checking that an upload belongs
to the caller is structural rather than a lookup that could be wrong. Download
links are presigned and therefore bearer tokens for the object, so they are
only issued to members of the conversation the file was sent to — thumbnails
included, since a preview is still the picture.

Thumbnails are generated by the worker out of band. A picture that arrives
without one is still a picture, so the download endpoint falls back to the
original until the worker has run.

### Voice notes

The recording waveform is drawn from a real `AnalyserNode`, not random bars.
That matters beyond honesty: when someone holds the microphone and sees the
bars respond to their own voice, they know it is listening — and when the bars
stay flat, they know the microphone is muted before they have said a sentence
into nothing. The same peaks are downsampled and stored, so the recipient's
playback waveform is the shape of what was actually said.

A recording is a voice note; an audio file someone attaches is a file. Only
the former carries a duration and a waveform.

## Voice routing

    transcribe -> extract intent -> resolve recipients -> confirm -> deliver

**Nothing is delivered to someone the speaker did not clearly name.** Every
stage that cannot be certain hands the decision back, and the evidence behind
each decision is written down so a misroute can be explained rather than
guessed at.

### The resolver

`toktok/core/resolver.py` is pure — no database, no network, no framework —
which is what makes its accuracy a measured number rather than an impression.
Five signals, each catching a different failure:

| signal | catches |
| --- | --- |
| exact | the name as typed, after normalising away honorifics |
| phonetic | what it sounds like, compared *across scripts* |
| fuzzy | trigram overlap, for slips and half-heard names |
| embedding | semantic nearness, once real embeddings exist |
| prior | who this person actually talks to |

They combine as **strongest evidence carries**, not as a weighted average. A
weighted sum dilutes: someone saying "Mira" for "Meera" is a *perfect*
phonetic match, and averaging it with a poor spelling overlap buries it.

Cross-script matching works by transliterating both sides to a Latin
approximation before comparing. `ఉదయ్` becomes "udy", whose metaphone is
identical to "Uday" — neither is a correct romanisation, but both are
*consistent*, which is all a comparison needs.

The decision is not just "is the best score high". It is also **"is it clearly
ahead of the second"**. Two candidates at 0.9 apiece is the most dangerous
case in the product — maximum confidence and maximum ambiguity at once — so
separation is checked explicitly and two people called Priya always produce a
question.

Groups are never sent to unprompted, however certain the name match. One wrong
word reaches everyone.

### The panel

`POST /v1/ai/transcribe` is deliberately separate from `/v1/ai/route`. The
speaker sees the words before anything is resolved, so a misheard name is
fixable *before* it becomes a delivery rather than after. Contact names and
their stored variants are handed to the recogniser as phrase hints — the
single biggest lever on proper-name accuracy, since "Abhilash" appears in no
general language model.

The interface names its stages — listening, making out the words, working out
who this is for, sending — because those fail differently, and someone who can
see which one is happening can tell "it did not catch my words" apart from "it
does not know that name". When every name resolves, the message sends on its
own and a countdown offers it back; the server tolerates twice the window it
advertises, so a slow network cannot turn a fair undo into a refusal.

### Accuracy

`pytest services/api/tests/test_resolver.py -s` prints the figure. The
evaluation set covers the cases this product actually meets: Telugu and
Devanagari names against Latin records, honorifics, nicknames, surnames only,
mis-hearings, and cases where the correct answer is to decline.

That number covers **name resolution only**. The other half of real accuracy
is how well speech-to-text heard the name in the first place, which cannot be
measured until a real engine and real recordings exist — and which is where
most of the error will actually live.

## Languages

`toktok/core/languages.py` is the registry: one entry per language, holding
everything that differs between them — what to call it, its script, which
speech engine hears it best, which voice reads it back. **Adding a language is
adding an entry**, not editing a list in the settings, a switch in the router
and a dropdown in the web app until the three agree.

Two things deliberately live elsewhere. Whether a language is *enabled* is
deployment's business (`TOKTOK_SUPPORTED_LANGUAGES`), so a language can be
defined and switched off. What a driver name *means* is the provider
registry's business — the registry says "Telugu is best heard by the `sarvam`
driver" without knowing what Sarvam is.

An unrecognised tag **degrades to English rather than raising**. A recogniser
reporting a language we do not speak should produce a readable message, not a
failed request.

`GET /v1/languages` serves the list, so the web app's picker cannot drift out
of step with what the API will accept — and it is deliberately
unauthenticated, because the sign-up form offers a language picker to someone
who does not have an account yet.

### Translation and read-back

A reader can ask for a message in their own language, or ask to have it read
aloud. Both are per-reader and neither happens eagerly: translating every
message on arrival would be a bill per message per reader for something most
people use occasionally.

Translations are cached per message and language — a group message gets opened
by everyone in the group, and paying for the same sentence once per reader buys
the same result N times over. Reading aloud translates first, because reading
Telugu text with an English voice produces something nobody can follow.

## What is not built yet

*Accurate as of the recordings work. This section has been wrong before —
it claimed `admin` and `documents` were empty routers long after they were
1,440 and 679 lines — so it is written against measured sizes rather than
against the plan.*

### Runs on stubs unless configured

Every provider defaults to a stub adapter so the stack runs with no vendor
keys at all. The stubs do not fail; they return placeholder output. That is
the right behaviour for a keyless checkout and a trap in a deployed one, which
is why `render.yaml` now names `TOKTOK_LLM_DRIVER` explicitly rather than
letting it default.

The stub translator *marks* text rather than silently returning it unchanged —
an untranslated message that looks translated is worse than one that admits
it.

Intent extraction falls back to a deliberately conservative rule-based parser
that recognises explicit routing phrases in English, Hindi and Telugu and
declines otherwise. It reads both word orders — "send this to X" puts the
message first, "tell X that …" puts it last — and treats the danda (`।`) as a
full stop, because that is how a sentence ends in Devanagari and Telugu.

### Genuinely empty

Two module packages still contain only a router and a docstring:

- **`audit`** (11 lines). The `audit_log` table exists and nothing writes to
  or reads from it.
- **`realtime`** (12 lines). Socket.IO itself works — see
  `toktok/realtime/server.py`; this is only the HTTP-facing surface.

### Shells that say so

Three web routes are linked from the rail and are honest placeholders, each
explaining what it will be rather than pretending:

- **`/search`** — there is no cross-section search endpoint. Wiring the box to
  `/v1/conversations` and calling it done would be a small lie told on every
  visit.
- **`/notifications`** — the events exist, the reminder sweep emits them and
  push delivers them, but nothing stores them as a readable history.
- **`/settings`** — deliberately thin. Everything configurable lives on the
  profile page already; quiet hours and notification preferences land here
  when they exist.

Android links to none of the three, which is arguably the more honest
treatment of an unbuilt feature.

### Parity gaps between the two clients

- **Web has no push.** No service worker, no Firebase. Messages arriving while
  the tab is closed go unnoticed. Android has both, plus local alarms that
  ring with no server and no network involved.
- **Android has no admin.** There is no admin code in `apps/mobile` at all;
  the panel is web-only.
- **Call import is Android-only** by construction — it is an Android share
  target, and there is nothing to port.

### Known limits rather than omissions

- A recording is capped at about an hour (18 MB), which is what Gemini accepts
  as inline bytes. Longer needs the Files API.
- AMR is refused rather than transcoded. Several OEM dialers record calls in
  it and Gemini cannot read it; converting would mean shipping ffmpeg.
- The worker runs inside the API process (`TOKTOK_RUN_WORKER_IN_API`), because
  Render has no free instance type for a background worker.

See the delivery plan for the full phase breakdown.
