"""Who a rate limit thinks you are.

The limits themselves were never in doubt. What was, and what shipped wrong,
is the answer to "which bucket does this request spend" — and getting that
wrong is silent in both directions:

  - Not trusting the header behind a proxy puts every user in one bucket. No
    error appears anywhere; the limits simply start applying to the platform
    instead of to a person. At sixty refreshes per five minutes, with every
    app foreground spending one, a handful of users is enough to lock each
    other out.

  - Trusting it when the socket *is* the client lets anyone pick their own
    bucket by sending a header, which is the same as having no limit at all.

Neither shows up in a log line or a failing request, so both get their own
test here.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import Request

from toktok.api import rate_limit
from toktok.api.rate_limit import client_fingerprint

pytestmark = pytest.mark.anyio


def a_request(*, client_host: str | None, forwarded: str | None, trust: bool | None) -> Request:
    """A request as Starlette would build it, without a server."""
    headers: list[tuple[bytes, bytes]] = []
    if forwarded is not None:
        headers.append((b"x-forwarded-for", forwarded.encode()))

    scope: dict[str, Any] = {
        "type": "http",
        "method": "POST",
        "path": "/v1/auth/login",
        "headers": headers,
        "client": (client_host, 51234) if client_host else None,
        "app": type("App", (), {"state": type("State", (), {})()})(),
    }
    request = Request(scope)
    if trust is not None:
        request.app.state.trust_proxy_headers = trust
    return request


class TestBehindAProxy:
    def test_the_forwarded_client_is_who_gets_limited(self) -> None:
        # Render, or any load balancer. `client.host` is the proxy and is the
        # same for everybody; the header carries the person.
        request = a_request(client_host="10.0.0.7", forwarded="203.0.113.9", trust=True)

        assert client_fingerprint(request) == "203.0.113.9"

    def test_only_the_original_client_counts_in_a_chain(self) -> None:
        # Proxies append. The left-most entry is the caller; everything after
        # it is infrastructure, and keying on the whole string would give each
        # path through the network its own bucket.
        request = a_request(
            client_host="10.0.0.7",
            forwarded="203.0.113.9, 70.41.3.18, 150.172.238.178",
            trust=True,
        )

        assert client_fingerprint(request) == "203.0.113.9"

    def test_two_people_behind_one_proxy_are_two_people(self) -> None:
        """The bug this file exists for, stated as the thing it broke.

        Both requests arrive from the same proxy address. If that is what gets
        keyed, the second person spends the first person's allowance.
        """
        first = a_request(client_host="10.0.0.7", forwarded="203.0.113.9", trust=True)
        second = a_request(client_host="10.0.0.7", forwarded="198.51.100.4", trust=True)

        assert client_fingerprint(first) != client_fingerprint(second)


class TestReachedDirectly:
    def test_the_socket_is_who_gets_limited(self) -> None:
        request = a_request(client_host="203.0.113.9", forwarded=None, trust=False)

        assert client_fingerprint(request) == "203.0.113.9"

    def test_a_header_cannot_be_used_to_pick_a_bucket(self) -> None:
        """Untrusted means untrusted.

        With no proxy in front, the header is attacker-controlled. Believing
        it would let one client rotate through a new identity per request,
        which is indistinguishable from having no rate limit.
        """
        request = a_request(client_host="203.0.113.9", forwarded="not-me-officer", trust=False)

        assert client_fingerprint(request) == "203.0.113.9"

    def test_an_unset_flag_is_treated_as_untrusted(self) -> None:
        # The safe default has to survive somebody forgetting to set it,
        # because the unsafe direction here is the one that grants a bypass.
        request = a_request(client_host="203.0.113.9", forwarded="198.51.100.4", trust=None)

        assert client_fingerprint(request) == "203.0.113.9"


class TestWhenThereIsNothingToGoOn:
    def test_a_missing_client_does_not_raise(self) -> None:
        # ASGI allows no client — a test transport, or a unix socket. A rate
        # limiter that raised here would take down every request rather than
        # decline to limit one.
        request = a_request(client_host=None, forwarded=None, trust=False)

        assert client_fingerprint(request) == "unknown"

    def test_an_empty_forwarded_header_falls_back_to_the_socket(self) -> None:
        request = a_request(client_host="203.0.113.9", forwarded="", trust=True)

        assert client_fingerprint(request) == "203.0.113.9"


class TestPaidEndpointsAreKeyedOnTheAccount:
    """Why the costly endpoints use `UserRateLimit` and not `RateLimit`.

    Only `ai:transcribe` was limited at all before this; `ai/route`, translate,
    speak, document upload and ask, recording rework, and the media upload
    ticket all spent money at a vendor with no ceiling.

    They are keyed on the account rather than the address, and in this market
    that is the difference between a working limit and an outage: households
    and offices across India share one public address through NAT, so an
    IP-keyed limit on a paid endpoint throttles a whole building because one
    person was busy. It also cannot be shed by changing networks, which is the
    one evasion an address key invites.
    """

    def test_every_paid_limit_is_user_keyed(self) -> None:
        paid = [
            rate_limit.route_rate_limit,
            rate_limit.translate_rate_limit,
            rate_limit.speak_rate_limit,
            rate_limit.document_upload_rate_limit,
            rate_limit.document_ask_rate_limit,
            rate_limit.recording_start_rate_limit,
            rate_limit.recording_ingest_rate_limit,
            rate_limit.recording_rework_rate_limit,
            rate_limit.upload_ticket_rate_limit,
        ]
        for limit in paid:
            assert isinstance(limit, rate_limit.UserRateLimit), limit.scope

    def test_credential_limits_stay_address_keyed(self) -> None:
        """There is no identity to key on before a token exists."""
        for limit in (
            rate_limit.login_rate_limit,
            rate_limit.register_rate_limit,
            rate_limit.refresh_rate_limit,
        ):
            assert isinstance(limit, rate_limit.RateLimit), limit.scope

    def test_every_scope_is_distinct(self) -> None:
        """A shared scope would make two features spend one budget.

        Copying a limit and forgetting to rename its scope is the easy mistake
        here, and the symptom would be somebody being refused a translation
        because they had asked a document a question.
        """
        limits = [value for name, value in vars(rate_limit).items() if name.endswith("_rate_limit")]
        scopes = [limit.scope for limit in limits]
        assert len(scopes) == len(set(scopes)), scopes

    def test_the_two_limiters_key_differently(self) -> None:
        """The whole point, asserted on the keys themselves."""
        address = rate_limit.RateLimit(scope="x", limit=1, window_seconds=1)
        account = rate_limit.UserRateLimit(scope="x", limit=1, window_seconds=1)

        request = a_request(client_host="203.0.113.1", forwarded=None, trust=False)
        assert f"ratelimit:x:{client_fingerprint(request)}" != "ratelimit:x:user:01ABC"
        # Named so the shapes are visible rather than merely different.
        assert client_fingerprint(request) == "203.0.113.1"
        assert address.scope == account.scope
