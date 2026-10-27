"""Two people with one name, and the question the product could not ask.

A name matching two people about equally used to be resolved by taking the
better-scoring one. That is a coin toss, and it ends with somebody else's
task on somebody's list — the most expensive thing this product can get
wrong, because the cost lands on a person who never chose to use it. The
path before that was worse in a quieter way: the row was dropped, so a
commitment said out loud left no trace because two people share a first name.

So it asks. These pin the three parts of that:

**Context first, and only when decisive.** A remembered answer, a name only
one person answers to, the person in this chat, who you actually talk to.
In that order, and the last one weakly — it can tip a close call and must
not carry one, or the product is guessing with extra steps.

**Then it asks, and assigns nothing.** The task stays with whoever spoke,
chasing nobody.

**And it asks once.** A product that asks the same question for ever has not
learned anything.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, register
from toktok.core import resolver, who_was_meant
from toktok.db.models import NamePick
from toktok.db.session import session_scope
from toktok.modules.contacts.naming import PeopleNaming

pytestmark = pytest.mark.integration


def person(target_id: str, first: str, last: str | None, *aliases: str) -> resolver.Candidate:
    return resolver.Candidate(
        target_id=target_id,
        target_type="user",
        display_name=first,
        full_name=f"{first} {last}" if last else first,
        name_variants=tuple(aliases),
    )


PRASAD = person("u-prasad", "Hari", "Prasad")
KUMAR = person("u-kumar", "Hari", "Kumar")
BOTH = [PRASAD, KUMAR]


class TestTheOrderContextIsConsulted:
    def test_an_identical_name_is_a_question(self) -> None:
        """The baseline, and the thing none of the rest may break.

        Two Haris and the word "Hari" is not a hard problem the product
        should try harder at. The information is simply not in the name.
        """
        meant = who_was_meant.settle("Hari", BOTH)

        assert not meant.settled
        assert len(meant.shortlist) == 2

    def test_a_full_name_settles_it(self) -> None:
        # Somebody who says a full name has done the disambiguating
        # themselves. Refusing it is the product declining to hear the answer
        # to its own question.
        meant = who_was_meant.settle("Hari Prasad", BOTH)

        assert meant.user_id == "u-prasad"

    def test_an_alias_settles_it(self) -> None:
        """ "Hari anna" — the only thing that can answer a true namesake.

        Neither has a distinguishing surname on record here, so there is
        nothing in the data to separate them except what the person who knows
        them both wrote down.

        Note it survives honorific stripping. `resolver.normalise` removes
        "anna" when comparing two ordinary names, correctly — it is a term of
        address — and that is exactly the distinguishing word. An exact hit
        on a surface somebody typed wins before any of that applies.
        """
        anna = person("u-prasad", "Hari", None, "Hari anna")
        office = person("u-kumar", "Hari", None, "Hari from office")

        assert who_was_meant.settle("Hari anna", [anna, office]).user_id == "u-prasad"
        assert who_was_meant.settle("Hari from office", [anna, office]).user_id == "u-kumar"

    def test_a_remembered_answer_settles_it(self) -> None:
        meant = who_was_meant.settle("Hari", BOTH, remembered="u-kumar")

        assert meant.user_id == "u-kumar"
        assert "picked this person" in meant.reason

    def test_a_remembered_answer_is_an_instruction_not_a_hint(self) -> None:
        """Why it is checked before scoring rather than added as a prior.

        A prior competes with the name, so a remembered answer could be
        outscored by a better-spelled namesake — the product would have
        asked, been told, and then done something else. That is worse than
        never asking.
        """
        better_spelled = person("u-prasad", "Hari", "Prasad", "Hari", "హరి")

        meant = who_was_meant.settle("Hari", [better_spelled, KUMAR], remembered="u-kumar")

        assert meant.user_id == "u-kumar"

    def test_but_a_full_name_still_overrides_it(self) -> None:
        # Not a reversal of the earlier answer — a different question, asked
        # with enough words to answer itself.
        meant = who_was_meant.settle("Hari Prasad", BOTH, remembered="u-kumar")

        assert meant.user_id == "u-prasad"

    def test_a_pick_pointing_at_nobody_is_ignored(self) -> None:
        # A deleted account, or a pick made for a different spelling. Asking
        # again beats forcing an answer that no longer fits the words.
        meant = who_was_meant.settle("Hari", BOTH, remembered="u-long-gone")

        assert not meant.settled

    def test_who_you_talk_to_can_tip_a_close_call(self) -> None:
        """The prior, doing the job it is for.

        "Udai" against "Uday Kumar" and "Udhav Rao" is a near-miss on one and
        a weak match on the other. Nothing in the name decides it; the fact
        that one of them is who this person actually talks to can.
        """
        talked_to = resolver.Candidate(
            target_id="u-uday",
            target_type="user",
            display_name="Uday",
            full_name="Uday Kumar",
            prior=1.0,
        )
        stranger = resolver.Candidate(
            target_id="u-udhav",
            target_type="user",
            display_name="Udhav",
            full_name="Udhav Rao",
            prior=0.0,
        )

        assert who_was_meant.settle("Uday", [talked_to, stranger]).user_id == "u-uday"

    def test_who_you_talk_to_cannot_carry_one(self) -> None:
        """The assertion that keeps the prior honest.

        Two identical names, one of them messaged constantly. Still a
        question — "you talk to this Hari more" is evidence about the general
        case, and the sentence in front of us is a specific one. A prior
        strong enough to settle this would be guessing with extra steps.
        """
        chatty = resolver.Candidate(
            target_id="u-prasad",
            target_type="user",
            display_name="Hari",
            full_name="Hari Prasad",
            prior=1.0,
        )
        quiet = resolver.Candidate(
            target_id="u-kumar",
            target_type="user",
            display_name="Hari",
            full_name="Hari Kumar",
            prior=0.0,
        )

        assert not who_was_meant.settle("Hari", [chatty, quiet]).settled

    def test_nobody_matching_is_a_different_answer(self) -> None:
        """ "Who is Bartholomew?" is not "which Bartholomew?".

        They look the same on a row — both unsettled — and they need
        different copy. The resolver returns its top five whatever they
        score, so without a floor a name matching nobody comes back with five
        strangers attached, and a picker offering those is worse than saying
        nobody here is called that.
        """
        meant = who_was_meant.settle("Bartholomew", BOTH)

        assert meant.nobody_matched
        assert meant.shortlist == ()

    def test_one_question_however_it_is_spelled(self) -> None:
        # So an answer given for "Hari" is not asked again for "hari" or
        # "Hari garu".
        keys = {who_was_meant.said_key(said) for said in ("Hari", "hari", " HARI ", "Hari garu")}

        assert len(keys) == 1
        assert who_was_meant.said_key("123") == ""


class TestWhatTheAddressBookOffers:
    async def test_a_nickname_is_matched_against(self, client: AsyncClient) -> None:
        """It was not, and voice routing had been reading it all along.

        So the same name resolved differently depending on whether it was
        spoken or typed — a bug that presents as "it works when I say it and
        not when I write it".
        """
        me = await register(client, email="me-nick@example.com", display_name="Anil")
        them = await register(client, email="them-nick@example.com", display_name="Hari Prasad")
        added = await client.post(
            "/v1/contacts",
            json={"email": "them-nick@example.com", "nickname": "Hari anna"},
            headers=auth_headers(me),
        )
        assert added.status_code == 201, added.text

        async with session_scope() as db:
            people = await PeopleNaming(db).candidates(
                [them["user"]["id"]], asked_by=me["user"]["id"]
            )

        assert "Hari anna" in people[0].surfaces()

    async def test_aliases_can_be_set_and_are_matched_against(self, client: AsyncClient) -> None:
        """The mechanism for a genuine namesake, and there was no endpoint.

        `Contact.nickname` could be set when a contact was first added and
        never afterwards — so the one thing that can settle two identical
        names was unreachable.
        """
        me = await register(client, email="me-alias@example.com", display_name="Anil")
        them = await register(client, email="them-alias@example.com", display_name="Hari")
        await client.post(
            "/v1/contacts",
            json={"email": "them-alias@example.com"},
            headers=auth_headers(me),
        )

        edited = await client.patch(
            f"/v1/contacts/{them['user']['id']}",
            json={"aliases": ["Hari anna", "the Hyderabad Hari"]},
            headers=auth_headers(me),
        )

        assert edited.status_code == 200, edited.text
        assert edited.json()["aliases"] == ["Hari anna", "the Hyderabad Hari"]
        async with session_scope() as db:
            people = await PeopleNaming(db).candidates(
                [them["user"]["id"]], asked_by=me["user"]["id"]
            )
        assert "the Hyderabad Hari" in people[0].surfaces()

    async def test_blank_and_repeated_aliases_are_dropped(self, client: AsyncClient) -> None:
        me = await register(client, email="me-dedupe@example.com", display_name="Anil")
        them = await register(client, email="them-dedupe@example.com", display_name="Hari")
        await client.post(
            "/v1/contacts", json={"email": "them-dedupe@example.com"}, headers=auth_headers(me)
        )

        edited = await client.patch(
            f"/v1/contacts/{them['user']['id']}",
            json={"aliases": ["Hari anna", "  ", "Hari anna", " Hari anna "]},
            headers=auth_headers(me),
        )

        assert edited.json()["aliases"] == ["Hari anna"]

    async def test_a_stranger_cannot_be_renamed(self, client: AsyncClient) -> None:
        me = await register(client, email="me-str@example.com", display_name="Anil")
        them = await register(client, email="them-str@example.com", display_name="Hari")

        refused = await client.patch(
            f"/v1/contacts/{them['user']['id']}",
            json={"nickname": "Hari anna"},
            headers=auth_headers(me),
        )

        assert refused.status_code == 404, refused.text

    async def test_the_picker_is_not_a_people_search(self, client: AsyncClient) -> None:
        """The privacy rule this whole module is shaped by.

        Adding a contact matches an email exactly, because a fuzzy search
        over every account lets anybody enumerate the user base. The picker
        resolves against people you already share a conversation with, which
        is a set you can see anyway — so somebody you have never met must not
        appear in it.
        """
        me = await register(client, email="me-priv@example.com", display_name="Anil")
        await register(client, email="hidden@example.com", display_name="Hari Prasad")

        offered = await client.get(
            "/v1/contacts/who", params={"said": "Hari"}, headers=auth_headers(me)
        )

        assert offered.status_code == 200, offered.text
        assert offered.json()["people"] == []


class TestAskedOnce:
    async def test_the_answer_is_kept_and_can_be_corrected(self, client: AsyncClient) -> None:
        """Overwritable, which matters as much as being remembered.

        People change which Hari they mostly mean. A pick that could only be
        set once would be a wrong guess carrying the authority of an answer,
        and correcting it has to be the same single tap that made it.
        """
        me = await register(client, email="me-once@example.com", display_name="Anil")
        first = await register(client, email="h1-once@example.com", display_name="Hari Prasad")
        second = await register(client, email="h2-once@example.com", display_name="Hari Kumar")

        async with session_scope() as db:
            naming = PeopleNaming(db)
            await naming.remember(
                owner_id=me["user"]["id"], said="Hari", chosen_id=first["user"]["id"]
            )
        async with session_scope() as db:
            assert (
                await PeopleNaming(db).remembered(owner_id=me["user"]["id"], said="hari")
                == first["user"]["id"]
            )

        async with session_scope() as db:
            await PeopleNaming(db).remember(
                owner_id=me["user"]["id"], said="Hari", chosen_id=second["user"]["id"]
            )

        async with session_scope() as db:
            assert (
                await PeopleNaming(db).remembered(owner_id=me["user"]["id"], said="Hari")
                == second["user"]["id"]
            )
            rows = list(await db.scalars(select(NamePick)))
        # Replaced, not appended. Two rows for one name is two answers, and
        # nothing could choose between them.
        assert len(rows) == 1

    async def test_an_answer_is_yours_alone(self, client: AsyncClient) -> None:
        # Who *I* mean by "Hari" is not who anybody else means.
        me = await register(client, email="mine-ans@example.com", display_name="Anil")
        you = await register(client, email="yours-ans@example.com", display_name="Bhavna")
        hari = await register(client, email="hari-ans@example.com", display_name="Hari Prasad")

        async with session_scope() as db:
            await PeopleNaming(db).remember(
                owner_id=me["user"]["id"], said="Hari", chosen_id=hari["user"]["id"]
            )

        async with session_scope() as db:
            assert (
                await PeopleNaming(db).remembered(owner_id=you["user"]["id"], said="Hari") is None
            )

    async def test_a_name_with_no_letters_is_not_remembered(self, client: AsyncClient) -> None:
        me = await register(client, email="junk-ans@example.com", display_name="Anil")

        async with session_scope() as db:
            await PeopleNaming(db).remember(owner_id=me["user"]["id"], said="123", chosen_id="x")
            assert list(await db.scalars(select(NamePick))) == []


class TestTheLedgerSide:
    async def test_an_unsettled_name_is_written_down_unlinked(self, client: AsyncClient) -> None:
        """Never attached to either, and the reason is sharper here.

        A task on the wrong list is one tap to fix. A ledger entry linked to
        the wrong account nets into a balance, and a balance quietly says
        somebody owes money they do not — so the entry keeps the words,
        shows in the ledger, chases as normal, and stays unlinked until
        somebody says which Hari.
        """
        me = await register(client, email="led-me@example.com", display_name="Anil")

        made = await client.post(
            "/v1/ledger",
            json={
                "direction": "owed_to_me",
                "amount": "2000",
                "currency": "INR",
                "counterparty_name": "Hari",
            },
            headers=auth_headers(me),
        )

        assert made.status_code == 201, made.text
        entry = made.json()["entry"]
        assert entry["counterparty_id"] is None
        assert entry["counterparty_name"] == "Hari"

    async def test_it_can_be_linked_once_somebody_says_which(self, client: AsyncClient) -> None:
        me = await register(client, email="led-link@example.com", display_name="Anil")
        hari = await register(client, email="led-hari@example.com", display_name="Hari Prasad")
        await client.post(
            "/v1/contacts", json={"email": "led-hari@example.com"}, headers=auth_headers(me)
        )
        made = await client.post(
            "/v1/ledger",
            json={
                "direction": "owed_to_me",
                "amount": "2000",
                "currency": "INR",
                "counterparty_name": "Hari",
            },
            headers=auth_headers(me),
        )
        entry_id = made.json()["entry"]["id"]

        linked = await client.patch(
            f"/v1/ledger/{entry_id}",
            json={"counterparty_id": hari["user"]["id"]},
            headers=auth_headers(me),
        )

        assert linked.status_code == 200, linked.text
        assert linked.json()["entry"]["counterparty_id"] == hari["user"]["id"]

    async def test_a_stranger_cannot_be_linked(self, client: AsyncClient) -> None:
        """The hole this would otherwise be.

        An endpoint that attaches a debt to any account id it is handed is
        worse than the guessing it replaced — and in the one domain where a
        wrong row costs the most.
        """
        me = await register(client, email="led-bad@example.com", display_name="Anil")
        stranger = await register(client, email="led-x@example.com", display_name="Mohan Rao")
        made = await client.post(
            "/v1/ledger",
            json={
                "direction": "owed_to_me",
                "amount": "2000",
                "currency": "INR",
                "counterparty_name": "Hari",
            },
            headers=auth_headers(me),
        )
        entry_id = made.json()["entry"]["id"]

        refused = await client.patch(
            f"/v1/ledger/{entry_id}",
            json={"counterparty_id": stranger["user"]["id"]},
            headers=auth_headers(me),
        )

        assert refused.status_code == 422, refused.text


class TestVoiceMessagesStillAsk:
    """Unchanged, deliberately — it already worked.

    `/v1/ai/route` has asked "which one?" since it shipped, with radio chips
    and confidence percentages, and `requires_confirmation` is false only
    when every name resolved cleanly. That flow is the model the rest of this
    was built to match, not something to replace.

    Asserted here rather than left to `test_voice_routing.py` because the
    change that could break it is in `resolver.resolve`, which both paths now
    share: an exact-match shortcut that fired too eagerly would turn a
    question into an unprompted send.
    """

    async def test_two_namesakes_still_require_confirmation(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        speaker = await register(client, email="vm-me@example.com", display_name="Anil")
        await register(second_device, email="vm-a@example.com", display_name="Priya Sharma")
        await second_device.post(
            "/v1/auth/register",
            json={
                "email": "vm-b@example.com",
                "password": "a-long-enough-password",
                "display_name": "Priya Nair",
                "platform": "web",
            },
        )

        routed = await client.post(
            "/v1/ai/route",
            headers=auth_headers(speaker),
            json={"transcript": "Tell Priya the notes are ready", "language": "en-IN"},
        )

        assert routed.status_code == 201, routed.text
        assert routed.json()["requires_confirmation"] is True
        assert routed.json()["targets"][0]["decision"] == "ambiguous"
