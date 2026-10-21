"""The Firebase adapter, without Firebase.

Every test mocks the transport. What is pinned here is the part that is ours:
how a service account key is read out of whatever form somebody supplied it
in, what goes into an FCM v1 envelope, and — the one that actually costs data
if it is wrong — which failures mean "this device is gone, delete its row" and
which mean "try again later".

That last distinction is worth the file on its own. Treating a 503 as a dead
token silently unregisters every device during an FCM outage, and nobody
notices until the notifications stop arriving for good.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.providers.firebase import FirebasePushProvider, load_credentials
from toktok.providers.registry import get_push_provider, reset_provider_cache


def _private_key() -> str:
    """A real RSA key, generated here.

    Real rather than a placeholder string because the adapter signs with it,
    and a test that stubbed the signing would not notice the day PyJWT stops
    accepting the key format we hand it.
    """
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()


@pytest.fixture(scope="module")
def service_account() -> dict[str, str]:
    return {
        "type": "service_account",
        "project_id": "toktok-test",
        "client_email": "push@toktok-test.iam.gserviceaccount.com",
        "private_key": _private_key(),
        "token_uri": "https://oauth2.googleapis.com/token",
    }


def settings_with(credentials: str, **overrides: Any) -> Settings:
    base: dict[str, Any] = {"push_driver": "firebase", "firebase_credentials": credentials}
    base.update(overrides)
    return Settings(_env_file=None, **base)


class FakeFcm(httpx.AsyncBaseTransport):
    """Answers the token exchange, then replays canned responses per send."""

    def __init__(self, *responses: tuple[int, dict[str, Any]]) -> None:
        # Cycled, so a single response can stand in for every device without
        # the test having to count them.
        self.responses = list(responses) or [(200, {"name": "projects/x/messages/1"})]
        self.sends: list[dict[str, Any]] = []
        self.token_exchanges = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        if request.url.host == "oauth2.googleapis.com":
            self.token_exchanges += 1
            return httpx.Response(200, json={"access_token": "ya29.fake", "expires_in": 3600})

        self.sends.append(json.loads(request.content))
        index = min(len(self.sends) - 1, len(self.responses) - 1)
        status, payload = self.responses[index]
        return httpx.Response(status, json=payload)


InstallTransport = Callable[[FakeFcm], FakeFcm]


@pytest.fixture
def patched(monkeypatch: pytest.MonkeyPatch) -> InstallTransport:
    """Swap every client the adapter builds for one on a fake transport."""
    original = httpx.AsyncClient

    def install(transport: FakeFcm) -> FakeFcm:
        def factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = transport
            return original(*args, **kwargs)

        monkeypatch.setattr("toktok.providers.firebase.httpx.AsyncClient", factory)
        return transport

    return install


def unregistered(code: str = "UNREGISTERED") -> tuple[int, dict[str, Any]]:
    return (
        404,
        {
            "error": {
                "code": 404,
                "status": "NOT_FOUND",
                "details": [
                    {
                        "@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError",
                        "errorCode": code,
                    }
                ],
            }
        },
    )


# ---------------------------------------------------------------------------
# Reading the key
# ---------------------------------------------------------------------------
class TestLoadCredentials:
    def test_reads_plain_json(self, service_account: dict[str, str]) -> None:
        assert load_credentials(json.dumps(service_account))["project_id"] == "toktok-test"

    def test_reads_base64(self, service_account: dict[str, str]) -> None:
        """The form people fall back to when a dashboard eats the newlines."""
        encoded = base64.b64encode(json.dumps(service_account).encode()).decode()
        assert load_credentials(encoded)["project_id"] == "toktok-test"

    def test_reads_a_file_path(self, service_account: dict[str, str], tmp_path: Any) -> None:
        path = tmp_path / "service-account.json"
        path.write_text(json.dumps(service_account), encoding="utf-8")
        assert load_credentials(str(path))["project_id"] == "toktok-test"

    def test_refuses_an_empty_value(self) -> None:
        with pytest.raises(ProviderError, match="empty"):
            load_credentials("   ")

    def test_refuses_something_that_is_none_of_the_three(self) -> None:
        with pytest.raises(ProviderError, match="neither JSON"):
            load_credentials("not-a-key-at-all")

    def test_names_the_missing_field(self, service_account: dict[str, str]) -> None:
        """The common mistake is supplying google-services.json instead."""
        partial = {key: value for key, value in service_account.items() if key != "private_key"}
        with pytest.raises(ProviderError, match="private_key"):
            load_credentials(json.dumps(partial))


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------
class TestConstruction:
    def test_refuses_to_build_without_a_key(self) -> None:
        """Startup, not the first reminder, is where this should fail."""
        with pytest.raises(ProviderError, match="TOKTOK_FIREBASE_CREDENTIALS"):
            FirebasePushProvider(Settings(_env_file=None, push_driver="firebase"))

    def test_takes_the_project_from_the_key(self, service_account: dict[str, str]) -> None:
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))
        assert provider.project_id == "toktok-test"

    def test_an_explicit_project_wins(self, service_account: dict[str, str]) -> None:
        provider = FirebasePushProvider(
            settings_with(json.dumps(service_account), firebase_project_id="other-project")
        )
        assert provider.project_id == "other-project"

    def test_the_registry_resolves_the_driver_name(
        self, service_account: dict[str, str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`push_driver = "firebase"` has to reach this class and no other.

        The registry is the only thing that knows a driver name maps to an
        adapter, and a typo there is invisible until a reminder does not
        arrive — the stub reports success for everything.
        """
        settings = settings_with(json.dumps(service_account))
        monkeypatch.setattr("toktok.providers.registry.get_settings", lambda: settings)
        reset_provider_cache()
        try:
            assert isinstance(get_push_provider(), FirebasePushProvider)
        finally:
            reset_provider_cache()


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------


class TestSend:
    async def test_sends_one_request_per_token(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        """v1 has no multicast; three devices is three calls."""
        fcm = patched(FakeFcm())
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        result = await provider.send(tokens=["a", "b", "c"], title="Reminder", body="Call Uday")

        assert len(fcm.sends) == 3
        assert sorted(result.delivered) == ["a", "b", "c"]
        assert result.invalid_tokens == []

    async def test_no_tokens_makes_no_calls(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        """Including no token exchange — nothing to authenticate for."""
        fcm = patched(FakeFcm())
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        result = await provider.send(tokens=[], title="Reminder", body="Call Uday")

        assert (fcm.sends, fcm.token_exchanges, result.delivered) == ([], 0, [])

    async def test_carries_the_channel_and_the_tag(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        """Both are what stop a notification being silent or duplicated."""
        fcm = patched(FakeFcm())
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        await provider.send(
            tokens=["a"],
            title="Reminder",
            body="Call Uday",
            channel="reminders",
            tag="01JABCDEF",
        )

        android = fcm.sends[0]["message"]["android"]
        assert android["priority"] == "high"
        assert android["notification"]["channel_id"] == "reminders"
        assert android["notification"]["tag"] == "01JABCDEF"

    async def test_stringifies_data(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        """FCM rejects the whole message if a data value is not a string."""
        fcm = patched(FakeFcm())
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        await provider.send(
            tokens=["a"],
            title="Reminder",
            body="Call Uday",
            data={"type": "reminder", "seq": 7},  # type: ignore[dict-item]
        )

        assert fcm.sends[0]["message"]["data"] == {"type": "reminder", "seq": "7"}

    async def test_an_unregistered_token_is_reported_dead(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        patched(FakeFcm(unregistered()))
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        result = await provider.send(tokens=["gone"], title="Reminder", body="Call Uday")

        assert result.invalid_tokens == ["gone"]
        assert result.delivered == []

    @pytest.mark.parametrize(
        ("status", "payload"),
        [
            (503, {"error": {"status": "UNAVAILABLE"}}),
            (500, {"error": {"status": "INTERNAL"}}),
            (429, {"error": {"status": "RESOURCE_EXHAUSTED"}}),
            (401, {"error": {"status": "UNAUTHENTICATED"}}),
        ],
    )
    async def test_a_transient_failure_keeps_the_token(
        self,
        service_account: dict[str, str],
        patched: InstallTransport,
        status: int,
        payload: dict[str, Any],
    ) -> None:
        """The one that costs data if it is wrong.

        An FCM outage that pruned every row would unregister the whole user
        base, and the symptom — notifications that simply stop — arrives long
        after the outage anybody would have connected it to.
        """
        patched(FakeFcm((status, payload)))
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        result = await provider.send(tokens=["alive"], title="Reminder", body="Call Uday")

        assert result.invalid_tokens == []
        assert result.delivered == []

    async def test_one_dead_token_does_not_stop_the_others(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        patched(
            FakeFcm(
                unregistered(),
                (200, {"name": "projects/x/messages/2"}),
                (200, {"name": "projects/x/messages/3"}),
            )
        )
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        result = await provider.send(tokens=["gone", "b", "c"], title="R", body="B")

        assert result.invalid_tokens == ["gone"]
        assert sorted(result.delivered) == ["b", "c"]

    async def test_reuses_the_access_token(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        """One exchange for the life of the token, not one per notification."""
        fcm = patched(FakeFcm())
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        await provider.send(tokens=["a", "b"], title="R", body="B")
        await provider.send(tokens=["a"], title="R", body="B")

        assert fcm.token_exchanges == 1


class TestTheDataOnlyEnvelope:
    """The bug that cost three days and every spoken announcement.

    This branch returned its message *unenveloped* —
    `{"token": ..., "data": ..., "android": ...}` — while the v1 API requires
    `{"message": {...}}`. Every speak push ever sent came back
    `INVALID_ARGUMENT`; not one reached a phone. The investigation went into
    Samsung's battery manager, the foreground-service allowlist and the
    high-priority quota, all of which are real and none of which was it: the
    native speaker never ran because it was never asked.
    """

    async def test_it_is_wrapped_in_message_like_every_other_call(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        fcm = patched(FakeFcm())
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        await provider.send(
            tokens=["a"],
            title="",
            body="",
            data={"speak": "1"},
            data_only=True,
            ttl_seconds=60,
        )

        sent = fcm.sends[0]
        assert "message" in sent, "the v1 API requires a `message` envelope"
        assert sent["message"]["token"] == "a"
        assert sent["message"]["data"] == {"speak": "1"}

    async def test_it_carries_no_notification_key_at_all(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        """Its mere presence is what routes a message to the tray.

        The whole purpose of this shape is to reach the app's own service on
        a phone with no app alive, which a notification message cannot do.
        """
        fcm = patched(FakeFcm())
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        await provider.send(
            tokens=["a"], title="", body="", data={"speak": "1"}, data_only=True
        )

        assert "notification" not in fcm.sends[0]["message"]
        assert "notification" not in fcm.sends[0]["message"]["android"]

    async def test_the_ttl_is_a_duration_string(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        """Seconds with an `s`. An integer is another `INVALID_ARGUMENT`."""
        fcm = patched(FakeFcm())
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        await provider.send(
            tokens=["a"], title="", body="", data_only=True, ttl_seconds=60
        )

        assert fcm.sends[0]["message"]["android"]["ttl"] == "60s"

    async def test_high_priority_so_doze_does_not_defer_it(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        fcm = patched(FakeFcm())
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        await provider.send(tokens=["a"], title="", body="", data_only=True)

        assert fcm.sends[0]["message"]["android"]["priority"] == "high"


class TestWhatAPayloadErrorMayCost:
    """`INVALID_ARGUMENT` is about the message, never about the phone.

    It was in the dead-token set, and that was a category error with teeth: a
    malformed envelope deleted the device row, so one announced message would
    arrive and the next had nowhere to go — silently, with nothing anywhere
    saying why. Opening the app re-registered the token and bought exactly one
    more message. Six of eight silent in one evening, and the two that worked
    were the two straight after a re-registration.
    """

    async def test_a_malformed_payload_does_not_kill_the_token(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        patched(FakeFcm(unregistered("INVALID_ARGUMENT")))
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        result = await provider.send(tokens=["a"], title="x", body="y")

        assert result.delivered == []
        # The token survives. Somebody has to fix the payload; nobody has to
        # sign in again.
        assert result.invalid_tokens == []

    async def test_an_unregistered_token_still_does(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        """The distinction has to stay sharp in both directions.

        An uninstalled app will never accept another notification, and
        keeping its token means paying for a call that cannot succeed.
        """
        patched(FakeFcm(unregistered()))
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        result = await provider.send(tokens=["a"], title="x", body="y")

        assert result.invalid_tokens == ["a"]

    async def test_a_token_from_another_project_does_too(
        self, service_account: dict[str, str], patched: InstallTransport
    ) -> None:
        patched(FakeFcm(unregistered("SENDER_ID_MISMATCH")))
        provider = FirebasePushProvider(settings_with(json.dumps(service_account)))

        result = await provider.send(tokens=["a"], title="x", body="y")

        assert result.invalid_tokens == ["a"]
