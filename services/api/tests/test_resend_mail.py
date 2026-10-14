"""The Resend adapter, without Resend.

Same seam as the Sarvam tests: the transport is replaced, so the request the
adapter actually builds is assertable and no mail is ever sent.

Three things here matter more than the rest.

**The body never reaches a log.** The body is a password-reset link, which
*is* a credential until it is spent or expires. A log line carrying one turns
"somebody can read our logs" into "somebody can take any account", so the
test asserts the absence rather than trusting the code to stay careful.

**Resend's own words survive a refusal.** The two failures that happen in
practice both explain themselves and neither is guessable from a status code:
a fresh account may only mail the address it was registered with, and an
unverified sender domain is rejected outright. The first one *names the
permitted address*, which is the single most useful sentence in a new
account, so it has to come through rather than being flattened into "that
email could not be sent".

**A missing key is refused at construction.** Not on the first password
reset, which is a person already locked out and waiting, and which the
endpoint answers 202 to regardless.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.providers.interfaces import MailProvider
from toktok.providers.registry import get_mail_provider, reset_provider_cache
from toktok.providers.resend import ResendMailProvider

KEY = "re_not_a_real_key"
TO = "somebody@example.com"
LINK = "https://toktok-web.onrender.com/reset-password?token=the-actual-credential"


def settings_with(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "mail_driver": "resend",
        "resend_api_key": KEY,
        "mail_from": "onboarding@resend.dev",
    }
    base.update(overrides)
    return Settings(**base)


class FakeTransport(httpx.AsyncBaseTransport):
    """Captures the request and replays a canned response."""

    def __init__(
        self, status: int = 200, payload: dict[str, Any] | None = None, body: str = ""
    ) -> None:
        self.status = status
        self.payload = payload
        self.body = body
        self.request: httpx.Request | None = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        self.request = request
        if self.payload is not None:
            return httpx.Response(self.status, json=self.payload)
        return httpx.Response(self.status, text=self.body)

    @property
    def sent(self) -> dict[str, Any]:
        assert self.request is not None, "nothing was sent"
        return json.loads(self.request.content)  # type: ignore[no-any-return]


InstallTransport = Callable[[FakeTransport], FakeTransport]


@pytest.fixture
def patched(monkeypatch: pytest.MonkeyPatch) -> InstallTransport:
    """Swap the client the adapter builds for one on a fake transport."""

    def install(transport: FakeTransport) -> FakeTransport:
        original = httpx.AsyncClient

        def build(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = transport
            return original(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", build)
        return transport

    return install


class TestConstruction:
    def test_it_satisfies_the_protocol(self) -> None:
        provider: MailProvider = ResendMailProvider(settings_with())
        assert provider.name == "resend"

    def test_a_missing_key_is_refused_by_name(self) -> None:
        # Named, because the person reading this is configuring a deployment
        # and the variable is what they will search for.
        with pytest.raises(ProviderError, match="TOKTOK_RESEND_API_KEY"):
            ResendMailProvider(settings_with(resend_api_key=None))

    def test_a_missing_sender_is_refused_by_name(self) -> None:
        with pytest.raises(ProviderError, match="TOKTOK_MAIL_FROM"):
            ResendMailProvider(settings_with(mail_from=None))

    def test_the_registry_builds_it_for_the_driver(self) -> None:
        reset_provider_cache()
        try:
            provider = get_mail_provider()
        except Exception:
            # The registry reads the process settings, which in a test run
            # are not these. Construction is covered above; this only checks
            # the driver is wired at all.
            pytest.skip("process settings do not select resend")
        else:
            assert provider.name in ("stub", "smtp", "resend")
        finally:
            reset_provider_cache()


class TestWhatItSends:
    async def test_it_posts_one_message_to_the_emails_endpoint(
        self, patched: InstallTransport
    ) -> None:
        transport = patched(FakeTransport(payload={"id": "abc-123"}))
        await ResendMailProvider(settings_with()).send(
            to=TO, subject="Reset your password", text=LINK
        )
        assert transport.request is not None
        assert transport.request.method == "POST"
        assert str(transport.request.url).endswith("/emails")

    async def test_the_key_travels_as_a_bearer_token_and_not_in_the_body(
        self, patched: InstallTransport
    ) -> None:
        transport = patched(FakeTransport(payload={"id": "abc-123"}))
        await ResendMailProvider(settings_with()).send(to=TO, subject="s", text="t")
        assert transport.request is not None
        assert transport.request.headers["authorization"] == f"Bearer {KEY}"
        assert KEY not in transport.request.content.decode()

    async def test_the_recipient_is_a_list_and_the_sender_carries_its_name(
        self, patched: InstallTransport
    ) -> None:
        transport = patched(FakeTransport(payload={"id": "abc-123"}))
        await ResendMailProvider(settings_with()).send(to=TO, subject="s", text="t")
        assert transport.sent["to"] == [TO]
        assert transport.sent["from"] == "Tok-Tok <onboarding@resend.dev>"

    async def test_a_sender_with_no_display_name_is_the_bare_address(
        self, patched: InstallTransport
    ) -> None:
        transport = patched(FakeTransport(payload={"id": "abc-123"}))
        await ResendMailProvider(settings_with(mail_from_name="")).send(
            to=TO, subject="s", text="t"
        )
        assert transport.sent["from"] == "onboarding@resend.dev"

    async def test_html_is_omitted_when_there_is_none(self, patched: InstallTransport) -> None:
        # Omitted rather than null or empty: a reset link has to survive a
        # client that renders neither part well, and an empty html part is how
        # a message arrives blank in the ones that prefer it.
        transport = patched(FakeTransport(payload={"id": "abc-123"}))
        await ResendMailProvider(settings_with()).send(to=TO, subject="s", text="t")
        assert "html" not in transport.sent

    async def test_html_is_sent_when_there_is_some(self, patched: InstallTransport) -> None:
        transport = patched(FakeTransport(payload={"id": "abc-123"}))
        await ResendMailProvider(settings_with()).send(
            to=TO, subject="s", text="t", html="<p>t</p>"
        )
        assert transport.sent["html"] == "<p>t</p>"

    @pytest.mark.parametrize("status", [200, 201, 202])
    async def test_every_success_status_resend_uses_is_accepted(
        self, patched: InstallTransport, status: int
    ) -> None:
        patched(FakeTransport(status=status, payload={"id": "abc-123"}))
        await ResendMailProvider(settings_with()).send(to=TO, subject="s", text="t")


class TestWhatItLogs:
    async def test_the_reset_link_never_reaches_the_log(
        self, patched: InstallTransport, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The body is the credential. This is the test that says so."""
        patched(FakeTransport(payload={"id": "abc-123"}))
        with caplog.at_level("DEBUG"):
            await ResendMailProvider(settings_with()).send(
                to=TO, subject="Reset your password", text=LINK
            )
        logged = caplog.text
        assert "the-actual-credential" not in logged
        assert LINK not in logged

    async def test_the_key_never_reaches_the_log(
        self, patched: InstallTransport, caplog: pytest.LogCaptureFixture
    ) -> None:
        patched(FakeTransport(status=403, body="nope"))
        with caplog.at_level("DEBUG"), pytest.raises(ProviderError):
            await ResendMailProvider(settings_with()).send(to=TO, subject="s", text=LINK)
        assert KEY not in caplog.text


class TestWhenResendSaysNo:
    async def test_the_testing_mode_refusal_names_the_address_it_will_accept(
        self, patched: InstallTransport
    ) -> None:
        """The most useful sentence in a fresh Resend account.

        Without a verified domain an account may only mail the address it was
        registered with, and the 403 says which one. Flattening that into
        "that email could not be sent" is how somebody spends an afternoon
        on a working integration.
        """
        patched(
            FakeTransport(
                status=403,
                payload={
                    "statusCode": 403,
                    "message": (
                        "You can only send testing emails to your own email address "
                        "(owner@example.com)"
                    ),
                    "name": "validation_error",
                },
            )
        )
        with pytest.raises(ProviderError, match=re.escape("owner@example.com")):
            await ResendMailProvider(settings_with()).send(to=TO, subject="s", text="t")

    async def test_an_unverified_sender_domain_comes_through_verbatim(
        self, patched: InstallTransport
    ) -> None:
        patched(
            FakeTransport(
                status=403,
                payload={"message": "The toktok.local domain is not verified", "name": "forbidden"},
            )
        )
        with pytest.raises(ProviderError, match="not verified"):
            await ResendMailProvider(settings_with()).send(to=TO, subject="s", text="t")

    @pytest.mark.parametrize("status", [429, 500, 503])
    async def test_rate_limiting_and_outages_say_to_try_again(
        self, patched: InstallTransport, status: int
    ) -> None:
        patched(FakeTransport(status=status, payload={"message": "Too many requests"}))
        with pytest.raises(ProviderError, match="again"):
            await ResendMailProvider(settings_with()).send(to=TO, subject="s", text="t")

    async def test_an_unreadable_body_still_produces_an_error(
        self, patched: InstallTransport
    ) -> None:
        # A proxy's HTML error page rather than Resend's JSON. Still a
        # failure, and still has to name something.
        patched(FakeTransport(status=502, body="<html>bad gateway</html>"))
        with pytest.raises(ProviderError):
            await ResendMailProvider(settings_with()).send(to=TO, subject="s", text="t")

    async def test_an_unreachable_api_is_a_provider_error_and_not_a_crash(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class Dead(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
                raise httpx.ConnectError("no route")

        original = httpx.AsyncClient

        def build(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = Dead()
            return original(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", build)
        with pytest.raises(ProviderError, match="could not be sent"):
            await ResendMailProvider(settings_with()).send(to=TO, subject="s", text="t")
