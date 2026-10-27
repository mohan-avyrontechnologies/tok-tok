"""A name stored as two halves, because the second half has a job.

One `display_name` was enough while a name was only ever shown. It stopped
being enough the moment two of them had to be told apart: a recording that
says "Hari" against an address book holding two Haris has nothing to choose
with, and the product's answer was to pick the better-scoring one — a coin
toss wearing a confidence percentage.

So the split is not a form-design preference. The first name is the label and
the full name is the disambiguator, and keeping both in one string meant the
product had neither reliably.

Three things are tested here, and the third is the one that would otherwise
rot quietly:

**The rule**, in `core/person_names.py`, including what it does with the
names it gets wrong.

**The seams** — registration, the profile patch — where a name enters and
where `display_name` must stay derived rather than assigned.

**Whether anybody has checked.** Every existing account was split by cutting
`display_name` at its first space. That is a guess, and `names_confirmed_at`
is the difference between a guess that announces itself and one that does
not. A split nobody has confirmed is what two people now get told apart by,
so the column is load-bearing rather than cosmetic.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, register
from toktok.core import person_names
from toktok.db.models import Profile
from toktok.db.session import session_scope

pytestmark = pytest.mark.integration


async def profile_of(user_id: str) -> Profile:
    async with session_scope() as db:
        found = await db.scalar(select(Profile).where(Profile.user_id == user_id))
        assert found is not None
        return found


async def sign_up(client: AsyncClient, **body: Any) -> dict[str, Any]:
    """Register with whatever shape the test wants, and return the session."""
    response = await client.post(
        "/v1/auth/register",
        json={"password": "a-long-enough-password", **body},
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


class TestTheRule:
    def test_the_first_word_is_the_first_name(self) -> None:
        assert person_names.split_one_name("Abhilash Kumar") == ("Abhilash", "Kumar")

    def test_everything_after_it_is_the_last_name(self) -> None:
        # Not "the second word". "Hari Prasad Reddy" has a two-word surname
        # far more often than it has a middle name, in the names this product
        # sees, and the full name comes out the same either way — which is
        # what the second half is actually for.
        assert person_names.split_one_name("Hari Prasad Reddy") == ("Hari", "Prasad Reddy")

    def test_one_name_has_no_second_half(self) -> None:
        """`None`, not `""`.

        A person with one name has one name. An empty string would make that
        indistinguishable from a last name the product lost somewhere, and
        the two want opposite handling: one is finished, the other is a bug.
        """
        assert person_names.split_one_name("Madonna") == ("Madonna", None)

    def test_extra_spaces_are_not_a_different_person(self) -> None:
        # Pasted out of a spreadsheet, typed with a stray space. Same name.
        assert person_names.split_one_name("  Abhilash   Kumar  ") == ("Abhilash", "Kumar")

    def test_nothing_at_all_is_empty_rather_than_an_error(self) -> None:
        # The caller decides whether that is allowed: registration refuses
        # it, and the migration cannot meet it because `display_name` is
        # already NOT NULL.
        assert person_names.split_one_name("") == ("", None)
        assert person_names.split_one_name(None) == ("", None)

    def test_each_half_is_bounded(self) -> None:
        # Both halves have to fit the column the full name is compared
        # against, so neither may be the full 120.
        first, last = person_names.split_one_name("A" * 200 + " " + "B" * 200)

        assert len(first) == person_names.MAX_HALF
        assert last is not None and len(last) == person_names.MAX_HALF

    def test_the_full_name_is_both_halves(self) -> None:
        assert person_names.full_name("Hari", "Prasad") == "Hari Prasad"

    def test_the_full_name_of_one_name_is_that_name(self) -> None:
        # No trailing space, which would be a matching surface that matches
        # nothing.
        assert person_names.full_name("Madonna", None) == "Madonna"
        assert person_names.full_name("Madonna", "   ") == "Madonna"

    def test_what_gets_displayed_is_the_first_name(self) -> None:
        assert person_names.display_from("Hari", "Prasad") == "Hari"

    def test_a_row_with_no_first_name_still_shows_something(self) -> None:
        # Shouldn't happen, and a blank label on a message is worse than a
        # long one if it does.
        assert person_names.display_from("", "Prasad") == "Prasad"

    def test_nothing_is_stripped_or_lowercased(self) -> None:
        """Honorifics are `core/resolver.py`'s business, at match time.

        A name is stored the way its owner wrote it. "Mr" and "garu" are
        removed from a *copy* when two names are being compared, and a name
        with the honorific removed from the database is a name that can never
        be shown back to the person who gave it.
        """
        assert person_names.split_one_name("Mr Hari Prasad") == ("Mr", "Hari Prasad")


class TestSigningUp:
    async def test_both_halves_are_kept_as_given(self, client: AsyncClient) -> None:
        session = await sign_up(
            client, email="halves@example.com", first_name="Hari", last_name="Prasad"
        )

        profile = await profile_of(session["user"]["id"])
        assert profile.first_name == "Hari"
        assert profile.last_name == "Prasad"

    async def test_the_display_name_is_the_first_name(self, client: AsyncClient) -> None:
        """Derived, never sent.

        A row says "Hari", not "Hari Prasad". Nobody wants to read a surname
        nine times down a list of tasks, and the second half adds nothing
        while there is only one Hari in the room.
        """
        session = await sign_up(
            client, email="display@example.com", first_name="Hari", last_name="Prasad"
        )

        assert session["user"]["display_name"] == "Hari"
        assert (await profile_of(session["user"]["id"])).display_name == "Hari"

    async def test_the_full_name_becomes_something_the_resolver_can_match(
        self, client: AsyncClient
    ) -> None:
        """Otherwise the second half is stored and changes nothing.

        `name_variants` is the list the resolver searches. The full name has
        to be in it from the first minute, because telling two Haris apart is
        the entire reason it is collected.
        """
        session = await sign_up(
            client, email="surface@example.com", first_name="Hari", last_name="Prasad"
        )

        profile = await profile_of(session["user"]["id"])
        assert "Hari Prasad" in profile.name_variants
        assert "Hari" in profile.name_variants

    async def test_one_name_does_not_get_a_duplicate_surface(self, client: AsyncClient) -> None:
        session = await sign_up(client, email="one@example.com", display_name="Madonna")

        profile = await profile_of(session["user"]["id"])
        assert profile.name_variants == ["Madonna"]
        assert profile.last_name is None

    async def test_somebody_who_typed_both_halves_is_not_asked_again(
        self, client: AsyncClient
    ) -> None:
        session = await sign_up(
            client, email="asked@example.com", first_name="Hari", last_name="Prasad"
        )

        assert session["user"]["names_confirmed_at"] is not None

    async def test_a_blank_half_is_refused(self, client: AsyncClient) -> None:
        response = await client.post(
            "/v1/auth/register",
            json={
                "email": "blank@example.com",
                "password": "a-long-enough-password",
                "first_name": "Hari",
                "last_name": "   ",
            },
        )

        assert response.status_code == 422, response.text

    async def test_a_name_with_no_halves_at_all_is_refused(self, client: AsyncClient) -> None:
        response = await client.post(
            "/v1/auth/register",
            json={"email": "none@example.com", "password": "a-long-enough-password"},
        )

        assert response.status_code == 422, response.text


class TestTheClientOneVersionBehind:
    """`display_name` alone still works, and still counts as a guess.

    Not politeness. `RegisterRequest` forbids unknown fields, so removing the
    field outright would turn every sign-up from the already-shipped build
    into a 422 about an unexpected key until its update reached the phone —
    and an update reaches a phone on its *second* launch.
    """

    async def test_one_string_is_split(self, client: AsyncClient) -> None:
        session = await sign_up(client, email="legacy@example.com", display_name="Abhilash Kumar")

        profile = await profile_of(session["user"]["id"])
        assert (profile.first_name, profile.last_name) == ("Abhilash", "Kumar")

    async def test_a_guess_does_not_rename_anybody(self, client: AsyncClient) -> None:
        """The rule is `display_name = first_name`, and not yet for these.

        A split is a guess. Deriving the label from it would mean somebody
        opening the app to find themselves called "Abhilash" on the strength
        of a cut at a space they have never been shown — and the migration
        refuses to do exactly that to the existing table, for exactly that
        reason. The rename lands when they confirm.
        """
        session = await sign_up(client, email="noname@example.com", display_name="Abhilash Kumar")

        assert (await profile_of(session["user"]["id"])).display_name == "Abhilash Kumar"

    async def test_the_split_is_not_treated_as_confirmed(self, client: AsyncClient) -> None:
        """The assertion this file exists for.

        Cutting a string at its first space is the same guess the migration
        makes, and it is wrong in the same two ways — "Mary Jane Watson" and
        a name written surname-first. Stamping it confirmed would retire the
        one-time prompt on the strength of the guess the prompt is there to
        check.
        """
        session = await sign_up(client, email="guess@example.com", display_name="Abhilash Kumar")

        assert session["user"]["names_confirmed_at"] is None

    async def test_the_halves_win_when_both_shapes_arrive(self, client: AsyncClient) -> None:
        session = await sign_up(
            client,
            email="both@example.com",
            display_name="Somebody Else",
            first_name="Hari",
            last_name="Prasad",
        )

        profile = await profile_of(session["user"]["id"])
        assert (profile.first_name, profile.last_name) == ("Hari", "Prasad")
        assert profile.display_name == "Hari"


class TestConfirmingTheSplit:
    """The one-time prompt, which is the whole answer to a guessed name."""

    async def test_sending_both_halves_settles_it(self, client: AsyncClient) -> None:
        session = await sign_up(client, email="fix@example.com", display_name="Mary Jane Watson")
        assert session["user"]["names_confirmed_at"] is None

        fixed = await client.patch(
            "/v1/users/me",
            json={"first_name": "Mary Jane", "last_name": "Watson"},
            headers=auth_headers(session),
        )

        assert fixed.status_code == 200, fixed.text
        profile = await profile_of(session["user"]["id"])
        assert (profile.first_name, profile.last_name) == ("Mary Jane", "Watson")
        assert profile.names_confirmed_at is not None
        # And the label follows, which is what settles the rename the
        # migration deliberately did not do.
        assert profile.display_name == "Mary Jane"

    async def test_the_old_name_stops_being_a_matching_surface(self, client: AsyncClient) -> None:
        """A corrected name that still matches the wrong one is not corrected.

        `name_variants` is what the resolver searches, so a rename that left
        the previous spellings in it would keep answering to them — which for
        a *surname* correction means the person stays confusable with exactly
        the namesake the correction was made to separate them from.
        """
        session = await sign_up(client, email="stale@example.com", display_name="Hari Kumar")

        await client.patch(
            "/v1/users/me",
            json={"first_name": "Hari", "last_name": "Prasad"},
            headers=auth_headers(session),
        )

        profile = await profile_of(session["user"]["id"])
        assert "Hari Prasad" in profile.name_variants
        assert "Hari Kumar" not in profile.name_variants

    async def test_a_hand_added_spelling_survives_the_correction(self, client: AsyncClient) -> None:
        # The ways somebody's name is really said are theirs, and a surname
        # correction is no reason to lose them.
        session = await sign_up(
            client, email="variants@example.com", first_name="Hari", last_name="Kumar"
        )
        await client.patch(
            "/v1/users/me",
            json={"name_variants": ["హరి"]},
            headers=auth_headers(session),
        )

        await client.patch(
            "/v1/users/me",
            json={"first_name": "Hari", "last_name": "Prasad"},
            headers=auth_headers(session),
        )

        profile = await profile_of(session["user"]["id"])
        assert "హరి" in profile.name_variants
        assert "Hari Prasad" in profile.name_variants

    async def test_somebody_can_say_they_have_one_name(self, client: AsyncClient) -> None:
        """Which is exactly what a wrong split needs.

        "Hari anna" is a nickname, not a name and a surname, and the
        migration will have called "anna" a surname. Clearing the second half
        has to be possible or that person is stuck with it.
        """
        session = await sign_up(client, email="single@example.com", display_name="Hari anna")
        assert (await profile_of(session["user"]["id"])).last_name == "anna"

        await client.patch(
            "/v1/users/me",
            json={"first_name": "Hari", "last_name": None},
            headers=auth_headers(session),
        )

        profile = await profile_of(session["user"]["id"])
        assert profile.last_name is None
        assert profile.names_confirmed_at is not None

    async def test_an_old_client_renaming_somebody_does_not_settle_it(
        self, client: AsyncClient
    ) -> None:
        # `display_name` is still accepted on the patch so an older client
        # can rename somebody rather than 422 — and it is still a split, so
        # it still leaves the prompt standing.
        session = await sign_up(client, email="oldpatch@example.com", display_name="Hari Kumar")

        await client.patch(
            "/v1/users/me",
            json={"display_name": "Hari Prasad"},
            headers=auth_headers(session),
        )

        profile = await profile_of(session["user"]["id"])
        assert (profile.first_name, profile.last_name) == ("Hari", "Prasad")
        assert profile.names_confirmed_at is None
        # And the name they asked to be called is the name they are called.
        assert profile.display_name == "Hari Prasad"

    async def test_the_session_payload_says_whether_to_ask(self, client: AsyncClient) -> None:
        """On the session rather than behind its own call.

        The prompt belongs at the start of a session, not the first time
        somebody wanders into Settings, so the client has to know at launch.
        """
        session = await register(client, email="payload@example.com", display_name="Hari Kumar")

        me = await client.get("/v1/auth/me", headers=auth_headers(session))

        assert me.status_code == 200, me.text
        body = me.json()
        assert body["first_name"] == "Hari"
        assert body["last_name"] == "Kumar"
        assert body["names_confirmed_at"] is None


class TestTellingTwoPeopleApart:
    async def test_a_full_name_resolves_where_a_first_name_cannot(
        self, client: AsyncClient
    ) -> None:
        """The reason any of this exists.

        Two Haris. "Hari" is a coin toss and must stay one; "Hari Prasad" is
        decisive, and it is decisive *because* the full name reached
        `name_variants`.
        """
        from toktok.core import resolver

        one = await sign_up(client, email="hp@example.com", first_name="Hari", last_name="Prasad")
        two = await sign_up(client, email="hk@example.com", first_name="Hari", last_name="Kumar")

        candidates = []
        for session in (one, two):
            profile = await profile_of(session["user"]["id"])
            candidates.append(
                resolver.Candidate(
                    target_id=profile.user_id,
                    target_type="user",
                    display_name=profile.display_name,
                    name_variants=tuple(profile.name_variants),
                )
            )

        decisive = resolver.resolve("Hari Prasad", candidates)
        coin_toss = resolver.resolve("Hari", candidates)

        assert decisive.decision == "confident"
        assert decisive.best is not None
        assert decisive.best.candidate.target_id == one["user"]["id"]
        # And the bare first name is still refused, which is the other half
        # of the same promise.
        assert coin_toss.decision == "ambiguous"
