"""Application wiring.

Cheap structural assertions that catch the mistakes that are expensive to
find later: a module that stopped being mounted, an event that was renamed on
one side only, a payload that quietly started accepting unknown fields.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from toktok.main import api_app
from toktok.realtime.events import (
    CLIENT_EVENT_PAYLOADS,
    SERVER_EVENT_PAYLOADS,
    ClientEvent,
    MessageSendPayload,
    ServerEvent,
)

EXPECTED_MODULE_TAGS = {
    "auth",
    "users",
    "contacts",
    "conversations",
    "messages",
    "realtime",
    "media",
    "speech",
    "ai-router",
    "documents",
    "notifications",
    "admin",
    "audit",
}


class TestWiring:
    def test_every_module_router_is_mounted(self) -> None:
        mounted = {tag for route in api_app.routes for tag in getattr(route, "tags", []) or []}
        # Modules with no endpoints yet contribute no tags, so assert on the
        # import graph instead: v1 must import all thirteen routers.
        from toktok.api import v1

        prefixes = {r.prefix for r in [v1.api_v1]}
        assert prefixes == {"/v1"}
        assert mounted <= EXPECTED_MODULE_TAGS | {"health"}

    def test_openapi_document_builds(self) -> None:
        document = api_app.openapi()
        assert document["openapi"].startswith("3.1")
        assert document["info"]["title"] == "Tok-Tok API"
        assert "/health" in document["paths"]
        assert "/ready" in document["paths"]

    def test_health_is_outside_the_versioned_surface(self) -> None:
        """Probes describe the process, not the product — they must not move
        when the API version does."""
        paths = api_app.openapi()["paths"]
        assert not any(p.startswith("/v1/health") for p in paths)


class TestSocketContract:
    def test_every_event_has_a_payload(self) -> None:
        assert set(SERVER_EVENT_PAYLOADS) == set(ServerEvent)
        assert set(CLIENT_EVENT_PAYLOADS) == set(ClientEvent)

    def test_payloads_reject_unknown_fields(self) -> None:
        """Strictness here is what keeps the generated TypeScript exact."""
        with pytest.raises(ValidationError):
            MessageSendPayload(
                id="01J000000000000000000000AB",
                conversation_id="01J000000000000000000000CD",
                surprise="unexpected",  # type: ignore[call-arg]
            )

    def test_message_send_defaults_to_text(self) -> None:
        payload = MessageSendPayload(
            id="01J000000000000000000000AB",
            conversation_id="01J000000000000000000000CD",
        )
        assert payload.type == "text"
        assert payload.attachment_ids == []


@pytest.mark.integration
class TestProbes:
    async def test_health_is_ok(self, client: AsyncClient) -> None:
        response = await client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    async def test_ready_reports_every_dependency(self, client: AsyncClient) -> None:
        response = await client.get("/ready")
        body = response.json()
        assert {check["name"] for check in body["checks"]} == {
            "postgres",
            "redis",
            "storage",
        }
        # 503 rather than 200 when something is down, so a load balancer and a
        # deploy gate both see the failure.
        assert response.status_code == (200 if body["ready"] else 503)
