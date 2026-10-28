# Tok-Tok Master Feature Verification Document

**Generated from codebase inspection at commit `44d6ed3` (unpushed; `origin/main` is at `4ebdeea`).**

This document does **not** assert that anything works. It records what the code
says a feature should do, and separates that from evidence that it does.

## Status vocabulary

| Mark | Meaning |
|---|---|
| ✅ VERIFIED | Manually exercised by a person and observed to work |
| 🔵 CODE EXISTS, NOT VERIFIED | Implemented and typechecked; no human has used it |
| 🟢 AUTOMATED TESTED | Covered by the suite — proves the logic, **not** the real-world behaviour |
| 🟣 PRODUCTION NOT VERIFIED | Works locally; never observed on the deployed stack |
| ⚠️ PARTIAL | Some of it exists, some does not |
| ❌ BROKEN | Known to fail |
| 🔴 MISSING | Not implemented |
| 🟡 PLATFORM DEPENDENT | Outcome depends on device, OEM or install method |
| ❓ UNKNOWN | Needs a manual test to establish |

**A passing test is not a verification.** The suite proves the code does what
the code was written to do. It cannot prove a microphone captures sound, a
notification arrives, or a transcript is accurate.

---

# 0. PRODUCT PURPOSE

Tok-Tok is a personal assistant built around conversation. From the codebase,
it does seven things:

1. **Communicate** — direct and group chat with voice messages, attachments and
   translation (`modules/messages`, `modules/conversations`).
2. **Remember conversations** — every message is read by a commitment engine
   that records what it found, including nothing (`modules/assist`,
   `message_intents`).
3. **Track promises** — when somebody commits to something, it records who
   promised what to whom and by when, and creates a reminder before the
   deadline and a follow-up after it (`assist/service.py`).
4. **Track replies owed** — when somebody is asked a question, it watches for
   an answer and nudges after three hours (`reply_watches`).
5. **Manage reminders** — natural-language creation, eight types, recurrence,
   timezone-aware, swept once a minute (`modules/reminders`).
6. **Understand documents and images** — upload, chunk, embed, and answer
   questions grounded in the source (`modules/documents`, pgvector).
7. **Record interactions** — meetings via microphone, calls via import or (on
   privileged installs) direct capture, then transcript → speakers → summary →
   key points → action items (`modules/recordings`).

An eighth thing it does *not* do: place calls. There is no WebRTC, no VoIP, no
telephony origination anywhere in the codebase.

---

# 1. COMPLETE ARCHITECTURE

## Web — `apps/web`
Next.js 16.3.5, React 19, TanStack Query v5, socket.io-client. App Router with
route groups `(app)` and `(auth)`. 15 routes. State is React hooks plus
TanStack Query; there is no Redux/Zustand. API access goes through
`@toktok/api-client`, generated from the server's OpenAPI — a renamed server
field breaks the web build.

## Android — `apps/mobile`
Expo SDK 57, React Native 0.86, Expo Router (five tabs + hidden routes),
Reanimated 4. Secure storage via `expo-secure-store` (refresh token in
Keystore; access token in a module variable only). Notifications via
`expo-notifications` + Firebase. Realtime via socket.io-client.

**Native modules:** `expo-audio` (recording/playback), `expo-share-intent`
(share sheet), and one local module, `call-capture` (§16B) — **Kotlin, never
compiled.**

## Backend — `services/api`
FastAPI + Uvicorn, Pydantic v2. All routes under `/v1`. 16 module packages,
mounted by one `include_router` loop in `api/v1.py`. Auth is JWT (HS256) with
rotating refresh tokens; passwords are argon2. Errors flow through one shape
(`{code, message}`) via `api/errors.py`.

## Database — Neon PostgreSQL
SQLAlchemy 2.0 async + asyncpg. **21 tables, 12 migrations**, head
`e5a42690a5f1`. `alembic check` reports **no drift**. Extensions: `vector`
(embeddings), `pg_trgm` and `unaccent` (name matching), created by
`scripts/prestart.py` on boot.

## Infrastructure
Redis for the arq queue, the Socket.IO manager and rate limiting. S3-compatible
object storage (MinIO locally). Render hosts API and web; Neon hosts Postgres.
**The worker runs inside the API process** (`TOKTOK_RUN_WORKER_IN_API=true`) —
Render has no free worker tier.

## AI
Adapter layer in `providers/` with a stub twin for every provider, so the stack
runs keyless. **Gemini** (`google.py`) — audio transcription with diarisation,
image reading, embeddings, structured extraction. **Claude** (`anthropic.py`) —
intent extraction. **Sarvam** — Indian-language ASR. **Firebase** — push.

## How they communicate
```
Android/Web ──REST /v1──> FastAPI ──> Postgres
     │                        │
     └──Socket.IO──> Redis <──┴──enqueue──> arq worker ──> AI providers
                                                  │
Object storage <──presigned PUT (direct, never through the API)──┘
```

---

# 2. APP LAUNCH / INITIALIZATION

**Web:** `app/layout.tsx` → `providers.tsx` → auth restore → route group
decision. **Android:** `app/_layout.tsx` — `ShareIntentProvider` outermost,
then `GestureHandlerRootView` → `SafeAreaProvider` → `AuthProvider` →
`SocketProvider` → `AlertsProvider` → `RootNavigator`.

Android launch is deliberately non-blocking: the splash screen is **not** held
for the session check. Instead `session.ts` holds a *gate* that requests wait
on, so the app opens instantly and the lists fill in. A failed refresh opens
the gate anyway — a gate that never opens hangs the app silently for ever.

| Item | Status |
|---|---|
| Web startup | 🔵 |
| Android startup | 🔵 |
| Session gate opens on failure | 🟢 (`session.test.ts`) |
| Config refuses loopback URL in shipping builds | 🟢 (`app.config.ts`) |
| Backend unavailable → `UNREACHABLE` copy | 🔵 |
| Socket connect/reconnect | 🔵 |
| FCM registration on launch | 🟣 |
| `call-capture` native init | ❓ never compiled |

**MANUAL TESTS:** LAUNCH-001..008 (§27).

---

# 3. AUTHENTICATION

`modules/auth` (691 lines), `core/security.py`, `lib/session.ts`, `lib/auth.tsx`.

| Capability | Code | Notes |
|---|---|---|
| Register | 🟢 | argon2 hash; rate limited 5/hour |
| Login | 🟢 | rate limited 10/5min |
| Logout | 🔵 | clears SecureStore + module token |
| Access token | 🟢 | 900s TTL |
| Refresh token | 🟢 | 30 days, **single-use, rotating** |
| Rotating refresh | 🟢 | single-flight — two concurrent refreshes would replay one token |
| Background refresh | 🟢 | timer **and** on-demand at `getAccessToken` |
| Password reset | ⚠️ | endpoint exists; **no SMTP anywhere** — token reaches nobody |
| Password change | 🟢 | ends every session including the current one |
| Android SecureStore | 🔵 | Keystore-backed |
| Multiple devices | ❓ | |

**Known gap — password reset has no delivery.** `git grep` for smtp/aiosmtplib
returns nothing. The web sign-in screen says "Ask an administrator for a reset
link", which matches reality.

**The token-expiry fix (`6517717`) is unverified on device.** `setTimeout`
doesn't fire while a phone sleeps, so `getAccessToken` now refreshes on demand
when past expiry. Tested in Jest with a mocked clock; never seen on hardware.

**MANUAL TESTS:** AUTH-001..015.

---

# 4. NAVIGATION

Four sections, identical vocabulary on both clients, each file commenting the
other: `apps/web/components/nav/sections.ts` and
`apps/mobile/app/(app)/_layout.tsx`.

**Chats · Notes · Recordings · Documents** — plus **You** (Android tab) /
rail footer utilities (web).

Web rail footer links `/search`, `/notifications`, `/settings`. **All three are
placeholder shells** (26–37 lines each) that explain what they will be. Android
deliberately does not link them — arguably the more honest treatment.

| | Web | Android |
|---|---|---|
| Sections | rail (desktop) / bar (mobile) | five bottom tabs |
| Back button | browser history | Android back |
| Deep link | Next routing | `toktok://` scheme |

**MANUAL TESTS:** NAV-001..010.

---

# 5. CHATS

`modules/conversations` (1,402 lines), `modules/messages` (640).

Message send path: `POST /v1/conversations/{id}/messages` → row → **two jobs
enqueued**: `PUSH_MESSAGE` and `READ_FOR_COMMITMENTS` (`messages/router.py:102`).

| Capability | Status | Where |
|---|---|---|
| Start chat / search by email | 🔵 | `modules/contacts` |
| Conversation list | 🔵 | |
| Send / receive | 🔵🟢 | |
| Realtime delivery | 🔵 | Socket.IO room per conversation |
| Read receipts / watermark | 🟢 | migration `43c1adcc2694` |
| Unread counts | 🔵 | |
| Attachments | 🟢 | presigned, thumbnails via worker |
| Voice messages | 🔵 | §7 |
| Translation | ⚠️ | `message_translations` cache exists; driver is `stub` |
| TTS | 🔴 | driver `stub`, no real adapter |
| Editing / deletion | ❓ | verify what exists in UI |
| Pagination | 🔵 | |
| Duplicate send prevention | 🟢 | client ULIDs |

**MANUAL TESTS:** CHAT-001..020.

---

# 6. GROUPS

`0023dec1d009` (groups + system message payloads), `4c2608c72321`
(departments). System messages are **structured JSON, not prose**, so they can
be re-rendered in any language.

| Capability | Status |
|---|---|
| Create / rename | 🔵 |
| Invite (`conversation_invites`) | 🔵 |
| Add / remove member | 🔵 |
| Roles | 🔵 |
| Ownership transfer | ❓ |
| Mute | ❓ |
| Group realtime | 🔵 |
| **Assist default = OFF for groups** | 🟢 |

**MANUAL TESTS:** GROUP-001..012.

---

# 7. VOICE INPUT

`modules/speech` (424), `core/languages.py`, `lib/voice.ts` (412),
`lib/recorder.ts` (181 web).

Three languages: **en-IN, hi-IN, te-IN**. `DEFAULT_LANGUAGE = "en-IN"`.

**English-only output is a deliberate guarantee.** The `reminders.title` column
comments it: a reminder created by speaking Telugu is stored and shown in
English, because that is what the recogniser returns and there is no
regional-language field to leak.

Mic session is held/released by `lib/audio.ts` with `interruptionMode:
'doNotMix'` (changed in `1e43b33`/`4ebdeea` so focus loss is actually
delivered).

| Capability | Status |
|---|---|
| Mic permission | 🔵 |
| Recording / waveform | 🔵 |
| ASR | 🟣 driver is `stub` locally; Sarvam unset in production |
| Cancellation | 🔵 |
| Transcribe rate limit 30/5min | 🟢 |
| Provider failure message | 🟢 |

**MANUAL TESTS:** VOICE-001..010.

---

# 8. AI ROUTING

`modules/ai_router` (1,034 lines). Endpoints: `transcribe`, `route_transcript`,
`send_routing`, `confirm_routing`, `undo_routing`.

Two-stage: a **conservative rule-based parser** recognises explicit routing
phrases in all three languages (both word orders; treats the danda `।` as a
full stop) and *declines* otherwise; Claude handles the rest via structured
output. The resolver matches names across scripts using metaphone (`jellyfish`)
and transliteration (`unidecode`).

| Capability | Status |
|---|---|
| Intent detection | 🟢 |
| Structured output | 🟢 |
| Confirm / send / undo | 🔵 |
| Resolver accuracy | 🟢 (`test_resolver.py`) |
| Malformed AI output | 🟢 |
| Provider failure | 🟢 |

**MANUAL TESTS:** ROUTE-001..010.

---

# 9. REMINDERS

`modules/reminders` (1,187 lines). **Eight types** (`schemas.py:33-43`):
`personal`, `reply_required`, `follow_up`, `promise`, `deadline`, `meeting`,
`task`, `recurring`. Frequencies: `daily`, `weekly`, `monthly`.

**Important honesty note from `db/models.py`:** *"Every type fires the same way;
the type says where it came from and what the app should do around it… The
engine that acts on those differences does not exist yet; the column does."*
So the **type vocabulary is complete; differentiated behaviour is partial** —
except `reply_required` and `promise`, which `modules/assist` genuinely acts on
(§11, §12).

`type === 'recurring'` and a set `freq` overlap and can disagree — the code
says so. **`freq` is authoritative** for the Recurring view.

**Sweep:** arq cron, `second=0`, once a minute, `run_at_startup=False` (avoids a
thundering herd on deploy), `max_tries=1`, `timeout=120`. Timezone per-row,
copied at creation so moving country doesn't shift existing reminders.

**Buckets** (`service.py:299-309`), calendar-date based in the queried zone:
`overdue` = `due_at < start_of_today`; `today` = within today;
`upcoming` = `end_of_today ≤ due_at ≤ horizon`.

**A one-off stays `pending` after firing**, so it can still be snoozed or
completed.

**MANUAL TESTS:** REM-001..025.

---

# 10. PERSONAL NOTES

Seven views (`lib/note-categories.ts`): Today, Overdue, Upcoming, Follow-ups,
Promises, Recurring, Completed.

Sources, exactly:
- **Today/Overdue/Upcoming** — server buckets (§9).
- **Follow-ups** — `type === 'follow_up' && status !== 'completed'`.
- **Promises** — `type === 'promise' && status !== 'completed'`.
- **Recurring** — `recurrence != null` (*not* `type === 'recurring'`).
- **Completed** — `status === 'completed'`.

⚠️ **STALE COPY FOUND.** The Follow-ups and Promises empty states say *"That
part is still being built."* That is **no longer true** — `read_for_commitments`
is enqueued on every message send and `modules/assist` creates both. Same class
of staleness as the README had. **Not fixed (no code changes permitted here).**

**MANUAL TESTS:** NOTES-001..010.

---

# 11. REPLY REQUIRED

Pipeline (`modules/assist/service.py`, worker `tasks/assist.py`):

```
message arrives
 → close_watches()  — free SQL; anything this person owed is answered
 → assist_is_on()?  — free
 → already read?    — free, unique index on message_intents
 → looks like one?  — free, regex triage (core/commitments.py)
 → ask the model    — one call, rarely
 → confident?       — MIN_CONFIDENCE gate
 → write a ReplyWatch + Reminder
```

**Every step before the model is free and discards most input. That ordering is
the feature.**

- **Nudge delay:** `REPLY_NUDGE = 3 hours`. Most questions are answered in
  minutes and should never produce a reminder at all.
- **Watch status:** `open` / `answered`. **There is no `expired`** — an
  unanswered watch stays open and visible under Follow-ups for ever, because
  deleting it would destroy the only record of the unanswered question.
- **Nothing is read twice** — unique index on `message_intents.message_id`.
- **Nothing happens invisibly** — intents are recorded *including* `kind=none`
  and low-confidence ones, so "why wasn't my promise picked up" has an answer.

**Maximum nags:** ❓ I found `REPLY_NUDGE` but no explicit nag cap or second
reminder. **Needs manual confirmation.**

**MANUAL TESTS:** REPLY-001..010.

---

# 12. PROMISE TRACKING

Same pipeline. On a confident `promise`:
- **Pre-deadline reminder** to the promiser at `due_at − PROMISE_LEAD (1 hour)`,
  floored at `now + 1 min`. *"A reminder that arrives at the moment something
  was due is a reproach rather than a reminder."*
- **Post-deadline follow-up** to the promisee at `due_at + FOLLOW_UP_DELAY
  (30 min)` — so they chase something actually late.
- If the deadline is under `MIN_SPLIT (20 min)` away, **one reminder** instead
  of two a minute apart.

**MANUAL TESTS:** PROMISE-001..012.

---

# 13. ASSIST

`assist_is_on()` — three-state:

| `assist_enabled` | Behaviour |
|---|---|
| `true` | on |
| `false` | off |
| `NULL` (default) | **on, for direct chats and groups alike** |

Groups were off by default until 2026-10-28, on the reasoning quoted here at
the time:

> *"A group is where a casual aside becomes a tracked commitment in front of
> other people, and that is asked for rather than assumed."*

The hazard was real and it was two separate things, both now closed in the
engine rather than by keeping groups silent:

- **Work landing on somebody who was not addressed.** `_assignee` matches the
  name against the people actually in the room, and in a group there is no
  "the only other person here" shortcut to fall back on. A task whose person
  cannot be settled stays with the speaker as *"for Hari — which one?"*
- **Somebody chased over a throwaway line.** A promise in a group is owed to
  nobody: `owed_to` needs exactly one other member, because "I'll send the
  deck" said to a room is said to the room. The row is the speaker's own
  task, chased on their own phone, exactly as if they had typed it.

Nothing is posted into the conversation and no other member is told anything —
these are private rows. A commitment made in the chat most people use for work
is the one the product most needs to catch.

**What Assist does:** closes reply watches, reads messages for commitments,
creates reply watches and promise reminders, records every intent.
**What it does not do:** send messages, reply, or act without the user.
**When off:** messages are not read at all; no intent rows, no watches, no
reminders. `close_watches` still runs (it is free SQL and precedes the gate).

**MANUAL TESTS:** ASSIST-001..006.

---

# 14. DOCUMENTS

`modules/documents` (679 lines). `MAX_BYTES = 20 MB`, `MAX_PAGES = 400`,
`CHUNK_CHARS = 1200`, `CHUNK_OVERLAP = 150`. Chunks → embeddings → `pgvector`.
PDF text via `pypdf`.

| Capability | Status |
|---|---|
| Upload / presigned | 🟢 |
| Page limit refusal names the count | 🟢 |
| Chunking + overlap | 🟢 |
| Embeddings / vector search | 🟣 needs Gemini |
| Grounded Q&A + "does not say" | 🟢 |
| Deletion | 🟢 |
| Ownership (404 not 403) | 🟢 |
| Retry | ❓ |
| **Summary (3–4 sentences: what it is *and* says)** | 🔵🟢 |
| **Key points** | 🔵🟢 |
| **Details — names, dates, amounts, account/reference numbers, contacts** | 🔵🟢 |
| **`details_partial` when the document exceeds the read budget** | 🔵🟢 |

**Extraction** (migration `e224f14d98a3`): one `extract` call over the whole
document up to `EXTRACT_CHARS = 48_000`, producing `summary`, `key_points` and
`details[{label, value, kind}]`. `kind` ∈ person · organisation · date ·
amount · identifier · contact · other. Values are copied verbatim — never
reformatted, because somebody retypes them into a form. `_clean_details` drops
valueless and duplicate entries and rewrites an unknown `kind` to `other`
rather than discarding a real value. A failed extraction leaves the document
fully answerable.

**MANUAL TESTS:** DOC-001..012.

---

# 15. IMAGE ANALYSIS

Gemini `read_image` — *"an image is a document whose text a vision model read"*
(commit `b688936`). Images go through the same document pipeline after
extraction. Anthropic **declines** audio deliberately (`read_audio` raises) —
refusing what a model genuinely cannot do, rather than faking it.

**MANUAL TESTS:** IMG-001..008.

---

# 16. RECORDINGS

## Pipeline (all kinds)

```
start   → row (pending) + presigned upload
client  → PUT bytes straight to storage (never through the API)
attach  → head_object() PROVES bytes are in storage → status=transcribing
        → only then enqueue(TRANSCRIBE_RECORDING)
worker  → get_object → Gemini read_audio (diarised) → Gemini extract
        → transcript, segments, summary, key_points, action_items → ready
```

**Original-before-AI is enforced by construction**: `attach` raises *"That
recording was never uploaded"* if `head_object` finds nothing, and the job is
enqueued only after `attach` returns.

## A. MEETING RECORDING

### ⚠️ AUDIO ONLY. There is no video anywhere in the codebase.
No camera permission, no video encoder, no video MIME type. `AUDIO_TYPES`
contains only audio types.

Android: `expo-audio`, `RecordingPresets.HIGH_QUALITY` + `isMeteringEnabled`,
output m4a / `audio/mp4`. Web: `MediaRecorder` via `getUserMedia`, webm/opus.

**Background/lock screen (`91ad71b`):** `expo-audio`'s `AudioRecordingService`
with `foregroundServiceType="microphone"`. Degrades gracefully to
foreground-only if notifications are denied, with a `notice` (not an `error`).

**Duration** comes from wall-clock subtraction, **not** the ticker — RN throttles
timers in the background and stops them when the device sleeps.

**Interruption (`4ebdeea`):** `doNotMix` + metering watch. Silence below
−120 dBFS for 15s ⇒ warning. Floor is that low because a quiet office reads
−60 to −70 of room tone; a muted input reads at the platform floor. **Reports,
never intervenes.**

| Item | Status |
|---|---|
| Record / stop / discard | 🔵🟢 |
| Background + lock screen | 🔵 **never device-tested** |
| Wall-clock duration | 🟢 |
| Silence detection | 🟢 logic only |
| Upload → attach → transcribe | 🟢 + ✅ production (2026-09-29) |
| Playback | 🔵 |

## B. CELLULAR CALL RECORDING

### 🔵🟡 IMPLEMENTED IN CODE / NATIVE BUILD NOT YET VERIFIED

**The Kotlin has never been compiled.** No Android SDK in the dev environment;
EAS quota exhausted until 1 Oct 2026. **Do not treat any of this as working.**

**Product requirement:** user on a cellular call → opens Tok-Tok → presses
Record → **both sides** captured → original stored first → existing pipeline →
appears under Recordings → Calls → playable.

**Module** `apps/mobile/modules/call-capture` (commits `4283193`, `44d6ed3`):
- `CallCaptureModule.kt` — `MediaRecorder` + `AudioSource.VOICE_CALL` (the
  telephony stream, both directions), AAC/MPEG-4 at 16 kHz mono 64 kbps.
- `CallCaptureService.kt` — `foregroundServiceType="microphone"`.
- Capability detection is **separate and synchronous**, four states:
  `not_privileged` (permanent, hides the button) · `no_active_call` (temporary,
  disables it) · `busy` · `source_unavailable` (privileged **and** the device
  refused — some OEM builds).
- Call end: `AudioManager.getMode() == MODE_IN_CALL` polled 1s.
  `MODE_IN_COMMUNICATION` (VoIP) deliberately **rejected** — `VOICE_CALL`
  cannot capture it.
- Manifest: `CAPTURE_AUDIO_OUTPUT`, `READ_PHONE_STATE`, the service.
- Autolinking **confirmed** (`call-capture` in `autolinkedModules`).
- `runtimeVersion 4`, `versionCode 16`.

**Why it will refuse on stock Android:** `CAPTURE_AUDIO_OUTPUT` is
`signature|privileged` — granted only to apps in the system image. No runtime
prompt, no `pm grant` (runtime perms only), **and the default-dialer role does
not confer it** (Google: the role *"must not have any calling capability, and
must consist solely of the user interface for calling"*).

**Requires:** Magisk/KernelSU module, custom firmware, or OEM integration, plus
a `privapp-permissions-toktok.xml` allowlist — **omit it and the device refuses
to boot**. **Cannot ship on Play.** Full detail: `docs/cellular-call-capture.md`.

**There is no microphone fallback, by design.**

## C. IMPORTED RECORDINGS 🔵

`expo-share-intent`, `ACTION_SEND` + `audio/*`. Works for dialer, Zoom, Meet and
Teams exports. User picks meeting/call. Client refuses **AMR** before uploading
(several OEM dialers use it; Gemini cannot read it) — server backstops with 422.
Duration read from the preview player.

## D. PLAYBACK 🔵

`playback_url` has **no status gate** — audio is retrievable at `pending`,
`transcribing`, `ready` and `failed`. Both clients fetch it unconditionally.
Presigned, TTL `s3_presign_ttl_seconds = 900`.

## E. PROCESSING

**Two Gemini calls, not one.** `read_audio` → prose transcript (diarised,
MM:SS timestamps). Then `extract` over that text with a JSON schema → summary,
key_points, action_items. Splitting them is what lets **the transcript survive
a failed summary** (status stays `ready`, not `failed`).

Segments are parsed by regex from `[ 00:04 ] Speaker 2: …` — with a deliberate
unlabelled fallback, because losing a sentence to a regex is worse than an
unlabelled one.

## F. RETRY / RECOVERY 🔵🟢

`POST /v1/recordings/{id}/retry` — **one endpoint for two states** that are the
same problem underneath: *audio in storage that nothing will read.* It asks
**storage**, not the status column. Rescues `failed`, `pending` (crash between
upload and attach), and `transcribing` (dead worker). Refuses when
`head_object` finds nothing. Duplicate run costs a model call; refusing costs
the recording.

## G. STORAGE 🟢

Key `recordings/{owner_id}/{id}` — a mis-scoped query is visible in the path.
`MAX_BYTES = 18 MB` (~1 hour; Gemini inline limit) refused with a sentence about
**length**. Delete removes the object **first**, then the row — a row deleted
while audio survives is billed for ever. Production-verified: 206 before, 404
after.

**MANUAL TESTS:** REC-001..040.

---

# 17. NOTIFICATIONS

FCM via `expo-notifications` + `providers/firebase.py`. `devices` table.
`push.watchForRotation()` — FCM rotates tokens silently and the phone would
otherwise stop receiving anything with no symptom.

Tap routing reads the **payload**, not the channel, because the same two kinds
arrive by three routes (local alarm, FCM reminder sweep, FCM message).
Unrecognised falls back to Notes.

**Local alarms** (`lib/alarms.ts`) ring from the device alarm manager with no
server and no network.

🔴 **Web has no push at all** — no service worker, no Firebase.

**MANUAL TESTS:** NOTIF-001..012.

---

# 18. REALTIME 🔵

Socket.IO + `AsyncRedisManager`. **JWT in the auth payload, not a header** —
and the origin is explicitly *not* treated as the boundary: *"a page on another
origin can neither read that token nor cause it to be sent."*

Android disconnects deliberately on background (*"Android will kill the
connection for us; doing it deliberately means the reconnect is ours to time"*)
and reconnects on `active`.

**MANUAL TESTS:** RT-001..010.

---

# 19. BACKGROUND WORKERS 🟣

arq. **5 functions:** `ping`, `generate_thumbnail`, `push_message`,
`read_for_commitments`, `transcribe_recording`. **1 cron:**
`sweep_due_reminders`, every minute.

**Runs embedded in the API** in production. `services/worker` exists and is
correct but is not deployed — Render has no free worker tier. `render.yaml`
now gives that block the AI and storage credentials it always needed.

**MANUAL TESTS:** WORK-001..008.

---

# 20. STORAGE 🟢

S3-compatible via `aioboto3`. Private bucket; **all access presigned**.
`head_object` verification on attach. `/ready` reports storage health.

🔴 **No orphan sweep.** An object whose row was never created is not cleaned up.

---

# 21. AI PROVIDERS

| Provider | Role | Production |
|---|---|---|
| Gemini | transcription, vision, embeddings, extraction | ✅ verified |
| Claude | intent extraction | 🟣 key set in dashboard |
| Sarvam | Indian-language ASR | 🔴 driver pinned `stub` |
| Firebase | push | 🟣 |
| TTS | — | 🔴 no real adapter |

**Every driver defaults to `stub`, and stubs do not fail — they return
placeholder output.** Correct for a keyless checkout, a trap in a deployment.
`render.yaml` now names `TOKTOK_LLM_DRIVER: google` explicitly rather than
relying on a default. No secrets in this document.

---

# 22. SECURITY

| Control | Status |
|---|---|
| argon2 password hashing | 🟢 |
| JWT HS256, 900s access | 🟢 |
| Rotating single-use refresh | 🟢 |
| Production refuses placeholder JWT secret / short secret / `DEBUG=true` | 🟢 |
| Ownership → **404 not 403** | 🟢 |
| Presigned URLs only | 🟢 |
| Rate limiting (login/register/refresh/reset/transcribe) | 🟢 |
| **Proxy headers** | ⚠️ **fixed in code, requires the Render env var to take effect** |
| CORS | 🟢 |
| Socket auth | 🔵 |

🔴 **`audit_log` table exists; the `audit` module is 11 lines and nothing
writes to or reads it.**

---

# 23. WEB VS ANDROID

| Feature | Web | Android | Backend | Difference |
|---|---|---|---|---|
| Chats | ✅ | ✅ | shared | — |
| Notes (7 views) | ✅ | ✅ | shared | — |
| Documents | ✅ 284 ln | ✅ 253 ln | shared | — |
| Meeting recording | ✅ | ✅ | shared | Android adds background/lock-screen |
| Call import | 🔴 | ✅ | shared | no web share target |
| Cellular capture | 🔴 | 🟡 | shared | Android-only, privileged-only |
| Retry | ✅ | ✅ | shared | — |
| Push | 🔴 | ✅ | — | **biggest gap** |
| Local alarms | 🔴 | ✅ | — | browser cannot |
| Admin panel | ✅ 1,440 ln | 🔴 | shared | **zero admin code in mobile** |
| Password reset page | ✅ | 🔴 | shared | Android says ask an admin |
| i18n scaffolding | ✅ | 🔴 | — | mobile hardcodes 3 languages |
| Search / Notifications / Settings | ⚠️ shells | 🔴 not linked | 🔴 | unbuilt both sides |

---

# 24. PRODUCTION 🟣

`https://toktok-api.onrender.com` — `/health` and `/ready` green (postgres,
redis, storage). Free tier: **sleeps when idle**, ~30s cold start.

Migrations run via `scripts/prestart.py` on boot. Head `e5a42690a5f1`.

⚠️ **`TOKTOK_TRUST_PROXY_HEADERS` must be set in the Render dashboard** or
per-client rate limits collapse into one bucket shared by everybody — 60
refreshes / 5 min for the whole platform, spent one per app foreground.
**Adding it to `render.yaml` does nothing until a blueprint sync.**

⚠️ **Web deployment status unconfirmed** this session.

---

# 25. OFFLINE / FAILURE / RECOVERY

| Scenario | Handling | Status |
|---|---|---|
| No internet | `UNREACHABLE` copy | 🔵 |
| API unreachable | refresh fails → signed out, gate opens | 🟢 |
| Redis down | `/ready` reports it | 🔵 |
| Token expired after sleep | on-demand refresh | 🟢 not device-tested |
| Upload interrupted | **retry endpoint rescues** | 🟢 |
| Recording interrupted | silence detection | 🟢 logic only |
| Worker died mid-job | retry from `transcribing` | 🟢 |
| AI failure | provider's own sentence kept | 🟢 |
| Duplicate message read | unique index | 🟢 |

---

# 26. SMALL UI/UX

Loading indicators, empty states (each says what would fill it), disabled
buttons, `notice` vs `error` separation (a degraded capability is not painted
red), status pills, unread badges, relative timestamps, pull-to-refresh,
focus-refresh on Recordings, dark/light via `@toktok/tokens`,
`accessibilityRole`/`accessibilityState` on Android controls, `MIN_TOUCH = 48`.

⚠️ Stale copy: Personal Notes Follow-ups/Promises empty states (§10).

---

# 27. MANUAL VERIFICATION MASTER CHECKLIST

> Fill in **ACTUAL RESULT** and **STATUS** as you test.

## Launch

**TEST LAUNCH-001** · Feature: Web cold start · Platform: Web
Preconditions: Logged out, API running
Steps: 1. Open web root URL. 2. Observe.
Expected: Redirects to `/sign-in`; no flash of an authenticated screen.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST LAUNCH-002** · Feature: Android cold start · Platform: Android
Preconditions: App installed, logged out
Steps: 1. Launch app. 2. Observe splash and first screen.
Expected: Splash hides promptly; sign-in shown; no hang.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST LAUNCH-003** · Feature: Session restore · Platform: Android
Preconditions: Logged in previously, app killed
Steps: 1. Launch. 2. Observe.
Expected: Opens straight to Chats; lists fill in without a sign-in prompt.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST LAUNCH-004** · Feature: Backend unavailable · Platform: Both
Preconditions: API stopped
Steps: 1. Launch. 2. Attempt any action.
Expected: "Could not reach Tok-Tok… try again" — not a blank screen or a hang.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST LAUNCH-005** · Feature: Cold-start latency · Platform: Both
Preconditions: Production API idle >15 min
Steps: 1. Open app. 2. Time first response.
Expected: Up to ~30s on free tier; UI shows loading, never a false error.
Actual Result: [BLANK] · Status: NOT TESTED

## Authentication

**TEST AUTH-001** · Feature: Registration · Platform: Web
Preconditions: Logged out
Steps: 1. Open registration. 2. Valid email. 3. Valid password. 4. Submit.
Expected: Account created; authenticated state; lands on Chats.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST AUTH-002** · Feature: Duplicate account · Platform: Web
Preconditions: Email already registered
Steps: 1. Register with the same email.
Expected: Clear "already registered" message; no duplicate row.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST AUTH-003** · Feature: Login · Platform: Android
Steps: 1. Enter valid credentials. 2. Submit.
Expected: Authenticated; lands on Chats.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST AUTH-004** · Feature: Invalid credentials · Platform: Both
Steps: 1. Wrong password. 2. Submit.
Expected: "That email or password is not correct." No hint which was wrong.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST AUTH-005** · Feature: Session persistence · Platform: Android
Steps: 1. Log in. 2. Kill app. 3. Relaunch.
Expected: Still signed in.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST AUTH-006** · Feature: Token refresh after sleep · Platform: Android
Preconditions: Logged in
Steps: 1. Lock phone 20+ min. 2. Unlock. 3. Immediately perform an API action.
Expected: Action succeeds — on-demand refresh replaces the expired token.
*(This is the `6517717` fix; never device-tested.)*
Actual Result: [BLANK] · Status: NOT TESTED

**TEST AUTH-007** · Feature: Logout · Platform: Both
Steps: 1. Sign out. 2. Relaunch.
Expected: Signed out; SecureStore cleared.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST AUTH-008** · Feature: Password change ends sessions · Platform: Web
Preconditions: Signed in on two devices
Steps: 1. Change password on A. 2. Use B.
Expected: B is signed out.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST AUTH-009** · Feature: Rate limit · Platform: Web
Steps: 1. Fail login 11 times quickly.
Expected: 429 with a "try again in N seconds" sentence.
⚠️ **If proxy headers are not configured this locks out all users.** Test on
staging, not production.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST AUTH-010** · Feature: Multiple devices · Platform: Both
Steps: 1. Sign in on web and Android. 2. Use both.
Expected: Both work independently; refresh rotation does not evict the other.
Actual Result: [BLANK] · Status: NOT TESTED

## Navigation

**TEST NAV-001** · Android tabs · Steps: tap each of five tabs.
Expected: Chats, Notes, Recordings, Docs, You — correct screen each time.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST NAV-002** · Web rail · Steps: click each section.
Expected: Same four sections, same names as Android.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST NAV-003** · Browser refresh · Steps: open a conversation, press F5.
Expected: Same conversation, still authenticated.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST NAV-004** · Android back · Steps: open a thread, press back.
Expected: Returns to the list, not out of the app.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST NAV-005** · Web shells · Steps: open /search, /notifications, /settings.
Expected: Each explains it is not built. No crash, no fake results.
Actual Result: [BLANK] · Status: NOT TESTED

## Chats

**TEST CHAT-001** · Start a chat · Steps: search a registered email, start.
Expected: Conversation created and opened.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST CHAT-002** · Send a message · Expected: appears immediately, persists after refresh.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST CHAT-003** · Realtime receive · Preconditions: two devices, same conversation
Steps: send from A. Expected: appears on B without refresh.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST CHAT-004** · Read receipts · Expected: watermark updates when B opens.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST CHAT-005** · Unread count · Expected: increments on B while closed, clears on open.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST CHAT-006** · Attachment · Steps: attach an image, send.
Expected: uploads, thumbnail appears, recipient can open it.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST CHAT-007** · Offline send · Steps: airplane mode, send.
Expected: honest failure; no silent loss; no duplicate on reconnect.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST CHAT-008** · Reconnect · Steps: background 5 min, reopen.
Expected: socket reconnects; missed messages appear.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST CHAT-009** · Pagination · Steps: scroll up in a long thread.
Expected: older messages load; no duplicates, no jump.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST CHAT-010** · Translation · Expected: ❓ confirm whether real or stub output.
Actual Result: [BLANK] · Status: NOT TESTED

## Groups

**TEST GROUP-001** · Create group · Expected: created, creator is owner, system message appears.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST GROUP-002** · Add member · Expected: member added; system message; they see history per policy.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST GROUP-003** · Remove member · Expected: removed; loses access.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST GROUP-004** · Assist default OFF · Steps: create a group, check Assist.
Expected: **off by default** (unlike direct chats).
Actual Result: [BLANK] · Status: NOT TESTED

**TEST GROUP-005** · Non-member access · Steps: request a group id you are not in.
Expected: 404, not 403.
Actual Result: [BLANK] · Status: NOT TESTED

## Voice & routing

**TEST VOICE-001** · Mic permission · Expected: prompt on first use; denial handled with a sentence.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST VOICE-002** · Record and transcribe (English) · Expected: transcript matches; **English text**.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST VOICE-003** · Telugu speech · Expected: transcript/result shown in **English** (documented guarantee).
Actual Result: [BLANK] · Status: NOT TESTED

**TEST VOICE-004** · Hindi speech · Expected: as above.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST VOICE-005** · Cancel mid-recording · Expected: nothing sent; mic released (no lingering indicator).
Actual Result: [BLANK] · Status: NOT TESTED

**TEST ROUTE-001** · "Tell Priya the meeting is at four" · Expected: resolves Priya, shows confirmation before sending.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST ROUTE-002** · Undo · Steps: send by voice, then undo.
Expected: message retracted per implementation.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST ROUTE-003** · Ambiguous name · Expected: asks rather than guessing.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST ROUTE-004** · Unrecognised phrasing · Expected: declines honestly; no invented recipient.
Actual Result: [BLANK] · Status: NOT TESTED

## Reminders

**TEST REM-001** · Create "remind me tomorrow at 10" · Expected: correct date/time in your timezone.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REM-002** · Fires · Steps: set 2 minutes out, wait.
Expected: notification within ~1 min of due (sweep granularity).
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REM-003** · Fires with app closed · Expected: still arrives.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REM-004** · Stays pending after firing · Expected: still snoozeable/completable.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REM-005** · Snooze · Expected: re-fires after the snooze.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REM-006** · Complete · Expected: moves to Completed.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REM-007** · Overdue bucket · Steps: let one pass.
Expected: appears under Overdue, not Today.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REM-008** · Recurring daily · Expected: next occurrence scheduled after firing.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REM-009** · Timezone · Steps: create, change device timezone.
Expected: does **not** shift (zone is stored per row).
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REM-010** · No duplicates · Steps: watch one reminder across several sweeps.
Expected: fires once.
Actual Result: [BLANK] · Status: NOT TESTED

## Personal Notes

**TEST NOTES-001..007** · Open each of the seven views.
Expected: correct contents per §10; empty states sensible.
⚠️ Follow-ups/Promises empty text is **stale** — says "still being built".
Actual Result: [BLANK] · Status: NOT TESTED

## Reply required

**TEST REPLY-001** · Ask a question in a direct chat, do not answer.
Expected: after ~3 hours the awaited person is nudged.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REPLY-002** · Answer within minutes.
Expected: watch closes; **no** reminder ever fires.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REPLY-003** · Unanswered watch stays open.
Expected: remains visible under Follow-ups; never auto-expires.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REPLY-004** · Assist off · Expected: no watch created at all.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REPLY-005** · Maximum nags · Expected: ❓ confirm whether a cap exists.
Actual Result: [BLANK] · Status: NOT TESTED

## Promises

**TEST PROMISE-001** · "I'll send the deck by 5pm" in a direct chat.
Expected: promise detected; reminder to promiser ~1h before.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST PROMISE-002** · Follow-up · Expected: promisee nudged ~30 min after the deadline.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST PROMISE-003** · Near deadline (<20 min) · Expected: **one** reminder, not two.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST PROMISE-004** · Appears under Promises view.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST PROMISE-005** · Group, Assist off · Expected: not tracked.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST PROMISE-006** · Same message twice (retry) · Expected: exactly one promise.
Actual Result: [BLANK] · Status: NOT TESTED

## Assist

**TEST ASSIST-001** · Direct chat default · Expected: **on**.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST ASSIST-002** · Group default · Expected: **off**.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST ASSIST-003** · Toggle persists across restart.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST ASSIST-004** · Non-member cannot toggle · Expected: refused.
Actual Result: [BLANK] · Status: NOT TESTED

## Documents & images

**TEST DOC-001** · Upload a PDF · Expected: uploads, processes, becomes queryable.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST DOC-002** · Over 20 MB · Expected: refused with a size sentence.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST DOC-003** · Over 400 pages · Expected: refused, **naming the page count**.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST DOC-004** · Ask a grounded question · Expected: answer with source sentences.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST DOC-005** · Ask something absent · Expected: says the document does not say — **does not invent**.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST DOC-006** · Delete · Expected: row and object both gone.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST DOC-007** · Another user's document id · Expected: 404.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST IMG-001** · Upload an image with text · Expected: text extracted and queryable.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST IMG-002** · Ask something not in the image · Expected: declines.
Actual Result: [BLANK] · Status: NOT TESTED

## Recordings — meetings

**TEST REC-001** · Record 30s meeting, stop · Expected: uploads, transcribes, appears ready.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-002** · **Lock screen mid-recording**, wait 5 min, unlock, stop
Expected: full 5+ minutes of audio; duration correct; transcript covers the whole period.
*(Core of `91ad71b` — never device-tested.)*
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-003** · Notification appears while recording · Expected: ongoing notification with Stop.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-004** · Deny notifications, then record · Expected: still records; notice says it will stop if you leave the app; **not** an error.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-005** · Duration accuracy after lock · Expected: matches wall-clock, not the on-screen ticker.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-006** · Incoming call mid-recording · Expected: silence warning appears; recording is not silently empty.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-007** · Discard · Expected: nothing uploaded, nothing listed.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-008** · Speaker separation · Preconditions: two people talking
Expected: Speaker 1 / Speaker 2 correctly separated with timestamps.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-009** · Summary / key points / action items · Expected: accurate; no invented action items.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-010** · Playback · Expected: plays, seeks, correct length.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-011** · Over 18 MB · Expected: refused with a sentence about **length**, not file size.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-012** · Delete · Expected: gone from list; playback URL 404s.
Actual Result: [BLANK] · Status: NOT TESTED

## Recordings — cellular capture 🟡

**TEST REC-020** · Stock device, Calls tab, no call
Expected: **no Record button**; explanation that Android does not permit it and
to share from the phone's recorder. **No mention of settings or "try again".**
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-021** · Stock device, during an active call, open Calls tab
Expected: still `not_privileged` — button absent. **Nothing recorded.**
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-022** · Confirm no microphone fallback
Steps: attempt capture on stock; inspect Recordings.
Expected: **no recording of any kind is created.**
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-023** · *(Privileged install only)* Record an active call
Expected: both sides captured; stored; transcribed; under Calls; playable.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-024** · *(Privileged)* Call ends while recording
Expected: recording closes itself and saves — not abandoned.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-025** · *(Privileged)* Background during capture
Expected: foreground-service notification; capture continues.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-026** · *(Privileged)* Verify **both** directions audible
Expected: far end and near end both present. **Modem/HAL dependent.**
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-027** · VoIP call (WhatsApp/Meet) active
Expected: `no_active_call` — `MODE_IN_COMMUNICATION` is deliberately rejected.
Actual Result: [BLANK] · Status: NOT TESTED

## Recordings — import

**TEST REC-030** · Share an m4a from Files · Expected: Tok-Tok in the share sheet; import screen opens.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-031** · Share an AMR · Expected: refused **before upload**, naming AMR and suggesting M4A/MP3.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-032** · Share a non-audio file · Expected: Tok-Tok does **not** appear in the share sheet.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-033** · Choose meeting vs call · Expected: appears under the chosen filter.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-034** · Preview playback before import · Expected: plays; duration shown.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-035** · Discard · Expected: nothing uploaded.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-036** · Share while signed out · Expected: sign in, then land on the import screen with the file intact.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-037** · Share a Zoom/Meet export · Expected: imports and processes like any recording.
Actual Result: [BLANK] · Status: NOT TESTED

## Recordings — retry

**TEST REC-040** · Retry a failed recording · Expected: returns to transcribing; error cleared; succeeds.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-041** · Kill the app between upload and attach
Expected: row shows pending with "the audio is here"; **Try again** rescues it.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST REC-042** · Playback of a failed recording · Expected: original still plays.
Actual Result: [BLANK] · Status: NOT TESTED

## Notifications, realtime, production

**TEST NOTIF-001** · Permission prompt on first launch.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST NOTIF-002** · Reminder notification with app closed.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST NOTIF-003** · Message notification with app closed.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST NOTIF-004** · Tap a message notification · Expected: opens **that** thread.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST NOTIF-005** · Tap a reminder notification · Expected: opens Notes.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST NOTIF-006** · Web push · Expected: **none** — not implemented.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST RT-001** · Two clients, live message delivery.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST RT-002** · Reconnect after 10 min background.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST PROD-001** · `/health` and `/ready` · Expected: `ready:true`, all three checks ok.
Actual Result: [BLANK] · Status: NOT TESTED

**TEST PROD-002** · Startup log shows `trust_proxy_headers=true`
Expected: present. **If absent, rate limits are shared platform-wide.**
Actual Result: [BLANK] · Status: NOT TESTED

**TEST PROD-003** · Production transcription uses real Gemini · Expected: real transcript, not placeholder text.
Actual Result: [BLANK] · Status: NOT TESTED

---

# 28. BUG / GAP CLASSIFICATION

✅ VERIFIED · ⚠️ PARTIAL · ❌ BROKEN · 🔴 MISSING · 🟡 PLATFORM DEPENDENT ·
🔵 CODE EXISTS BUT NOT VERIFIED · 🟣 PRODUCTION NOT VERIFIED

---

# 29. CURRENT KNOWN GAPS

**Not implemented**
- Web push (no service worker, no Firebase)
- Cross-section search endpoint
- Notification history storage
- `audit` module (11 lines; table unused)
- `realtime` HTTP module (12 lines; Socket.IO itself works)
- Admin on Android (zero admin code)
- Email/SMTP — password reset reaches nobody
- TTS adapter
- Orphan-object sweep

**Partial**
- Reminder types: all eight stored; differentiated behaviour only for
  `reply_required` and `promise`
- Translation: cache table exists, driver is `stub`
- Web `/search`, `/notifications`, `/settings` — shells

**Requires native Android** — call capture; background recording; local alarms;
share-sheet import

**Requires privileged deployment** — cellular call capture (Magisk/KernelSU,
custom firmware, or OEM; cannot ship on Play)

**Not compiled** — `apps/mobile/modules/call-capture` **Kotlin has never been
built.** EAS quota exhausted until 1 Oct 2026.

**Not manually tested** — essentially everything in §27. Notably: background
recording, share-sheet import, token refresh after sleep, silence detection,
retry, push.

**Not production verified** — proxy headers env var; web deployment; push;
Claude intent extraction; Sarvam ASR (driver pinned `stub`).

**Known defect** — `test_google.py::test_refuses_to_build_without_a_key` fails
locally because a real `TOKTOK_GOOGLE_API_KEY` sits in `.env`, which
`Settings()` reads. Passes in CI. Pre-existing test fragility.

**Stale copy** — Personal Notes Follow-ups/Promises empty states.

---

# 30. VERIFICATION ORDER

Dependency-first, so a failure early explains failures later:

1. **Launch** — nothing else is testable until the app opens
2. **Authentication** — everything else needs a session
3. **Navigation** — reaching the features
4. **Chats** — the substrate for Assist, promises, replies
5. **Groups**
6. **Voice**
7. **AI routing**
8. **Reminders** — needed before Notes means anything
9. **Personal Notes**
10. **Reply Required** *(slow: 3-hour nudge)*
11. **Promises** *(slow: deadline-relative)*
12. **Assist** — verify defaults before concluding 10–11 are broken
13. **Documents**
14. **Image analysis**
15. **Recordings** — meetings, then import, then retry
16. **Notifications**
17. **Realtime**
18. **Background behaviour** — lock screen, app killed, sleep
19. **Security** — rate limits **on staging only**
20. **Production**
21. **Android native** — cellular capture **last**; it needs a compiled build
    that does not yet exist

---

# 31. FINAL SUMMARY

| Metric | Count |
|---|---|
| **Major feature areas** | **21** |
| **Sub-features identified** | **~150** |
| **Manual tests defined** | **~120** |
| **Implemented in code** | 21 areas; 16 backend modules; 21 tables |
| **Automated tested** | 803 backend (802 pass / 1 env-dependent fail) + 128 mobile |
| **Manually verified** | **≈0** — no systematic manual pass has been done |
| **Production verified** | **1** — the recordings pipeline (10/10, 2026-09-29) |
| **Partial** | 5 |
| **Missing** | 9 |
| **Platform dependent** | 5 |
| **Code exists, not verified** | **the majority of this document** |

**The single most important line:** automated tests prove the code does what it
was written to do. They cannot prove a microphone captured sound, a
notification arrived, a transcript was accurate, or that Kotlin compiles. Only
§27 can.
