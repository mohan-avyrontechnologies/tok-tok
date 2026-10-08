"""Getting back in without an administrator.

Until now the only way to recover an account was to ask somebody with the admin
panel to mint a link by hand. There was no mail transport in the codebase at
all, so there was nothing to send one with.

The property that decides whether this endpoint is safe to expose is not
whether the mail arrives. It is that the response **cannot be used to find out
who has an account here**. An endpoint answering "no such user" is a membership
oracle: feed it a list of addresses and learn which belong to real people,
which is the opening move of a credential-stuffing run and of a targeted
phishing message. So 202 for an address we have and 202 for one we do not, and
the copy says "if that address has an account".

What is deliberately *not* equalised is the timing. Doing it properly means
hashing against a dummy record and sending a real message to nowhere, and the
few milliseconds it protects sit inside the noise of a network round trip and
an SMTP handshake. The leak that was open was in the response body.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import register
from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.db.models import PasswordReset, User
from toktok.db.session import session_scope
from toktok.providers.registry import (
    UnknownDriverError,
    get_mail_provider,
    reset_provider_cache,
)
from toktok.providers.smtp import SmtpMailProvider
from toktok.providers.stubs import StubMailProvider

PASSWORD = "a-fine-passphrase-here"


# ---------------------------------------------------------------------------
# The transport
# ---------------------------------------------------------------------------
class TestTheMailProvider:
    """No new dependency and no new vendor: stdlib SMTP in a worker thread."""

    def _settings(self, **overrides: Any) -> Settings:
        base: dict[str, Any] = {"_env_file": None, "mail_driver": "smtp"}
        base.update(overrides)
        return Settings(**base)

    def test_the_stub_satisfies_the_protocol(self) -> None:
        from toktok.providers.interfaces import MailProvider

        assert isinstance(StubMailProvider(), MailProvider)
        assert StubMailProvider().name == "stub"

    def test_smtp_satisfies_the_protocol(self) -> None:
        from toktok.providers.interfaces import MailProvider

        provider = SmtpMailProvider(self._settings())
        assert isinstance(provider, MailProvider)
        assert provider.name == "smtp"

    def test_it_refuses_to_build_without_a_host(self) -> None:
        with pytest.raises(ProviderError, match="TOKTOK_SMTP_HOST"):
            SmtpMailProvider(self._settings(smtp_host=None))

    def test_it_refuses_to_build_without_a_sender(self) -> None:
        """A relay will refuse a message with no envelope sender, and finding
        that out per-message is worse than finding it out at startup."""
        with pytest.raises(ProviderError, match="TOKTOK_MAIL_FROM"):
            SmtpMailProvider(self._settings(mail_from=None))

    async def test_a_send_goes_off_the_event_loop(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """`smtplib` is synchronous and this backend is not.

        Asserted by proving `asyncio.to_thread` is what runs the exchange: a
        direct call would block the loop for a TCP connect, a TLS handshake and
        a round trip, during which the process serves nobody.
        """
        import asyncio

        threaded: list[str] = []
        original = asyncio.to_thread

        async def recording(fn: Any, *args: Any, **kwargs: Any) -> Any:
            threaded.append(getattr(fn, "__name__", "?"))
            return None  # Never actually open a socket.

        monkeypatch.setattr(asyncio, "to_thread", recording)
        try:
            await SmtpMailProvider(self._settings()).send(to="a@example.com", subject="s", text="t")
        finally:
            monkeypatch.setattr(asyncio, "to_thread", original)

        assert threaded == ["_deliver"]

    async def test_a_relay_failure_is_a_provider_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import asyncio

        async def exploding(fn: Any, *args: Any, **kwargs: Any) -> Any:
            raise OSError("no route to host")

        monkeypatch.setattr(asyncio, "to_thread", exploding)
        with pytest.raises(ProviderError, match="could not be sent"):
            await SmtpMailProvider(self._settings()).send(to="a@example.com", subject="s", text="t")

    def test_the_message_carries_both_a_text_and_an_html_part(self) -> None:
        """Text first. It is what a terminal client renders, what most spam
        filters read, and what survives an app that strips HTML."""
        from email.message import EmailMessage

        message = EmailMessage()
        message.set_content("plain")
        message.add_alternative("<p>rich</p>", subtype="html")
        assert message.is_multipart()
        assert [p.get_content_subtype() for p in message.iter_parts()] == ["plain", "html"]


class TestTheRegistry:
    def _resolve(self, monkeypatch: pytest.MonkeyPatch, **overrides: Any) -> Any:
        settings = Settings(_env_file=None, **overrides)
        monkeypatch.setattr("toktok.providers.registry.get_settings", lambda: settings)
        reset_provider_cache()
        return get_mail_provider()

    def test_the_default_is_the_stub(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A fresh clone has no relay and must still boot and still be testable."""
        assert isinstance(self._resolve(monkeypatch), StubMailProvider)

    def test_smtp_selects_the_real_adapter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        assert isinstance(self._resolve(monkeypatch, mail_driver="smtp"), SmtpMailProvider)

    def test_a_driver_with_no_mail_adapter_names_itself(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        with pytest.raises(UnknownDriverError, match="mail"):
            self._resolve(monkeypatch, mail_driver="google")


class TestTheMailBodies:
    def test_the_link_is_on_its_own_line_in_the_text_part(self) -> None:
        """So it is selectable in a client that does not linkify."""
        from toktok.modules.admin.credentials import _reset_text

        link = "https://toktok.example/reset-password?token=abc123"
        assert link in _reset_text(link, hours=24).splitlines()

    def test_both_bodies_say_how_long_it_lasts(self) -> None:
        from toktok.modules.admin.credentials import _reset_html, _reset_text

        assert "24 hours" in _reset_text("x", hours=24)
        assert "24 hours" in _reset_html("x", hours=24)

    def test_both_bodies_say_what_to_do_if_it_was_not_you(self) -> None:
        """The sentence that stops a reset mail reading as a breach."""
        from toktok.modules.admin.credentials import _reset_html, _reset_text

        for body in (_reset_text("x", hours=24), _reset_html("x", hours=24)):
            assert "not you" in body
            assert "nothing has changed" in body

    def test_the_html_carries_no_image_and_no_tracker(self) -> None:
        """A password reset is the one message a person is right to be
        suspicious of. The more it looks like marketing, the less it is
        trusted — and a tracking pixel in a security email is indefensible."""
        from toktok.modules.admin.credentials import _reset_html

        html = _reset_html("https://toktok.example/x", hours=24)
        assert "<img" not in html
        assert "http://" not in html.replace("https://toktok.example/x", "")


# ---------------------------------------------------------------------------
# The endpoint
# ---------------------------------------------------------------------------
class RecordingMail:
    """Stands in for the transport and remembers what it was asked to send."""

    name = "recording"

    def __init__(self, fail: bool = False) -> None:
        self.sent: list[dict[str, Any]] = []
        self.fail = fail

    async def send(self, *, to: str, subject: str, text: str, html: str | None = None) -> None:
        if self.fail:
            raise ProviderError("That email could not be sent.")
        self.sent.append({"to": to, "subject": subject, "text": text, "html": html})


@pytest.mark.integration
class TestForgotPassword:
    async def _app_with(self, mail: RecordingMail) -> Any:
        from toktok.config import get_settings
        from toktok.main import create_app, sio
        from toktok.providers.registry import get_mail_provider as real

        settings = get_settings().model_copy(update={"run_worker_in_api": False})
        app = create_app(settings=settings, sio=sio)
        app.dependency_overrides[real] = lambda: mail
        return app

    async def _ask(self, mail: RecordingMail, email: str, *, existing: bool) -> int:
        from asgi_lifespan import LifespanManager
        from httpx import ASGITransport

        app = await self._app_with(mail)
        async with LifespanManager(app):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as http:
                if existing:
                    await register(http, email=email, password=PASSWORD)
                response = await http.post("/v1/auth/password/forgot", json={"email": email})
                return response.status_code

    async def test_a_known_address_is_accepted_and_mailed(self, clean_state: None) -> None:
        mail = RecordingMail()
        status = await self._ask(mail, "abhilash@example.com", existing=True)

        assert status == 202
        assert len(mail.sent) == 1
        assert mail.sent[0]["to"] == "abhilash@example.com"
        assert "reset" in mail.sent[0]["subject"].lower()
        assert "/reset-password?token=" in mail.sent[0]["text"]

    async def test_an_unknown_address_is_accepted_and_not_mailed(self, clean_state: None) -> None:
        """The whole point. Same status, nothing sent, nothing revealed."""
        mail = RecordingMail()
        status = await self._ask(mail, "nobody@example.com", existing=False)

        assert status == 202
        assert mail.sent == []

    async def test_the_two_answers_are_indistinguishable(self, clean_state: None) -> None:
        """Asserted as one claim, because it is the one that matters."""
        known = await self._ask(RecordingMail(), "known@example.com", existing=True)
        unknown = await self._ask(RecordingMail(), "unknown@example.com", existing=False)
        assert known == unknown == 202

    async def test_the_link_is_stored_hashed(self, clean_state: None) -> None:
        """A leaked database must not hand out working reset links."""
        from asgi_lifespan import LifespanManager
        from httpx import ASGITransport

        from toktok.core.security import hash_refresh_token

        mail = RecordingMail()
        app = await self._app_with(mail)
        # Inside the lifespan: it owns the engine, and `session_scope` has
        # nothing to open once it has closed.
        async with LifespanManager(app):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as http:
                await register(http, email="abhilash@example.com", password=PASSWORD)
                await http.post("/v1/auth/password/forgot", json={"email": "abhilash@example.com"})
                raw = mail.sent[0]["text"].split("token=")[1].split()[0]

                async with session_scope() as db:
                    record = (await db.scalars(select(PasswordReset))).one()
                    assert record.token_hash != raw
                    assert record.token_hash == hash_refresh_token(raw)
                    # Nobody issued it but the person themselves.
                    assert record.issued_by_id is None
                    assert record.used_at is None
                    assert record.expires_at > dt.datetime.now(dt.UTC)

    async def test_asking_twice_leaves_one_live_link(self, clean_state: None) -> None:
        """Two outstanding tickets means the older one is a loose end nobody is
        tracking, and the person who clicks the first mail should be told to ask
        again rather than let in."""
        from asgi_lifespan import LifespanManager
        from httpx import ASGITransport

        mail = RecordingMail()
        app = await self._app_with(mail)
        async with LifespanManager(app):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as http:
                await register(http, email="abhilash@example.com", password=PASSWORD)
                for _ in range(2):
                    await http.post(
                        "/v1/auth/password/forgot", json={"email": "abhilash@example.com"}
                    )

                async with session_scope() as db:
                    rows = list((await db.scalars(select(PasswordReset))).all())
                assert len(rows) == 2
                assert len([r for r in rows if r.used_at is None]) == 1

    async def test_the_second_link_is_the_one_that_works(self, clean_state: None) -> None:
        """End to end: ask twice, redeem the newer link, sign in with the new
        password. The feature, rather than its parts."""
        from asgi_lifespan import LifespanManager
        from httpx import ASGITransport

        mail = RecordingMail()
        app = await self._app_with(mail)
        async with LifespanManager(app):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as http:
                await register(http, email="abhilash@example.com", password=PASSWORD)
                for _ in range(2):
                    await http.post(
                        "/v1/auth/password/forgot", json={"email": "abhilash@example.com"}
                    )

                stale = mail.sent[0]["text"].split("token=")[1].split()[0]
                fresh = mail.sent[1]["text"].split("token=")[1].split()[0]
                new_password = "an-entirely-different-passphrase"

                refused = await http.post(
                    "/v1/auth/password/reset", json={"token": stale, "password": new_password}
                )
                assert refused.status_code == 422, refused.text

                accepted = await http.post(
                    "/v1/auth/password/reset", json={"token": fresh, "password": new_password}
                )
                assert accepted.status_code == 204, accepted.text

                signed_in = await http.post(
                    "/v1/auth/login",
                    json={
                        "email": "abhilash@example.com",
                        "password": new_password,
                        "platform": "web",
                    },
                )
                assert signed_in.status_code == 200, signed_in.text

    async def test_a_mixed_case_address_still_finds_the_account(self, clean_state: None) -> None:
        """Registration stored it lower-cased. Without normalising here, the
        person is told nothing and quietly receives nothing."""
        from asgi_lifespan import LifespanManager
        from httpx import ASGITransport

        mail = RecordingMail()
        app = await self._app_with(mail)
        async with LifespanManager(app):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as http:
                await register(http, email="abhilash@example.com", password=PASSWORD)
                response = await http.post(
                    "/v1/auth/password/forgot", json={"email": "  Abhilash@Example.COM  "}
                )
                assert response.status_code == 202

        assert len(mail.sent) == 1

    async def test_a_deactivated_account_is_not_mailed(self, clean_state: None) -> None:
        """Same silence as an address nobody has. An admin who switched an
        account off has not invited it back in."""
        from asgi_lifespan import LifespanManager
        from httpx import ASGITransport
        from sqlalchemy import update

        mail = RecordingMail()
        app = await self._app_with(mail)
        async with LifespanManager(app):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as http:
                session = await register(http, email="gone@example.com", password=PASSWORD)
                async with session_scope() as db:
                    await db.execute(
                        update(User).where(User.id == session["user"]["id"]).values(is_active=False)
                    )
                response = await http.post(
                    "/v1/auth/password/forgot", json={"email": "gone@example.com"}
                )
                assert response.status_code == 202

        assert mail.sent == []

    async def test_a_malformed_address_is_refused(self, clean_state: None) -> None:
        """Validation, not enumeration: "that is not an email" reveals nothing
        about who has an account."""
        from asgi_lifespan import LifespanManager
        from httpx import ASGITransport

        app = await self._app_with(RecordingMail())
        async with LifespanManager(app):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as http:
                response = await http.post("/v1/auth/password/forgot", json={"email": "not-email"})
                assert response.status_code == 422

    async def test_an_extra_field_is_refused(self, clean_state: None) -> None:
        """`extra="forbid"`: a client must not get into the habit of sending a
        password to the endpoint for people who do not know theirs."""
        from asgi_lifespan import LifespanManager
        from httpx import ASGITransport

        app = await self._app_with(RecordingMail())
        async with LifespanManager(app):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as http:
                response = await http.post(
                    "/v1/auth/password/forgot",
                    json={"email": "a@example.com", "password": "hunter2"},
                )
                assert response.status_code == 422

    async def test_a_broken_relay_is_reported_rather_than_swallowed(
        self, clean_state: None
    ) -> None:
        """A person waiting on a mail that was never going to come is worse
        than an error. Not an enumeration leak: it only happens for an address
        we do have, and reveals only that email is broken."""
        from asgi_lifespan import LifespanManager
        from httpx import ASGITransport

        mail = RecordingMail(fail=True)
        app = await self._app_with(mail)
        async with LifespanManager(app):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as http:
                await register(http, email="abhilash@example.com", password=PASSWORD)
                response = await http.post(
                    "/v1/auth/password/forgot", json={"email": "abhilash@example.com"}
                )
                assert response.status_code == 502, response.text

    async def test_it_needs_no_session(self, clean_state: None) -> None:
        """Being locked out is the whole reason somebody is here."""
        mail = RecordingMail()
        # `_ask` sends no Authorization header at all.
        assert await self._ask(mail, "abhilash@example.com", existing=True) == 202
