# Tok-Tok

An AI voice-routed chat platform. You speak in your own language, and Tok-Tok
works out who the message is for and delivers it there.

**Status: P0 — foundation.** The infrastructure, the backend skeleton, the
schema, the worker, the generated client and the web shell are in place. There
is no product surface yet; the chat interface arrives in P2 and voice routing
in P5.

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

Then, in three terminals:

```bash
npm run api:dev        # http://localhost:8000  (docs at /docs)
npm run worker:dev     # ARQ consumers
npm run dev            # http://localhost:3000
```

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
- **Sign-in** — the schema supports email *or* phone, with a check constraint
  requiring at least one. P1 implements email and password first; phone OTP fits
  without a migration.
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

## What P0 does not include

No authentication endpoints, no conversations, no messages, no uploads, no
speech. Twelve of the thirteen module packages contain a router and a docstring
naming the phase that fills them in. That is deliberate: the structure is
settled, so each phase is a matter of filling in rather than rearranging.

See the delivery plan for the full phase breakdown.
