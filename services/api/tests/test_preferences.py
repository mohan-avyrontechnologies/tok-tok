"""What each person wants to be told about, and when.

Six columns that reproduce behaviour which used to be hardcoded, so the thing
most worth asserting is that nobody's experience changed on the day they
arrived: the defaults are the old constants, and an account nobody has touched
behaves exactly as it did.

Two of them carry real risk and get most of the attention here.

**The quiet window.** `core.obligations.policy_for` expresses "never quiet" as
a window of zero length, which is elegant inside the state machine and a trap
at the edge: a person who sets 21 to 21 would see hours on their settings
screen and get notifications all night. Both the request schema and the
service refuse it, and they have to refuse it separately — the schema can only
compare two values that arrived together, and a PATCH that moves one hour onto
the stored value of the other is the same mistake arriving by a route the
schema cannot see.

**The hours themselves.** Bounded in the database as well as the API, because
the sweep reads them to decide whether to stay silent and an out-of-range hour
would be wrong for one person forever with nothing to report it.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register
from toktok.core import obligations as machine

pytestmark = pytest.mark.integration

PASSWORD = "a-fine-passphrase-here"


async def profile(client: AsyncClient, session: dict[str, Any]) -> dict[str, Any]:
    response = await client.get("/v1/users/me", headers=auth_headers(session))
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


async def patch(
    client: AsyncClient, session: dict[str, Any], **changes: Any
) -> tuple[int, dict[str, Any]]:
    response = await client.patch("/v1/users/me", json=changes, headers=auth_headers(session))
    return response.status_code, response.json()


class TestTheDefaults:
    """A new account behaves exactly as every account did before these existed."""

    async def test_a_fresh_account_matches_the_old_hardcoded_policy(
        self, client: AsyncClient
    ) -> None:
        session = await register(client, password=PASSWORD)
        me = await profile(client, session)

        assert me["quiet_hours_enabled"] is True
        assert me["quiet_start_hour"] == machine.DEFAULT_POLICY.quiet_start_hour == 21
        assert me["quiet_end_hour"] == machine.DEFAULT_POLICY.quiet_end_hour == 8
        assert me["notify_push"] is True
        assert me["notify_obligations"] is True
        # Null, not a copy of preferred_language: somebody who changes their
        # interface language should not have to change this too.
        assert me["default_recording_language"] is None

    async def test_they_are_private(self, client: AsyncClient, second_device: AsyncClient) -> None:
        """Preferences are decisions about an account, not facts about a person."""
        mine = await register(client, email="a@example.com", password=PASSWORD)
        theirs = await register(
            second_device, email="b@example.com", display_name="Uday", password=PASSWORD
        )

        response = await client.get(f"/v1/users/{theirs['user']['id']}", headers=auth_headers(mine))
        assert response.status_code == 200
        for private in (
            "quiet_hours_enabled",
            "quiet_start_hour",
            "notify_push",
            "notify_obligations",
            "default_recording_language",
        ):
            assert private not in response.json(), private


class TestSettingThem:
    async def test_each_preference_round_trips(self, client: AsyncClient) -> None:
        session = await register(client, password=PASSWORD)

        status, body = await patch(
            client,
            session,
            quiet_hours_enabled=False,
            quiet_start_hour=23,
            quiet_end_hour=6,
            notify_push=False,
            notify_obligations=False,
            default_recording_language="te-IN",
        )
        assert status == 200, body
        assert body["quiet_hours_enabled"] is False
        assert body["quiet_start_hour"] == 23
        assert body["quiet_end_hour"] == 6
        assert body["notify_push"] is False
        assert body["notify_obligations"] is False
        assert body["default_recording_language"] == "te-IN"

        # And they survive being read back, rather than only being echoed.
        assert await profile(client, session) == body

    async def test_a_patch_leaves_everything_it_did_not_mention(self, client: AsyncClient) -> None:
        """The contract every other field on this endpoint already has."""
        session = await register(client, password=PASSWORD)
        await patch(client, session, quiet_start_hour=22, quiet_end_hour=7, notify_push=False)

        _, body = await patch(client, session, status_text="In a meeting")
        assert body["quiet_start_hour"] == 22
        assert body["quiet_end_hour"] == 7
        assert body["notify_push"] is False
        assert body["status_text"] == "In a meeting"

    async def test_turning_quiet_hours_off_keeps_the_hours(self, client: AsyncClient) -> None:
        """So turning them back on restores the window this person chose."""
        session = await register(client, password=PASSWORD)
        await patch(client, session, quiet_start_hour=23, quiet_end_hour=6)

        _, off = await patch(client, session, quiet_hours_enabled=False)
        assert off["quiet_start_hour"] == 23
        assert off["quiet_end_hour"] == 6

        _, on = await patch(client, session, quiet_hours_enabled=True)
        assert (on["quiet_start_hour"], on["quiet_end_hour"]) == (23, 6)

    async def test_an_empty_string_clears_the_recording_language(self, client: AsyncClient) -> None:
        """Null means "leave it alone" for every other field here, so there has
        to be another way to say "go back to following my interface language"."""
        session = await register(client, password=PASSWORD)
        await patch(client, session, default_recording_language="hi-IN")

        _, body = await patch(client, session, default_recording_language="")
        assert body["default_recording_language"] is None


class TestWhatIsRefused:
    @pytest.mark.parametrize("hour", [-1, 24, 25, 100])
    @pytest.mark.parametrize("field", ["quiet_start_hour", "quiet_end_hour"])
    async def test_an_hour_outside_the_day_is_rejected(
        self, client: AsyncClient, field: str, hour: int
    ) -> None:
        session = await register(client, password=PASSWORD)
        status, _ = await patch(client, session, **{field: hour})
        assert status == 422

    async def test_a_zero_length_window_is_refused_when_both_arrive(
        self, client: AsyncClient
    ) -> None:
        """`start == end` is how the state machine spells "never quiet".

        Accepting it would hand somebody a settings screen whose hours say one
        thing and whose behaviour says another.
        """
        session = await register(client, password=PASSWORD)
        status, body = await patch(client, session, quiet_start_hour=21, quiet_end_hour=21)
        assert status == 422
        assert "same hour" in str(body)

    async def test_a_zero_length_window_is_refused_one_hour_at_a_time(
        self, client: AsyncClient
    ) -> None:
        """The case the schema cannot see.

        Stored 21 to 8; a PATCH moving *only* the end hour to 21 produces the
        same zero-length window, and both values never appear in one request.
        """
        session = await register(client, password=PASSWORD)
        # 422, like the schema's refusal: the two routes into the same mistake
        # should not produce different status codes for the caller to handle.
        status, body = await patch(client, session, quiet_end_hour=21)
        assert status == 422, body
        assert "same hour" in str(body)

        # And the stored values are untouched by the refusal.
        me = await profile(client, session)
        assert (me["quiet_start_hour"], me["quiet_end_hour"]) == (21, 8)

    async def test_an_unsupported_recording_language_is_refused(self, client: AsyncClient) -> None:
        session = await register(client, password=PASSWORD)
        status, body = await patch(client, session, default_recording_language="ja-JP")
        assert status == 422
        assert "not supported" in str(body)

    async def test_an_unknown_preference_is_refused(self, client: AsyncClient) -> None:
        """`extra="forbid"`: a typo must not be accepted and silently ignored."""
        session = await register(client, password=PASSWORD)
        status, _ = await patch(client, session, quiet_hours=True)
        assert status == 422

    async def test_nobody_can_set_anybody_elses(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """There is no endpoint that takes a user id, which is the point."""
        await register(client, email="a@example.com", password=PASSWORD)
        theirs = await register(
            second_device, email="b@example.com", display_name="Uday", password=PASSWORD
        )

        _, body = await patch(second_device, theirs, quiet_start_hour=23, quiet_end_hour=5)
        assert body["id"] == theirs["user"]["id"]


class TestTheDatabaseAgrees:
    """The API is not the only way in, so the bound is in both places."""

    @pytest.mark.parametrize("hour", [-1, 24])
    async def test_the_check_constraint_rejects_an_impossible_hour(
        self, client: AsyncClient, hour: int
    ) -> None:
        from sqlalchemy import text

        from toktok.db.session import session_scope

        session = await register(client, password=PASSWORD)
        user_id = session["user"]["id"]

        with pytest.raises(Exception) as caught:
            async with session_scope() as db:
                await db.execute(
                    text("UPDATE users SET quiet_start_hour = :h WHERE id = :id"),
                    {"h": hour, "id": user_id},
                )
        assert "quiet_start_hour" in str(caught.value)
