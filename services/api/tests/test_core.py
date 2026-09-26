"""Unit tests for the framework-free core.

These need no database, no Redis and no network — which is the point of
keeping ``core`` free of FastAPI. If a test here starts needing a fixture,
something has leaked into the wrong layer.
"""

from __future__ import annotations

import datetime as dt

import pytest
from argon2 import PasswordHasher

from toktok.core.errors import AuthenticationError
from toktok.core.ids import ID_LENGTH, is_valid_id, new_id
from toktok.core.permissions import (
    ConversationRole,
    PlatformRole,
    can_delete_conversation,
    can_delete_message,
    can_edit_message,
    can_manage_members,
    can_post_message,
    can_route_to_conversation,
    platform_role_at_least,
)
from toktok.core.security import (
    create_token,
    decode_token,
    hash_password,
    needs_rehash,
    new_refresh_token_value,
    verify_password,
)

# 32+ bytes: below that PyJWT warns, and so would our own startup guard.
SECRET = "test-secret-that-is-long-enough-for-hs256"
ALGORITHM = "HS256"


class TestIds:
    def test_new_id_is_valid_and_right_length(self) -> None:
        value = new_id()
        assert len(value) == ID_LENGTH
        assert is_valid_id(value)

    def test_ids_sort_by_creation_order(self) -> None:
        # ULIDs are time-ordered, which is what lets a client sort optimistic
        # messages before the server has assigned a sequence number.
        ids = [new_id() for _ in range(50)]
        assert ids == sorted(ids)

    @pytest.mark.parametrize("value", ["", "not-a-ulid", "x" * ID_LENGTH, "0" * 25])
    def test_rejects_malformed(self, value: str) -> None:
        assert not is_valid_id(value)


class TestPasswords:
    def test_round_trip(self) -> None:
        digest = hash_password("correct horse battery staple")
        assert verify_password("correct horse battery staple", digest)
        assert not verify_password("wrong password", digest)

    def test_hash_is_salted(self) -> None:
        assert hash_password("same") != hash_password("same")

    def test_verify_rejects_garbage_hash(self) -> None:
        assert not verify_password("anything", "not-a-hash")

    def test_parameters_stay_at_or_above_the_owasp_floor(self) -> None:
        """The cost is deliberate in both directions.

        Below this, stored passwords get cheaper to crack. Above it — the
        library default is m=64MiB, t=3, p=4 — login took 1.6 seconds on the
        instance this runs on, most of it spent on four threads contending
        for a tenth of a CPU. Both mistakes are silent, so the numbers are
        pinned rather than left to whatever the library ships next.
        """
        digest = hash_password("correct horse battery staple")
        # $argon2id$v=19$m=19456,t=2,p=1$...
        assert digest.startswith("$argon2id$")
        parameters = dict(pair.split("=", 1) for pair in digest.split("$")[3].split(","))
        assert int(parameters["m"]) >= 19_456
        assert int(parameters["t"]) >= 2
        # One thread, on purpose: parallelism a starved CPU cannot deliver is
        # paid for in coordination and returned as nothing.
        assert int(parameters["p"]) == 1

    def test_a_hash_made_with_other_parameters_is_upgraded(self) -> None:
        """Nobody is logged out by a parameter change.

        `auth.service` rehashes on the next successful sign-in, but only if
        this reports the old hash as stale — so this is the half that makes
        the migration real.
        """
        old_parameters = PasswordHasher(time_cost=4, memory_cost=65_536, parallelism=4)
        stale = old_parameters.hash("correct horse battery staple")

        assert verify_password("correct horse battery staple", stale)
        assert needs_rehash(stale)
        assert not needs_rehash(hash_password("correct horse battery staple"))

    def test_refresh_values_are_unique(self) -> None:
        values = {new_refresh_token_value() for _ in range(100)}
        assert len(values) == 100


class TestTokens:
    def _token(self, **overrides: object) -> str:
        kwargs: dict[str, object] = {
            "subject": "user-1",
            "token_type": "access",
            "secret": SECRET,
            "algorithm": ALGORITHM,
            "ttl_seconds": 900,
            "jti": "jti-1",
        }
        kwargs.update(overrides)
        return create_token(**kwargs)  # type: ignore[arg-type]

    def test_round_trip(self) -> None:
        claims = decode_token(
            self._token(), secret=SECRET, algorithm=ALGORITHM, expected_type="access"
        )
        assert claims.subject == "user-1"
        assert claims.token_type == "access"
        assert claims.expires_at > claims.issued_at

    def test_rejects_wrong_secret(self) -> None:
        with pytest.raises(AuthenticationError):
            decode_token(
                self._token(),
                secret="another-secret-that-is-long-enough-for-hs256",
                algorithm=ALGORITHM,
            )

    def test_rejects_expired(self) -> None:
        past = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
        token = self._token(ttl_seconds=60, now=past)
        with pytest.raises(AuthenticationError):
            decode_token(token, secret=SECRET, algorithm=ALGORITHM)

    def test_refresh_token_is_not_accepted_as_access(self) -> None:
        """A stolen refresh token must not work as a bearer credential."""
        refresh = self._token(token_type="refresh")
        with pytest.raises(AuthenticationError):
            decode_token(refresh, secret=SECRET, algorithm=ALGORITHM, expected_type="access")


class TestPermissions:
    def test_non_member_cannot_post(self) -> None:
        assert not can_post_message(None)
        assert can_post_message(ConversationRole.MEMBER)

    def test_only_author_edits(self) -> None:
        assert can_edit_message(actor_id="a", author_id="a")
        assert not can_edit_message(actor_id="b", author_id="a")

    def test_admin_may_delete_but_not_edit_others(self) -> None:
        assert can_delete_message(
            actor_id="admin", author_id="someone", role=ConversationRole.ADMIN
        )
        assert not can_edit_message(actor_id="admin", author_id="someone")

    def test_member_cannot_delete_others_or_manage(self) -> None:
        assert not can_delete_message(actor_id="m", author_id="other", role=ConversationRole.MEMBER)
        assert not can_manage_members(ConversationRole.MEMBER)
        assert can_manage_members(ConversationRole.OWNER)

    def test_only_owner_deletes_conversation(self) -> None:
        assert can_delete_conversation(ConversationRole.OWNER)
        assert not can_delete_conversation(ConversationRole.ADMIN)

    def test_ai_routing_cannot_exceed_the_speakers_own_reach(self) -> None:
        """The resolver must never deliver somewhere the user could not."""
        for role in (None, ConversationRole.MEMBER, ConversationRole.ADMIN):
            assert can_route_to_conversation(role) == can_post_message(role)

    def test_platform_role_ranking(self) -> None:
        assert platform_role_at_least(PlatformRole.SUPER_ADMIN, PlatformRole.ADMIN)
        assert not platform_role_at_least(PlatformRole.USER, PlatformRole.ADMIN)
