"""Application settings.

Everything is read from the environment with a ``TOKTOK_`` prefix so the API,
the worker and any future service share one source of configuration truth.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BeforeValidator, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _split_csv(value: object) -> object:
    """Accept ``a,b,c`` as well as a JSON array for list-typed settings.

    pydantic-settings JSON-decodes complex types inside the source, before any
    validator runs, which makes ordinary ``.env`` files awkward. ``NoDecode``
    suppresses that so the raw string reaches this validator and both
    spellings work.
    """
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            import json

            return json.loads(text)
        return [item.strip() for item in text.split(",") if item.strip()]
    return value


CsvList = Annotated[list[str], NoDecode, BeforeValidator(_split_csv)]

# Kept as a module constant so the startup guard can compare against it by
# identity rather than repeating the literal.
DEV_JWT_SECRET = "dev-only-insecure-secret-replace-before-any-shared-environment"
MIN_JWT_SECRET_BYTES = 32

STUB_DRIVER = "stub"

#: Driver settings that must name a real vendor once the environment is shared.
#:
#: Every provider defaults to `stub` so a clean checkout runs with no vendor
#: keys at all, and the stubs do not fail — they return placeholder output.
#: That is the right behaviour for a keyless checkout and a trap in a deployed
#: one, because the failure has no symptom: a transcript nobody spoke, a
#: translation nobody made, and a request that returns 200.
#:
#: This list exists because that is not hypothetical. `TOKTOK_ASR_DRIVER`
#: reached production as `stub` and stayed there, with a healthy service and a
#: green `/ready` the whole time. A comment in the blueprint was not enough;
#: the check has to be the thing that runs.
#:
#: Field names rather than variable names: the environment variable is the
#: `env_prefix` plus the field, so deriving it cannot drift from the setting it
#: describes.
#:
#: `storage_driver` is deliberately absent: it defaults to `s3` and its stub is
#: in-memory, so it fails loudly on the first restart rather than quietly.
#:
#: Everything else that defaults to `stub` is here now. The three AI drivers
#: were the original scope; `mail_driver` and the two below were "left out only
#: because this guard was scoped to three drivers", which was a reason to widen
#: it rather than a reason they were safe.
#:
#: `mail_driver` is the worst of them and the reason this list grew. A stub mail
#: provider does not merely invent output — `POST /v1/auth/password/forgot`
#: answers 202 whether or not the address exists, deliberately, so that it
#: cannot be used to enumerate accounts. That same silence means a stubbed relay
#: is indistinguishable from a working one from outside: both clients say a link
#: is on its way, and nobody can ever reset a password. The stub also *logs the
#: link*, which is the credential, so a stub in a deployed environment is an
#: account-takeover vector sitting in the log aggregator.
#: `geocoding_driver` is here because its stub is *plausible*, which is the
#: dangerous kind. It answers "Manikonda" with two invented Hyderabad
#: coordinates, so a stubbed deployment would show somebody a confirmation
#: card with two believable choices, save the one they picked for ever, and
#: put a fence around a point nobody had ever been to. Every other stub in
#: this list fails visibly; this one fails by being convincing.
GUARDED_DRIVERS: tuple[str, ...] = (
    "asr_driver",
    "tts_driver",
    "translation_driver",
    "mail_driver",
    "push_driver",
    "llm_driver",
    "geocoding_driver",
)

#: Hostnames that mean "this machine", and so cannot be right in a deployment.
#:
#: `10.0.2.2` is in here because it is the Android emulator's alias for the host
#: loopback — `apps/mobile/lib/config.ts` uses it as its development default, and
#: it is exactly as unreachable from a server as `localhost` is.
_LOCAL_HOSTS: frozenset[str] = frozenset(
    {"localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]", "10.0.2.2", "host.docker.internal"}
)


def _is_loopback(url: str) -> bool:
    """Whether a URL points back at the machine serving it.

    Parsed rather than matched as a substring: a legitimate production host can
    contain the word "local" (``toktok.localgov.in``), and refusing to boot over
    that would be a worse failure than the one this prevents.
    """
    host = urlsplit(url).hostname
    return host is not None and host.lower() in _LOCAL_HOSTS


Environment = Literal["local", "test", "staging", "production"]
ProviderDriver = Literal[
    "stub",
    "anthropic",
    "google",
    "sarvam",
    "firebase",
    "s3",
    "smtp",
    "resend",
    "nominatim",
]

#: Mail drivers that actually put a message on the internet.
#:
#: Used by the boot guard, which has two questions to ask about mail and only
#: one of them is "is it the stub". The other is "is this a real mailer, and
#: therefore does it need a sender and a credential" — and that answer has to
#: cover both transports, because the day a second one was added is the day a
#: guard spelled `== "smtp"` silently stopped applying.
REAL_MAIL_DRIVERS: tuple[str, ...] = ("smtp", "resend")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TOKTOK_",
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- app ---
    env: Environment = "local"
    debug: bool = False
    api_port: int = 8000
    cors_origins: CsvList = Field(default_factory=lambda: ["http://localhost:3000"])

    # --- geocoding ---
    #
    # `stub` by default, which is what every test and every laptop uses. The
    # live driver is opt-in because it talks to a volunteer-run service whose
    # usage policy this deployment then becomes answerable to — see
    # `providers/nominatim.py`.
    geocoding_driver: ProviderDriver = "stub"
    #: Sent as the User-Agent to Nominatim, which requires an identifying one
    #: and blocks by IP for a generic one. A contact address belongs here so
    #: that misbehaviour can be reported rather than guessed at.
    geocoding_agent: str = "Tok-Tok/0.1 (+https://github.com/rugvailabs/Tok-Tok)"

    # --- postgres ---
    database_url: str = "postgresql+asyncpg://toktok:toktok@localhost:5432/toktok"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_echo: bool = False

    # --- redis: presence, socket.io manager, arq queue ---
    redis_url: str = "redis://localhost:6379/0"

    # --- object storage ---
    s3_endpoint_url: str | None = "http://localhost:9000"
    s3_region: str = "us-east-1"
    s3_bucket: str = "toktok-media"
    s3_access_key: str = "toktok"
    s3_secret_key: str = "toktok-secret"
    s3_public_url: str | None = "http://localhost:9000"
    s3_presign_ttl_seconds: int = 900

    # --- behind a proxy ---
    # Whether `X-Forwarded-For` may be believed.
    #
    # Off by default, and the default is the safe one in both directions. A
    # service reached directly must not trust the header — anyone could send
    # it and choose which rate-limit bucket to spend. A service behind a
    # proxy must trust it, because without it every request carries the
    # proxy's address and the per-client limits in `api/rate_limit.py`
    # collapse into one bucket shared by everybody.
    #
    # That second failure is the quiet one. Nothing errors; the limits simply
    # start applying to the platform rather than to a person, and the first
    # symptom is legitimate users being told to slow down. At the configured
    # refresh limit — sixty in five minutes, and every app foreground spends
    # one — that arrives with only a handful of people using it.
    #
    # So: true wherever something terminates TLS in front of this (Render,
    # any load balancer, any CDN), false when the socket is the client.
    trust_proxy_headers: bool = False

    # --- auth ---
    jwt_secret: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 2_592_000

    # --- AI providers: every one defaults to a stub so the stack runs keyless ---
    asr_driver: ProviderDriver = "stub"
    llm_driver: ProviderDriver = "stub"
    tts_driver: ProviderDriver = "stub"
    push_driver: ProviderDriver = "stub"
    translation_driver: ProviderDriver = "stub"
    storage_driver: ProviderDriver = "s3"
    # Email. One message, to one person, when they cannot sign in — see
    # providers/smtp.py. The stub logs it, which is what makes the
    # forgot-password flow testable on a machine with no relay.
    mail_driver: ProviderDriver = "stub"
    #: Email delivery is deliberately off, and production may boot without a
    #: relay.
    #:
    #: A temporary arrangement for end-to-end testing, shaped so it cannot
    #: quietly become a permanent one. It has to be stated out loud — leaving
    #: `mail_driver` on the stub is still refused on its own, so a forgotten
    #: variable fails the same way it did before. It excuses that one driver
    #: and no other. And setting it beside a real relay is refused outright,
    #: so the act of configuring SMTP forces this to be taken back out.
    #:
    #: What it costs, plainly: `StubMailProvider` writes the whole message to
    #: the log, reset link included. That link *is* the credential, so a
    #: password reset becomes something only somebody with log access can
    #: complete, and nobody else can reset a password at all. `main.py` warns
    #: about it on every boot for that reason.
    email_delivery_disabled: bool = False

    # --- Sarvam (speech) ---
    # Absent by default so the stack still boots keyless. The adapter refuses
    # to construct without it rather than failing on the first recording,
    # which is the difference between a startup error naming the missing
    # setting and a user being told "that recording could not be read".
    sarvam_api_key: str | None = None
    sarvam_base_url: str = "https://api.sarvam.ai"
    # Saaras is the speech *translation* model: Indic speech in, English text
    # out, in one call. That is the whole reason the interface never has to
    # hold regional-language text — see providers/sarvam.py.
    # Saarika transcribes in the language spoken. The Saaras family that was
    # here before answers in English whatever it hears, which is no longer
    # what this product wants — the speaker's own words are the record.
    sarvam_stt_model: str = "saarika:v2.5"
    # Generous: a minute of audio over a slow uplink plus the model's own
    # latency. Shorter than this and a legitimate recording times out.
    sarvam_timeout_seconds: float = 60.0
    # Bulbul is the speech *synthesis* model, and the same subscription key
    # serves it — which is why reading a message aloud needs no second vendor.
    sarvam_tts_model: str = "bulbul:v3"
    # A voice rather than a gender or a style: the speakers are multilingual,
    # so one name reads English, Hindi and Telugu, and
    # `languages.Language.tts_voice` overrides it per language for anybody who
    # decides Telugu should be read by somebody else.
    #
    # Female, and chosen to match rather than for its own sake. Android's own
    # text-to-speech reads the live announcement in a female voice on this
    # handset, and the bundled clips were Bulbul's male default — so a phone
    # that could do both played a man saying "you got a work message" over a
    # woman saying the actual sentence. Two people talking at once reads as a
    # bug even when both halves are working.
    #
    # Changing this does not change the committed clips. They are recorded by
    # `scripts/generate_announcement_clips.py` and bundled into the APK; this
    # is the voice the *next* recording run will use, and the live path for a
    # message read aloud on the server's side.
    #
    # `priya`, from the list `bulbul:v3` actually accepts. Worth writing down
    # because it is not the same list as v2's: `anushka` is v2's female
    # default, is rejected here with a 400, and the message naming the valid
    # speakers is the only place that says so. Asked of the vendor rather
    # than guessed at twice.
    sarvam_tts_speaker: str = "priya"
    # WAV because it is unambiguous. Bulbul will also return opus, mp3 and
    # flac, and the saving would be real — but a container the player guesses
    # wrong about is a message that silently does not play, and these are at
    # most two thousand characters of speech.
    #
    # Changing this changes the stored object's media type and therefore its
    # key: see `_MIME_BY_CODEC` in providers/sarvam.py and `speech_key` in
    # modules/speech/service.py. Old objects are not rewritten; they are simply
    # no longer found, and the next listener pays for one synthesis again.
    sarvam_tts_codec: str = "wav"
    # 24 kHz is bulbul:v3's default and the lowest rate that still sounds like
    # a person rather than a telephone. Speech is the whole point here.
    sarvam_tts_sample_rate: int = 24_000

    # --- email (SMTP) ---
    # Kept, and no longer what production uses. The original reasoning —
    # that a relay is something every host already has, and that a vendor
    # account would buy nothing at one message per forgotten password — was
    # sound everywhere except the host this actually runs on: Render's free
    # instances block outbound SMTP entirely. See the Resend block below.
    #
    # Still the right driver on a host that permits it, and still what the
    # local Mailpit container speaks, which is why it is a driver rather
    # than deleted code. `TOKTOK_MAIL_DRIVER` picks.
    #
    # The compose file already runs Mailpit on 1025 with no TLS and no
    # auth, which is why the defaults are what they are: `npm run
    # infra:up` plus `TOKTOK_MAIL_DRIVER=smtp` is a working outbox at
    # http://localhost:8025.
    smtp_host: str | None = "localhost"
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: str | None = None
    # Off by default because Mailpit does not offer STARTTLS. Any managed
    # relay on 587 needs it on, and sending credentials over a connection
    # that never negotiated it is how a reset link ends up in a log
    # somewhere between here and the recipient.
    smtp_use_tls: bool = False
    # Short. Somebody is watching a form submit, and a relay that has not
    # answered in ten seconds is not about to.
    smtp_timeout_seconds: float = 10.0
    # The envelope sender. A relay will refuse a message without one, and
    # most will refuse one whose domain they do not host.
    mail_from: str | None = "no-reply@toktok.local"
    mail_from_name: str = "Tok-Tok"

    # --- email (Resend, over HTTPS) ---
    # The driver production actually uses, and the reason is the network
    # rather than the protocol: Render's free instances block outbound SMTP
    # on 25, 465 and 587, with no setting that opens them. Port 443 is open
    # everywhere.
    #
    # The failure that led here is worth keeping, because nothing reported
    # it: the SMTP connect would hang until it timed out, and
    # `POST /v1/auth/password/forgot` answers 202 whether or not the message
    # was sent — deliberately, so it cannot be used to enumerate accounts. So
    # every locked-out person was told a link was coming and none ever was.
    #
    # Absent by default, like every other key here, so the stack still boots
    # keyless. `ResendMailProvider` refuses to construct without it.
    resend_api_key: str | None = None
    resend_base_url: str = "https://api.resend.com"
    # Short, like the SMTP timeout and for the same reason: somebody is
    # watching a form submit, and an API that has not answered in ten seconds
    # is not about to.
    resend_timeout_seconds: float = 10.0
    # Where a reset link points. The API cannot know its own front end —
    # the two are separate services and the web app moves ports locally —
    # so the base of the URL is configuration rather than a guess.
    web_base_url: str = "http://localhost:3000"

    # --- Anthropic (intent, and the judgement the rules decline) ---
    # Absent by default so the stack boots keyless on the rule-based parser,
    # which handles the explicit phrasings and declines the rest. The adapter
    # refuses to construct without a key — a startup error naming the setting,
    # rather than a sentence nobody could read an hour later.
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-opus-5"
    # Low on purpose. This is extraction from a single spoken sentence, not
    # analysis, and somebody is waiting on the confirmation card it produces.
    # Thinking stays on: disabling it is what makes a model write a tool call
    # into its prose instead of calling the tool.
    anthropic_effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    # Shorter than Sarvam's, for the same reason as Firebase's: this sits in
    # front of somebody watching a spinner, and a slow answer they have given
    # up on is worth less than a prompt refusal they can retry.
    anthropic_timeout_seconds: float = 30.0

    # --- Google Gemini (intent, and the embeddings nothing else provides) ---
    # The only configured provider that serves embeddings, so document search
    # depends on this driver specifically — see providers/google.py.
    google_api_key: str | None = None
    # Not a 2.5 model. Google restricted the 2.5 generation to projects that
    # had already been calling them, so a key issued today gets a 4xx on every
    # generateContent while embeddings keep working — which reads as "the AI
    # is broken" rather than as a model that is not there. That is exactly how
    # it presented: voice, reminders and document answers all failed at once
    # while uploads indexed fine.
    # Lite, and not as a compromise. Every call this app makes is a short
    # structured extraction — one sentence to an intent, six passages to an
    # answer — and the heavier flash model is built for long-horizon agent
    # work none of that resembles. It was also visibly contended: a third of
    # requests came back 429 or 503 while the lite tier sat idle. Cheaper,
    # faster, higher quota, and no worse at the job.
    google_model: str = "gemini-3.5-flash-lite"
    # Where to go when the model above is busy rather than broken.
    #
    # Overload is per-model: measured during one outage, flash-lite returned
    # 503 on four attempts in five while this one answered every time, on the
    # same key in the same minute. A fallback rather than a replacement,
    # because the cheaper model is the right default and the extra cost is
    # then only paid during an outage — which is exactly when it is worth
    # paying. Set it to the same value as `google_model` to disable the
    # fallback and fail instead.
    google_fallback_model: str = "gemini-3.5-flash"
    # --- the free end of the chain ---
    #
    # Groq, behind both Gemini models. Absent key means the chain simply
    # ends at Gemini — this is additive, and a deployment that has never
    # heard of Groq behaves exactly as it did.
    #
    # The model is the only one on Groq's documented lineup that does both
    # vision and schema-constrained JSON, so "cheapest that supports vision
    # and structured output" has one candidate rather than a shortlist.
    # Settable because Groq's lineup moves often and that should be a
    # dashboard change rather than a deploy.
    groq_api_key: str = ""
    groq_model: str = "qwen/qwen3.8-27b"
    groq_timeout_seconds: float = 30.0
    # Embeddings are a separate lineage and this one is still current. It also
    # cannot be changed casually: `document_chunks.embedding` is Vector(1536),
    # and a model with a different width means re-embedding every document.
    google_embedding_model: str = "gemini-embedding-001"
    # Shorter than Sarvam's, for the same reason as Firebase's: somebody is
    # watching a spinner, and a prompt refusal they can retry is worth more
    # than a slow answer they have given up on.
    google_timeout_seconds: float = 30.0

    # --- Firebase (push) ---
    # The service account key from Project settings -> Service accounts, as
    # JSON, as a path to the downloaded file, or base64 of either. All three
    # are accepted because the newlines inside `private_key` do not survive
    # most hosting dashboards, and base64 is how people work around that —
    # see providers/firebase.py.
    #
    # Absent by default, so the stack still boots keyless with the stub push
    # driver: nothing is sent, and nothing fails.
    firebase_credentials: str | None = None
    # Only needed when the service account has access to several projects.
    # Normally the key names its own.
    firebase_project_id: str | None = None
    # Short on purpose, unlike Sarvam's. Push is best-effort and runs inside a
    # cron sweep that has other reminders waiting; a device that cannot be
    # reached in ten seconds is better abandoned until the next notification
    # than allowed to hold the batch.
    firebase_timeout_seconds: float = 10.0

    # --- languages (the registry P6 expands) ---
    default_language: str = "en-IN"
    supported_languages: CsvList = Field(default_factory=lambda: ["en-IN", "hi-IN", "te-IN"])

    # --- background work ---
    # Host the ARQ worker inside the API process instead of running it as its
    # own service. Off by default, because a separate worker is the right
    # shape: the API enqueues by name, never imports a task, and a slow job
    # cannot touch request latency.
    #
    # Turned on where there is nowhere to put a second service — Render has no
    # free tier for background workers, so the real choice there is not "one
    # process or two" but "one process or no worker at all", and no worker
    # means no push and no reminders. See toktok/embedded_worker.py.
    run_worker_in_api: bool = False

    #: Asserts that a standalone worker service is deployed and running.
    #:
    #: Nothing can detect this from inside the API — a worker is a different
    #: process, possibly on a different host — so it is an assertion by whoever
    #: configured the deployment rather than a discovered fact. It exists
    #: because the dangerous arrangement is not two workers but *none*, and
    #: none is completely silent: the API serves traffic, `/health` is green,
    #: and no reminder ever fires.
    #:
    #: Two workers, for the record, are merely wasteful rather than harmful.
    #: `arq.cron` defaults to `unique=True` and enqueues each scheduled run
    #: under the job id `<name>:<next_run_ms>`, so a second worker's attempt at
    #: the same instant is rejected by Redis and the sweep still runs once.
    #: That is worth writing down because it is the opposite of what one would
    #: assume, and it is why this is a guard against zero rather than two.
    external_worker: bool = False

    # --- the obligation engine ---
    # Which of the two commitment paths delivers. One setting, both paths, and
    # deliberately not two: with both on, the same person is nudged twice about
    # the same promise; with both off, nobody is reminded of anything.
    #
    #   True  — the obligation engine nudges. `AssistService` keeps reading
    #           messages and keeps writing `message_intents`, which is the
    #           audit trail and the mark the thread shows, and stops creating
    #           reply watches and reminders. See
    #           `AssistService.schedules_its_own_reminders`.
    #   False — the arrangement up to Phase 2: the old path reminds, the
    #           obligation engine records silently and the sweep logs what it
    #           would have said.
    #
    # Off by default, deliberately, even though everything behind it is built
    # and tested. Phase 3 wrote the delivery path, the escalation, the quiet
    # hours and the corpus that makes "ordinary conversation nudges nobody" a
    # tested claim — and then left the switch alone, because flipping it is the
    # moment real phones start buzzing and that is a decision to take on
    # purpose rather than to inherit from a merge.
    #
    # So the deployed behaviour is unchanged by Phase 3: the old path still
    # schedules exactly what it scheduled before, the obligation engine still
    # records silently, and the sweep still logs what it would have said. The
    # switchover is one line, whenever somebody chooses it.
    #
    # Turning it on is complete in both directions. Both halves read this one
    # setting, so the old path stops scheduling in the same breath as the new
    # one starts, and turning it back off restores the old arrangement
    # immediately — there is no value that leaves both nudging or neither.
    obligations_notify: bool = False

    # --- the obligation views (Phase 2) ---
    # Who sees the four obligation views instead of the seven reminder
    # categories. A list of user ids, plus an everybody switch.
    #
    # Per-user rather than global because this replaces the navigation of a
    # screen people already use. The rollout wants a handful of real users on
    # it first, and the way back has to be a config change rather than a
    # revert — which is also why the old categories stay in the clients rather
    # than being deleted in this phase.
    #
    # Read-only views, so there is no notification risk either way, and the
    # flag is about the UI being right rather than about safety.
    obligations_ui_for_all: bool = False
    obligations_ui_for: CsvList = Field(default_factory=list)

    def obligations_ui_enabled(self, user_id: str) -> bool:
        """Whether this person gets the four views."""
        return self.obligations_ui_for_all or user_id in self.obligations_ui_for

    # --- observability ---
    log_level: str = "INFO"
    log_json: bool = False

    @field_validator("database_url", mode="before")
    @classmethod
    def _accept_a_pasted_connection_string(cls, value: object) -> object:
        """Take the URL a hosting provider gives you, as given.

        Every managed Postgres hands out a `postgresql://` URL with libpq's
        query parameters attached — Neon's looks like

            postgresql://user:pw@host/db?sslmode=require&channel_binding=require

        and none of those three parts survives contact with this stack.
        SQLAlchemy reads the bare `postgresql://` scheme as psycopg2, which is
        not installed; asyncpg then rejects `sslmode` and `channel_binding`
        outright, because it spells the same setting `ssl`.

        So the value is normalised here rather than in a deploy note asking
        somebody to hand-edit a connection string. A pasted URL that needed
        three silent corrections would be discovered as a container that will
        not boot, and the error names a missing psycopg2 rather than the
        thing that is actually wrong.

        `ssl=require` is added when a parameter asked for SSL, so a hosted
        database keeps the encryption it insisted on. A plain local URL is
        left exactly as it is.

        The wrapper-stripping is not defensiveness for its own sake. Neon's
        dashboard offers the same credentials under several tabs, and the
        `psql` one hands you a whole shell command:

            psql 'postgresql://user:pw@host/db?sslmode=require'

        Pasted into a settings field that wants a URL, that produced
        "Could not parse SQLAlchemy URL from given URL string" — twenty
        lines of traceback naming SQLAlchemy's parser and not the thing
        actually wrong, which is that the value has `psql '` on the front.
        """
        if not isinstance(value, str) or not value.strip():
            return value

        url = value.strip()

        # `psql <url>`, from the dashboard tab of the same name.
        if url.startswith("psql "):
            url = url[len("psql ") :].strip()
        # Quotes that came along with a shell command, or were added by
        # somebody being careful.
        if len(url) >= 2 and url[0] == url[-1] and url[0] in "\"'":
            url = url[1:-1].strip()

        # Whitespace anywhere inside it, which is always a paste artefact: a
        # long connection string wrapped across two lines in a terminal or a
        # textarea, and the newline came along. A correctly formed URL cannot
        # contain literal whitespace — a space in a password has to be
        # percent-encoded — so removing it can only ever help.
        #
        # This one is worth the trouble because it is invisible. The newline
        # lands inside the hostname, DNS has never heard of the result, and
        # the error prints a host that looks exactly right.
        url = "".join(url.split())
        # Only the bare scheme is rewritten: `+asyncpg` is already right, and
        # `+psycopg` would be a deliberate choice worth respecting.
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
        elif url.startswith("postgres://"):
            # The scheme Heroku popularised, which SQLAlchemy refuses.
            url = url.replace("postgres://", "postgresql+asyncpg://", 1)

        if "+asyncpg" not in url or "?" not in url:
            return url

        base, _, query = url.partition("?")
        kept: list[str] = []
        wants_ssl = False
        for parameter in query.split("&"):
            name, _, setting = parameter.partition("=")
            if name == "sslmode":
                # `disable` is the only value that does not mean "use TLS".
                wants_ssl = setting not in ("disable", "allow")
            elif name == "channel_binding":
                continue  # libpq-only; asyncpg has no equivalent
            elif parameter:
                kept.append(parameter)

        if wants_ssl and not any(p.startswith("ssl=") for p in kept):
            kept.append("ssl=require")
        return f"{base}?{'&'.join(kept)}" if kept else base

    @model_validator(mode="after")
    def _guard_shared_environments(self) -> Settings:
        """Refuse to start a shared environment with development defaults.

        A placeholder JWT secret reaching staging would let anyone mint a
        valid token for any account. Catching it at import time is the only
        point where it is still cheap.

        The provider check lives in this method rather than in a validator of
        its own, so the order the failures are reported in is statement order
        rather than whatever order pydantic happens to run model validators in.
        A secret anybody can guess is worse news than an unconfigured vendor,
        and should be the sentence somebody reads first.
        """
        if self.env in ("staging", "production"):
            if self.jwt_secret == DEV_JWT_SECRET:
                raise ValueError(
                    "TOKTOK_JWT_SECRET is still the development placeholder. "
                    "Generate one with: "
                    'python -c "import secrets; print(secrets.token_urlsafe(48))"'
                )
            if len(self.jwt_secret) < MIN_JWT_SECRET_BYTES:
                raise ValueError(
                    f"TOKTOK_JWT_SECRET must be at least {MIN_JWT_SECRET_BYTES} "
                    f"characters for {self.jwt_algorithm}."
                )
            if self.debug:
                raise ValueError("TOKTOK_DEBUG must be false outside local development.")

            stubbed = self._stub_drivers()
            if stubbed:
                # Every one of them, in one message. Reporting the first and
                # stopping would make configuring a deployment a sequence of
                # failed boots, one per driver, each telling you about the next.
                names = ", ".join(stubbed)
                raise ValueError(
                    f"{names} {'is' if len(stubbed) == 1 else 'are'} set to "
                    f"{STUB_DRIVER!r}, which is not allowed when TOKTOK_ENV is "
                    f"{self.env!r}. A stub provider returns placeholder output "
                    f"instead of failing, so there is no symptom to notice — the "
                    f"transcript, translation or spoken audio is simply invented "
                    f"and the request succeeds, the notification is dropped, or "
                    f"the mail is written to the log instead of sent. Set "
                    f"{'it' if len(stubbed) == 1 else 'each of them'} to a real "
                    f"driver, with the matching API key."
                )

            # Both at once is not a configuration, it is a leftover. Refusing
            # it is what makes the flag temporary: the moment a relay is set
            # up, the deploy fails until the testing-phase flag comes out, so
            # there is no arrangement where SMTP is configured and silently
            # unused.
            if self.email_delivery_disabled and self.mail_driver in REAL_MAIL_DRIVERS:
                raise ValueError(
                    f"TOKTOK_EMAIL_DELIVERY_DISABLED is set while "
                    f"TOKTOK_MAIL_DRIVER is {self.mail_driver!r}. That pair "
                    f"says both that email is deliberately off and that a "
                    f"real mailer should carry it. Remove "
                    f"TOKTOK_EMAIL_DELIVERY_DISABLED now that there is "
                    f"somewhere for mail to go."
                )

            # Mail, once it is real, needs somewhere to send from and to point
            # at. Checked at boot rather than on the first password reset: the
            # SMTP adapter refuses to construct without these, but that failure
            # arrives when somebody is already locked out and waiting, and the
            # forgot-password endpoint answers 202 regardless — so nothing would
            # surface it.
            # Case-folded, like `_is_loopback` does: `LocalHost` resolves to the
            # same machine, and a guard that a capitalisation walks past is not
            # a guard.
            if self.mail_driver == "smtp" and (
                not self.smtp_host or self.smtp_host.strip().lower() in _LOCAL_HOSTS
            ):
                raise ValueError(
                    f"TOKTOK_SMTP_HOST is {self.smtp_host!r}, which is this "
                    f"machine. Set it to the relay that will actually carry "
                    f"password-reset mail."
                )

            # The key is also refused by the adapter's constructor, and that is
            # not enough on its own: the adapter is built lazily, on the first
            # request that needs one. So a deploy with the driver set and no key
            # is not a failed boot naming the setting — it is a healthy
            # service, a green `/ready`, and a locked-out person being told a
            # link is on the way.
            if self.mail_driver == "resend" and not self.resend_api_key:
                raise ValueError(
                    "TOKTOK_MAIL_DRIVER is 'resend' but TOKTOK_RESEND_API_KEY "
                    "is not set. Password-reset mail goes out over Resend's "
                    "HTTPS API because Render blocks outbound SMTP, and "
                    "without the key nothing is sent — while the endpoint "
                    "still answers 202, so nothing reports it."
                )

            # Shared by both mailers, because both need somewhere to send
            # *from* and neither will accept a message without it. Resend
            # additionally refuses any domain the account has not verified,
            # which on a fresh account means the only sender that works is the
            # one it gives you — see render.yaml.
            if self.mail_driver in REAL_MAIL_DRIVERS and (
                not self.mail_from or self.mail_from.strip().lower().endswith(".local")
            ):
                raise ValueError(
                    f"TOKTOK_MAIL_FROM is {self.mail_from!r}. A mailer will "
                    f"refuse a message without an envelope sender, and most "
                    f"refuse one whose domain they do not host."
                )

            # Exactly one worker arrangement, stated rather than inferred.
            #
            # Neither is the failure that matters: the scheduled sweeps are the
            # only thing that fires a reminder or sends a push, and an API with
            # no worker behind it serves every request perfectly while doing
            # none of that. There is no symptom until somebody notices a
            # reminder that never arrived, by which time it is hours late.
            #
            # Both is not harmful — see `external_worker` — but it is still a
            # configuration nobody chose, so it is refused and has to be
            # resolved deliberately.
            if self.run_worker_in_api == self.external_worker:
                arrangement = "both" if self.run_worker_in_api else "neither"
                raise ValueError(
                    f"TOKTOK_RUN_WORKER_IN_API and TOKTOK_EXTERNAL_WORKER are "
                    f"{arrangement} set, so it is not clear what runs the "
                    f"reminder and obligation sweeps. Set exactly one: "
                    f"TOKTOK_RUN_WORKER_IN_API=true to host the queue inside "
                    f"this process, or TOKTOK_EXTERNAL_WORKER=true to assert "
                    f"that the toktok-worker service is deployed. With neither, "
                    f"nothing is swept and no reminder ever fires."
                )

            # A reset link is only useful if it points at the deployed web app.
            # Left at the default it points at the operator's own laptop, so
            # every link in every reset mail is dead — and nothing reports it,
            # because sending succeeded.
            if _is_loopback(self.web_base_url):
                raise ValueError(
                    f"TOKTOK_WEB_BASE_URL is {self.web_base_url!r}, which is "
                    f"this machine. Password-reset links are built from it, so "
                    f"set it to the deployed web origin — the same one in "
                    f"TOKTOK_CORS_ORIGINS."
                )
        return self

    def _stub_drivers(self) -> list[str]:
        """The guarded drivers still set to the stub, as variable names.

        Returns what somebody has to go and change, spelled the way it appears
        in a deploy configuration — not the field name, which is not what they
        will be looking for.
        """
        prefix = self.model_config.get("env_prefix", "")
        # The one documented exemption. Scoped to `mail_driver` on purpose:
        # the flag says email is off, which is not a reason to accept an
        # invented transcript or a dropped notification.
        excused = {"mail_driver"} if self.email_delivery_disabled else frozenset()
        return [
            f"{prefix}{field.upper()}"
            for field in GUARDED_DRIVERS
            if field not in excused and getattr(self, field) == STUB_DRIVER
        ]

    @property
    def is_production(self) -> bool:
        return self.env in ("staging", "production")

    @property
    def cors_origin_regex(self) -> str | None:
        """Accept any localhost port during local development.

        Next.js silently moves to the next free port when 3000 is taken, and
        the backend then rejects every request from it — which surfaces in the
        browser as a bare "ERR_FAILED" with no hint that CORS was the cause.
        Pinning the allowlist to one port makes the dev setup fragile for no
        security gain, because anything already running on the developer's own
        machine could reach the API regardless.

        Local only. Staging and production keep the strict list, where the
        origin genuinely is a security boundary.
        """
        if self.is_production:
            return None
        return r"http://(localhost|127\.0\.0\.1)(:\d+)?"

    @property
    def sync_database_url(self) -> str:
        """Alembic runs sync; strip the asyncpg driver for it."""
        return self.database_url.replace("+asyncpg", "")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
