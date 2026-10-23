"""Configuration parsing and the shared-environment guard."""

from __future__ import annotations

import re
from typing import Any, ClassVar

import pytest
from pydantic import ValidationError

from toktok.config import DEV_JWT_SECRET, GUARDED_DRIVERS, Settings
from toktok.realtime.server import realtime_allowed_origins

GOOD_SECRET = "a" * 48


def build(**overrides: Any) -> Settings:
    # _env_file=None so a developer's local .env cannot change the result.
    return Settings(_env_file=None, **overrides)


#: Drivers that name a vendor rather than the stub.
#:
#: Config validation and provider resolution are separate concerns, so these
#: only have to be values `ProviderDriver` permits — whether an adapter for
#: each exists in the registry yet is `providers/registry.py`'s business and
#: not something a settings test should assert.
REAL_DRIVERS: dict[str, Any] = {
    "asr_driver": "sarvam",
    "tts_driver": "sarvam",
    "translation_driver": "sarvam",
    "mail_driver": "smtp",
    "push_driver": "firebase",
    "llm_driver": "google",
    "geocoding_driver": "nominatim",
}

#: What a real relay and a deployed front end look like.
#:
#: Separate from `REAL_DRIVERS` because these are not drivers: choosing `smtp`
#: is only half the configuration, and the other half is where to send from and
#: what a reset link should point at.
REAL_DELIVERY: dict[str, Any] = {
    "smtp_host": "smtp.relay.example.com",
    "mail_from": "no-reply@toktok.example.com",
    "web_base_url": "https://toktok.example.com",
    # One worker arrangement, because the guard refuses "neither" and the
    # deployed blueprint hosts the queue inside the API.
    "run_worker_in_api": True,
}


def production(**overrides: Any) -> Settings:
    """A shared environment that satisfies every startup guard.

    So a test about CORS says what it is about in its one override, rather than
    restating the four unrelated values it needs to get past validation — and
    so a guard added later is one change here instead of one per call site.
    """
    base: dict[str, Any] = {
        "env": "production",
        "jwt_secret": GOOD_SECRET,
        **REAL_DRIVERS,
        **REAL_DELIVERY,
    }
    return build(**{**base, **overrides})


class TestListParsing:
    def test_accepts_comma_separated(self) -> None:
        settings = build(cors_origins="http://a.test, http://b.test")
        assert settings.cors_origins == ["http://a.test", "http://b.test"]

    def test_accepts_json_array(self) -> None:
        settings = build(supported_languages='["en-IN", "ta-IN"]')
        assert settings.supported_languages == ["en-IN", "ta-IN"]

    def test_accepts_a_real_list(self) -> None:
        assert build(cors_origins=["http://c.test"]).cors_origins == ["http://c.test"]


class TestSharedEnvironmentGuard:
    def test_local_tolerates_the_dev_secret(self) -> None:
        """Local development must stay zero-configuration."""
        assert build(env="local").jwt_secret == DEV_JWT_SECRET

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_rejects_the_dev_secret(self, env: str) -> None:
        with pytest.raises(ValidationError, match="development placeholder"):
            build(env=env)

    def test_rejects_a_short_secret(self) -> None:
        with pytest.raises(ValidationError, match="at least 32"):
            build(env="production", jwt_secret="too-short")

    def test_rejects_debug(self) -> None:
        with pytest.raises(ValidationError, match="TOKTOK_DEBUG"):
            build(env="production", jwt_secret=GOOD_SECRET, debug=True)

    def test_accepts_a_properly_configured_production(self) -> None:
        settings = production()
        assert settings.is_production
        assert settings.debug is False


class TestNoStubProvidersInProduction:
    """A stub provider in a shared environment has no symptom.

    Every driver defaults to `stub` so a clean checkout runs keyless, and the
    stubs return placeholder output rather than failing. `TOKTOK_ASR_DRIVER`
    reached production as `stub` and stayed there behind a healthy service and
    a green `/ready` — these tests are what makes that a failed boot instead.
    """

    @pytest.mark.parametrize("env", ["staging", "production"])
    @pytest.mark.parametrize(
        "field, variable",
        [
            ("asr_driver", "TOKTOK_ASR_DRIVER"),
            ("tts_driver", "TOKTOK_TTS_DRIVER"),
            ("translation_driver", "TOKTOK_TRANSLATION_DRIVER"),
            ("mail_driver", "TOKTOK_MAIL_DRIVER"),
            ("push_driver", "TOKTOK_PUSH_DRIVER"),
            ("llm_driver", "TOKTOK_LLM_DRIVER"),
        ],
    )
    def test_rejects_each_stub_driver(self, env: str, field: str, variable: str) -> None:
        with pytest.raises(ValidationError, match=variable):
            production(env=env, **{field: "stub"})

    def test_guards_every_driver_that_defaults_to_stub(self) -> None:
        """The list is the whole point, so an unguarded stub default is a bug.

        `storage_driver` is the one exception and has to stay one: it defaults
        to `s3`, so it is not a stub default at all, and its in-memory stub
        fails loudly on the first restart rather than quietly.
        """
        defaults_to_stub = {
            name
            for name, field in Settings.model_fields.items()
            if name.endswith("_driver") and field.default == "stub"
        }
        assert defaults_to_stub == set(GUARDED_DRIVERS), (
            "a driver defaulting to 'stub' is not in GUARDED_DRIVERS, so a "
            "deployment can run it with no symptom"
        )

    @pytest.mark.parametrize("env", ["local", "test"])
    def test_development_environments_still_run_keyless(self, env: str) -> None:
        """The whole point of the stubs. Breaking this breaks a fresh clone."""
        settings = build(env=env)
        assert settings.asr_driver == "stub"
        assert settings.tts_driver == "stub"
        assert settings.translation_driver == "stub"
        assert settings.mail_driver == "stub"

    def test_accepts_production_with_sarvam_asr(self) -> None:
        settings = production()
        assert settings.asr_driver == "sarvam"
        assert settings.is_production

    def test_names_every_stub_driver_at_once(self) -> None:
        """One failed boot, not one per driver.

        Reporting the first and stopping would make configuring a deployment a
        sequence of failed starts, each telling you about the next one.
        """
        with pytest.raises(ValidationError) as caught:
            build(env="production", jwt_secret=GOOD_SECRET)

        message = str(caught.value)
        for variable in (
            "TOKTOK_ASR_DRIVER",
            "TOKTOK_TTS_DRIVER",
            "TOKTOK_TRANSLATION_DRIVER",
            "TOKTOK_MAIL_DRIVER",
            "TOKTOK_PUSH_DRIVER",
            "TOKTOK_LLM_DRIVER",
        ):
            assert variable in message, variable

    def test_the_message_says_what_is_wrong_and_where(self) -> None:
        with pytest.raises(ValidationError) as caught:
            production(asr_driver="stub")

        message = str(caught.value)
        assert "TOKTOK_ASR_DRIVER" in message
        assert "stub" in message
        # The environment is named, because the same value is correct locally.
        assert "production" in message
        # And the others, correctly configured, are not blamed.
        assert "TOKTOK_TTS_DRIVER" not in message

    def test_a_weak_secret_is_reported_before_an_unconfigured_vendor(self) -> None:
        """Statement order in the guard, asserted.

        A secret anybody can guess is worse news than a missing vendor key, and
        is the sentence somebody should read first.
        """
        with pytest.raises(ValidationError, match="development placeholder"):
            build(env="production")

    def test_only_storage_is_left_unguarded(self) -> None:
        """Scope, written down. Changing it should break this test deliberately.

        It did: this previously asserted that `llm_driver` and `push_driver`
        were out of scope, on the grounds that they are declared explicitly in
        `render.yaml`. That is a reason they are usually set, not a reason an
        unset one would be noticed — so they are guarded now, along with
        `mail_driver`.

        `storage_driver` is the one that stays out, and for a different reason
        entirely: it does not default to `stub`, and its in-memory stub loses
        every object on restart, so it fails loudly rather than quietly.
        """
        assert "storage_driver" not in GUARDED_DRIVERS
        assert Settings.model_fields["storage_driver"].default == "s3"


class TestMailIsRealBeforeAnybodyNeedsIt:
    """A deployment that cannot send mail must not start.

    This is the one guard whose absence has no symptom at all.
    `POST /v1/auth/password/forgot` answers 202 whether or not the address
    exists — deliberately, so it cannot be used to enumerate accounts — and
    both clients say a link is on its way. So a stubbed or misdirected relay
    looks exactly like a working one from outside, and the only person who
    finds out is somebody already locked out of their account.

    The SMTP adapter does refuse to construct without a host or sender, but
    that failure arrives on the first reset attempt rather than at boot, which
    is far too late to be useful.
    """

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_refuses_a_relay_on_this_machine(self, env: str) -> None:
        with pytest.raises(ValidationError, match="TOKTOK_SMTP_HOST"):
            production(env=env, smtp_host="localhost")

    def test_refuses_a_missing_relay(self) -> None:
        with pytest.raises(ValidationError, match="TOKTOK_SMTP_HOST"):
            production(smtp_host=None)

    def test_refuses_the_placeholder_sender(self) -> None:
        """`no-reply@toktok.local` is the development default; no relay hosts it."""
        with pytest.raises(ValidationError, match="TOKTOK_MAIL_FROM"):
            production(mail_from="no-reply@toktok.local")

    @pytest.mark.parametrize("host", ["LocalHost", "LOCALHOST", "  localhost  "])
    def test_capitalisation_does_not_walk_past_the_relay_check(self, host: str) -> None:
        """A guard a different spelling gets past is not a guard.

        `_is_loopback` case-folds, so this one has to as well — otherwise
        `TOKTOK_SMTP_HOST=LocalHost` boots happily and sends nothing.
        """
        with pytest.raises(ValidationError, match="TOKTOK_SMTP_HOST"):
            production(smtp_host=host)

    @pytest.mark.parametrize("sender", ["no-reply@toktok.LOCAL", "No-Reply@TokTok.Local"])
    def test_capitalisation_does_not_walk_past_the_sender_check(self, sender: str) -> None:
        with pytest.raises(ValidationError, match="TOKTOK_MAIL_FROM"):
            production(mail_from=sender)

    def test_does_not_ask_for_a_relay_when_mail_is_stubbed_locally(self) -> None:
        """The checks are about a real relay, so they only apply to one."""
        settings = build(env="local")
        assert settings.mail_driver == "stub"
        assert settings.smtp_host == "localhost"

    def test_accepts_a_real_relay(self) -> None:
        settings = production()
        assert settings.mail_driver == "smtp"
        assert settings.smtp_host == "smtp.relay.example.com"


class TestEmailIsOffOnPurposeForNow:
    """Email delivery is disabled for the testing phase, and only barely.

    No relay account exists yet; one comes after the APK and the rest of the
    features have been tested end to end. The honest way to express that is
    not to weaken the guard above — it is there because a stubbed mailer has
    no symptom — but to make the exemption something a deployment has to say
    out loud, scoped to the one driver, and impossible to leave behind.

    These tests are the shape of "temporary". If the flag ever stops being
    required, stops being narrow, or stops being refused next to a real
    relay, one of them fails.
    """

    #: Email off, and no relay settings at all — the deployed arrangement.
    OFF: ClassVar[dict[str, Any]] = {
        "mail_driver": "stub",
        "email_delivery_disabled": True,
        "smtp_host": None,
        "mail_from": None,
    }

    def test_the_arrangement_render_will_run_boots(self) -> None:
        settings = production(**self.OFF)
        assert settings.mail_driver == "stub"
        assert settings.email_delivery_disabled is True

    def test_the_stub_on_its_own_is_still_refused(self) -> None:
        """The guard is intact: forgetting a relay still fails the boot.

        This is the test that keeps the exemption from being a removal. A
        deployment that simply leaves `TOKTOK_MAIL_DRIVER` unset — the
        accident the guard was added for — is rejected exactly as before,
        because saying nothing is not the same as saying email is off.
        """
        with pytest.raises(ValidationError, match="TOKTOK_MAIL_DRIVER"):
            production(mail_driver="stub", smtp_host=None, mail_from=None)

    def test_the_flag_cannot_outlive_the_relay(self) -> None:
        """Configuring SMTP forces the flag out, rather than ignoring it.

        Without this the finish of the testing phase has a quiet failure in
        it: somebody adds the relay, leaves the flag, and the deployment
        keeps writing reset links to the log while looking configured.
        """
        with pytest.raises(ValidationError, match="TOKTOK_EMAIL_DELIVERY_DISABLED"):
            production(email_delivery_disabled=True)

    @pytest.mark.parametrize(
        ("field", "value"),
        [("smtp_host", None), ("smtp_host", "localhost"), ("mail_from", "x@toktok.local")],
    )
    def test_no_relay_is_demanded_while_email_is_off(self, field: str, value: Any) -> None:
        """Those checks are about a relay, and there is no relay to check."""
        assert production(**{**self.OFF, field: value}).mail_driver == "stub"

    @pytest.mark.parametrize("driver", [d for d in GUARDED_DRIVERS if d != "mail_driver"])
    def test_it_excuses_the_mailer_and_nothing_else(self, driver: str) -> None:
        """Email being off is not a reason to accept an invented transcript.

        The other five stubs fail differently and worse: they return
        plausible output instead of nothing, so the request succeeds and the
        content is fiction.
        """
        with pytest.raises(ValidationError, match=driver.upper()):
            production(**{**self.OFF, driver: "stub"})

    def test_where_the_reset_link_points_still_matters(self) -> None:
        """The link is logged rather than sent, which does not make it decorative.

        It is still the credential, and an operator reading it out of the log
        to unlock somebody needs it to point at the deployed web app rather
        than at whoever ran the deploy.
        """
        with pytest.raises(ValidationError, match="TOKTOK_WEB_BASE_URL"):
            production(**self.OFF, web_base_url="http://localhost:3000")

    def test_the_flag_is_not_needed_locally(self) -> None:
        """Local development already runs the stub; the flag is a production word."""
        settings = build(env="local")
        assert settings.email_delivery_disabled is False
        assert settings.mail_driver == "stub"


class TestExactlyOneWorkerArrangement:
    """Something has to run the sweeps, and the guard is what says so.

    The scheduled sweeps are the only thing that fires a reminder or sends a
    push. An API deployed with no worker behind it serves every request
    perfectly, keeps `/health` green, and quietly never reminds anybody — so
    the arrangement is asserted at boot rather than discovered weeks later.
    """

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_refuses_no_worker_at_all(self, env: str) -> None:
        """The dangerous one. Both flags false means nothing sweeps."""
        with pytest.raises(ValidationError, match="neither"):
            production(env=env, run_worker_in_api=False, external_worker=False)

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_refuses_an_unchosen_double(self, env: str) -> None:
        """Not harmful, but nobody chose it.

        Two workers do not double-deliver: `arq.cron` defaults to
        `unique=True` and enqueues each run as `<name>:<next_run_ms>`, so the
        second worker's attempt at the same instant is rejected by Redis. It is
        refused because it is a configuration that happened rather than one
        somebody decided.
        """
        with pytest.raises(ValidationError, match="both"):
            production(env=env, run_worker_in_api=True, external_worker=True)

    def test_accepts_the_queue_inside_the_api(self) -> None:
        settings = production(run_worker_in_api=True, external_worker=False)
        assert settings.run_worker_in_api is True

    def test_accepts_a_standalone_worker(self) -> None:
        settings = production(run_worker_in_api=False, external_worker=True)
        assert settings.external_worker is True

    def test_local_development_is_not_interrogated(self) -> None:
        """A fresh clone has no worker and should not need to say so."""
        settings = build(env="local")
        assert settings.run_worker_in_api is False
        assert settings.external_worker is False


class TestResetLinksPointAtTheDeployedWeb:
    """A reset link built from the default points at the operator's laptop.

    Sending succeeds, so nothing reports it; every link in every reset mail is
    simply dead. `credentials.py` builds the URL from `web_base_url`, which is
    the only thing that decides this.
    """

    @pytest.mark.parametrize(
        "url",
        [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://[::1]:3000",
            # The Android emulator's alias for the host loopback, which is the
            # mobile app's development default and just as unreachable here.
            "http://10.0.2.2:3000",
            "http://host.docker.internal:3000",
        ],
    )
    def test_refuses_a_loopback_web_url(self, url: str) -> None:
        with pytest.raises(ValidationError, match="TOKTOK_WEB_BASE_URL"):
            production(web_base_url=url)

    @pytest.mark.parametrize(
        "url",
        [
            "https://toktok.example.com",
            # Contains "local" but is a real host. Matching on the substring
            # rather than parsing the hostname would refuse to boot over this,
            # which is a worse failure than the one being prevented.
            "https://toktok.localgov.in",
            "https://localhost.example.com",
        ],
    )
    def test_accepts_a_real_web_url(self, url: str) -> None:
        assert production(web_base_url=url).web_base_url == url

    def test_local_development_keeps_its_default(self) -> None:
        assert build(env="local").web_base_url == "http://localhost:3000"


class TestCorsOrigins:
    """Local development must not break when Next.js moves ports.

    When 3000 is busy Next silently starts on 3001, and a strict allowlist
    then rejects every request from it — which the browser reports as a bare
    "ERR_FAILED" with no mention of CORS. Locally that is a papercut for no
    security gain; in production the origin is a real boundary.
    """

    def test_local_accepts_any_localhost_port(self) -> None:
        pattern = build(env="local").cors_origin_regex
        assert pattern is not None

        matcher = re.compile(pattern)
        for origin in (
            "http://localhost:3000",
            "http://localhost:3002",
            "http://127.0.0.1:8080",
        ):
            assert matcher.fullmatch(origin), origin

    def test_local_still_rejects_other_hosts(self) -> None:
        matcher = re.compile(build(env="local").cors_origin_regex or "")
        for origin in (
            "http://evil.example",
            "https://localhost.evil.example",
            "http://notlocalhost:3000",
        ):
            assert not matcher.fullmatch(origin), origin

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_production_has_no_wildcard(self, env: str) -> None:
        settings = production(env=env)
        assert settings.cors_origin_regex is None


class TestRealtimeOrigins:
    """Socket.IO keeps its own allowlist, separate from the REST middleware.

    It used to mirror the REST policy — any origin locally, the strict list in
    production — and that is exactly what locked the phone out of realtime.
    React Native sets ``Origin`` to the origin of the URL it connects to, the
    API's own, which is the one value a list of *web* origins never contains.
    The handshake was refused with a 403 before authentication ran, so REST
    kept working, the chat list loaded, and the socket said "Offline" forever
    with nothing but a log line to show for it.

    The failure this class now guards against is the fix being undone by
    somebody tidying the two policies back into agreement.
    """

    @pytest.mark.parametrize("env", ["local", "staging", "production"])
    def test_every_environment_accepts_any_origin(self, env: str) -> None:
        settings = production(env=env, cors_origins="https://toktok.example")
        assert realtime_allowed_origins(settings) == "*"

    def test_the_strict_rest_list_does_not_leak_into_realtime(self) -> None:
        """The two policies are deliberately different, not accidentally so.

        REST is protected by an origin because a browser attaches its cookies
        by itself. The socket carries a JWT the client sets by hand, which a
        page on another origin can neither read nor cause to be sent — so the
        origin protects nothing here, and enforcing it only excludes clients
        that have no origin to give.
        """
        settings = production(cors_origins="https://toktok.example")

        assert settings.cors_origins == ["https://toktok.example"]
        assert realtime_allowed_origins(settings) != settings.cors_origins


class TestDerivedValues:
    def test_alembic_url_drops_the_async_driver(self) -> None:
        settings = build(database_url="postgresql+asyncpg://u:p@h:5432/db")
        assert settings.sync_database_url == "postgresql://u:p@h:5432/db"


class TestDeploymentPrerequisites:
    """What a hosted database needs before a migration can run.

    Locally the extensions arrive via `infra/postgres-init.sql`, which
    Postgres runs once on first container boot. A managed database never runs
    that file, so `scripts/prestart.py` creates them instead. Two lists of the
    same three names, in two places, is exactly the pair that drifts — one
    gets a fourth extension and the other finds out in production.
    """

    def test_prestart_creates_every_extension_the_local_stack_does(self) -> None:
        import importlib.util
        from pathlib import Path

        root = Path(__file__).resolve().parents[3]
        init_sql = (root / "infra" / "postgres-init.sql").read_text(encoding="utf-8")

        # Loaded by path rather than imported: `scripts/` is a directory of
        # entry points, not a package, and putting it on `sys.path` for one
        # constant would make it importable from everywhere else too.
        spec = importlib.util.spec_from_file_location("prestart", root / "scripts" / "prestart.py")
        assert spec and spec.loader
        prestart = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(prestart)

        declared = {
            line.split("EXISTS")[1].strip().rstrip(";")
            for line in init_sql.splitlines()
            if "CREATE EXTENSION" in line
        }

        assert declared, "postgres-init.sql stopped declaring extensions"
        assert set(prestart.EXTENSIONS) == declared, (
            "prestart.py and postgres-init.sql disagree about which extensions "
            "the schema needs, so a deploy will differ from a local stack"
        )


class TestPastedConnectionStrings:
    """The URL a hosting provider gives you should just work.

    Neon, Supabase, Heroku and Render all hand out libpq-flavoured URLs, and
    none of them is directly usable here: the bare scheme resolves to
    psycopg2, which is not installed, and asyncpg rejects `sslmode` and
    `channel_binding` because it spells that setting `ssl`. Requiring three
    silent hand-edits before pasting is how a deploy fails on a missing
    psycopg2 and nobody can see why.
    """

    def test_a_neon_url_survives_being_pasted_verbatim(self) -> None:
        settings = Settings(
            database_url=(
                "postgresql://toktok:pw@ep-cool-sun.ap-southeast-1.aws.neon.tech/toktok"
                "?sslmode=require&channel_binding=require"
            )
        )

        assert settings.database_url.startswith("postgresql+asyncpg://")
        assert "sslmode" not in settings.database_url
        assert "channel_binding" not in settings.database_url
        # The database asked for TLS, so it still gets it — in asyncpg's spelling.
        assert "ssl=require" in settings.database_url

    def test_the_heroku_scheme_is_accepted_too(self) -> None:
        """`postgres://` is what several providers emit and SQLAlchemy refuses."""
        settings = Settings(database_url="postgres://u:p@host:5432/db")

        assert settings.database_url == "postgresql+asyncpg://u:p@host:5432/db"

    def test_a_local_url_is_left_exactly_alone(self) -> None:
        """No SSL was asked for, so none is invented."""
        url = "postgresql+asyncpg://toktok:toktok@localhost:5432/toktok"

        assert Settings(database_url=url).database_url == url

    def test_an_explicit_driver_is_respected(self) -> None:
        """`+psycopg` would be somebody's deliberate choice, not a mistake."""
        url = "postgresql+psycopg://u:p@host/db"

        assert Settings(database_url=url).database_url == url

    def test_sslmode_disable_does_not_become_ssl_require(self) -> None:
        """Rewriting that would be the opposite of what was asked for."""
        settings = Settings(database_url="postgresql://u:p@host/db?sslmode=disable")

        assert "ssl=" not in settings.database_url

    def test_unrelated_parameters_are_kept(self) -> None:
        settings = Settings(
            database_url="postgresql://u:p@host/db?sslmode=require&application_name=toktok"
        )

        assert "application_name=toktok" in settings.database_url

    def test_alembic_still_gets_a_synchronous_url(self) -> None:
        """`sync_database_url` strips the driver it just added."""
        settings = Settings(database_url="postgresql://u:p@host/db?sslmode=require")

        assert "+asyncpg" not in settings.sync_database_url

    def test_a_string_copied_from_neons_psql_tab_works(self) -> None:
        """The dashboard offers the same credentials under several tabs, and
        one of them hands you a whole shell command.

        Pasted into a field that wants a URL, that produced "Could not parse
        SQLAlchemy URL from given URL string" — a traceback naming
        SQLAlchemy's parser rather than the `psql '` on the front.
        """
        settings = Settings(
            database_url=(
                "psql 'postgresql://toktok:pw@ep-cool-sun.aws.neon.tech/toktok"
                "?sslmode=require&channel_binding=require'"
            )
        )

        assert settings.database_url.startswith("postgresql+asyncpg://")
        assert "psql" not in settings.database_url
        assert "'" not in settings.database_url
        assert "ssl=require" in settings.database_url

    @pytest.mark.parametrize("quote", ["'", '"'])
    def test_quotes_that_came_along_for_the_ride_are_dropped(self, quote: str) -> None:
        url = "postgresql://u:p@host/db"
        settings = Settings(database_url=f"{quote}{url}{quote}")

        assert settings.database_url == "postgresql+asyncpg://u:p@host/db"

    def test_every_accepted_shape_parses_as_a_url(self) -> None:
        """The property that actually matters: whatever was pasted, what
        comes out is something SQLAlchemy can build an engine from."""
        from sqlalchemy.engine.url import make_url

        pasted = [
            "postgresql://u:p@host/db?sslmode=require&channel_binding=require",
            "psql 'postgresql://u:p@host/db?sslmode=require'",
            "'postgresql://u:p@host/db'",
            '"postgresql://u:p@host/db"',
            "postgres://u:p@host/db",
            "postgresql+asyncpg://u:p@host/db",
        ]
        for raw in pasted:
            url = make_url(Settings(database_url=raw).database_url)
            assert url.drivername == "postgresql+asyncpg", raw

    def test_a_connection_string_that_wrapped_when_pasted_is_repaired(self) -> None:
        """The failure this exists for is invisible.

        A long URL wrapped across two lines in a terminal or a textarea takes
        the newline with it. `make_url` folds that into the hostname, DNS has
        never heard of the result, and the error prints a host that looks
        exactly right because a newline renders as nothing.
        """
        from sqlalchemy.engine.url import make_url

        newline = chr(10)
        wrapped = (
            "postgresql://u:p@ep-cool-sun-a1b2c3d4.ap-southeast-1.aws.n"
            + newline
            + "eon.tech/neondb?sslmode=require"
        )

        # What it does without help, i.e. the bug.
        assert "\n" in str(make_url(wrapped).host)

        host = make_url(Settings(database_url=wrapped).database_url).host
        assert host == "ep-cool-sun-a1b2c3d4.ap-southeast-1.aws.neon.tech"

    def test_trailing_whitespace_does_not_reach_the_hostname(self) -> None:
        url = "postgresql://u:p@ep-x.aws.neon.tech/neondb " + chr(10)

        from sqlalchemy.engine.url import make_url

        assert make_url(Settings(database_url=url).database_url).host == "ep-x.aws.neon.tech"


class TestMailOverHttpsRatherThanSmtp:
    """Resend carries production's mail, and the reason is the network.

    Render's free instances block outbound SMTP on 25, 465 and 587, with no
    setting that opens them. Port 443 is open everywhere, so the one message
    this product sends goes over Resend's HTTPS API instead.

    What makes this worth guarding at boot is the same thing that made the
    original SMTP guard worth having: `POST /v1/auth/password/forgot` answers
    202 whether or not anything was sent — deliberately, so it cannot be used
    to enumerate accounts — so a misconfigured mailer has no symptom at all.
    Somebody locked out is simply told a link is on its way, for ever.
    """

    #: Production as it is actually deployed now.
    RESEND: ClassVar[dict[str, Any]] = {
        "mail_driver": "resend",
        "resend_api_key": "re_not_a_real_key",
        "mail_from": "onboarding@resend.dev",
    }

    def test_the_arrangement_render_will_run_boots(self) -> None:
        settings = production(**self.RESEND)
        assert settings.mail_driver == "resend"
        assert settings.email_delivery_disabled is False

    def test_an_api_mailer_satisfies_the_stub_guard(self) -> None:
        """A configured mailer is a configured mailer, whatever the transport.

        The guard's question is "will mail actually go out", and before this
        the only answer it accepted was SMTP.
        """
        assert "TOKTOK_MAIL_DRIVER" not in str(production(**self.RESEND).mail_driver)
        settings = production(**self.RESEND)
        assert settings.mail_driver != "stub"

    def test_a_missing_key_fails_the_boot_rather_than_the_first_reset(self) -> None:
        """The adapter also refuses this, and that is not enough.

        Providers are built lazily, on the first request that needs one — so
        the driver set with no key is not a failed deploy naming the setting.
        It is a healthy service, a green `/ready`, and somebody locked out.
        """
        with pytest.raises(ValidationError, match="TOKTOK_RESEND_API_KEY"):
            production(**{**self.RESEND, "resend_api_key": None})

    def test_it_does_not_demand_a_relay_it_will_never_use(self) -> None:
        """The SMTP host check must not apply to a driver that is not SMTP.

        `smtp_host` defaults to `localhost` for the local Mailpit container,
        and a guard that read it regardless of driver would reject the
        deployed configuration for the state of a setting nothing reads.
        """
        settings = production(**self.RESEND, smtp_host="localhost")
        assert settings.mail_driver == "resend"
        settings = production(**self.RESEND, smtp_host=None)
        assert settings.mail_driver == "resend"

    @pytest.mark.parametrize("sender", [None, "x@toktok.local"])
    def test_it_still_demands_somewhere_to_send_from(self, sender: Any) -> None:
        """Shared with SMTP, because both mailers refuse a message without one.

        Resend is stricter than a relay here: it rejects any sender whose
        domain the account has not verified, which on a fresh account means
        the only address that works is the one Resend hands out.
        """
        with pytest.raises(ValidationError, match="TOKTOK_MAIL_FROM"):
            production(**{**self.RESEND, "mail_from": sender})

    def test_the_testing_phase_flag_cannot_outlive_this_either(self) -> None:
        """The flag had to come out when mail became real, and it did.

        Guarded for both transports rather than for SMTP alone: the check
        used to read `== "smtp"`, and the day a second mailer was added was
        the day it silently stopped applying — which would have let a
        deployment claim email was off while being fully configured to send.
        """
        with pytest.raises(ValidationError, match="TOKTOK_EMAIL_DELIVERY_DISABLED"):
            production(**self.RESEND, email_delivery_disabled=True)

    def test_where_the_reset_link_points_still_matters(self) -> None:
        with pytest.raises(ValidationError, match="TOKTOK_WEB_BASE_URL"):
            production(**self.RESEND, web_base_url="http://localhost:3000")
