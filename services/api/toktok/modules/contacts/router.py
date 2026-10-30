"""Contacts module — the address book voice routing will resolve against.

Two things live here that matter later: ``interaction_score``, which gives
P5's resolver a prior for who this person actually talks to, and the lookup
that turns a typed email into someone you can open a conversation with.

Lookup is deliberately exact-match on email rather than a search. A fuzzy
people-search over every account would let anyone enumerate the user base by
typing letters, which is a privacy leak dressed up as a feature.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import selectinload

from toktok.api.deps import CurrentUserId, DbSession
from toktok.core.errors import NotFoundError, ValidationError
from toktok.core.ids import new_id
from toktok.core.phone import normalise_number
from toktok.db.models import CallRecordOptout, Contact, Profile, User
from toktok.modules.contacts.naming import PeopleNaming

router = APIRouter(prefix="/contacts", tags=["contacts"])


class ContactSummary(BaseModel):
    user_id: str
    #: Their own first name.
    display_name: str
    #: Both halves of their own name. What a picker shows, because two
    #: namesakes have identical display names by definition.
    full_name: str = ""
    avatar_url: str | None
    #: What you call them. A label: one string, shown instead of their own
    #: name wherever there is room for one.
    nickname: str | None
    #: The other things you might *say* when you mean them: "Hari anna",
    #: "Hari from office".
    #:
    #: Matching surfaces, not labels, which is why this is a list and
    #: `nickname` is not. For two people called Hari with no distinguishing
    #: surname on record, these are the only thing that can ever settle which
    #: one was meant — the information is not in the shared name, so it has
    #: to come from the person who knows them both.
    aliases: list[str] = []
    status_text: str | None
    interaction_score: float


class ContactListResponse(BaseModel):
    contacts: list[ContactSummary]


class AddContactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    nickname: Annotated[str, Field(max_length=120)] | None = None

    @field_validator("email")
    @classmethod
    def normalise(cls, value: str) -> str:
        return value.strip().lower()


@router.get("", response_model=ContactListResponse, summary="Your contacts")
async def list_contacts(db: DbSession, user_id: CurrentUserId) -> ContactListResponse:
    rows = await db.execute(
        select(Contact, Profile)
        .join(Profile, Profile.user_id == Contact.contact_user_id)
        .join(User, User.id == Contact.contact_user_id)
        .where(Contact.owner_id == user_id, User.is_active.is_(True))
        # Most-talked-to first: the same prior P5's resolver uses, surfaced so
        # the list matches what the user expects to see at the top.
        .order_by(Contact.interaction_score.desc(), Profile.display_name.asc())
    )
    return ContactListResponse(
        contacts=[
            ContactSummary(
                user_id=contact.contact_user_id,
                display_name=profile.display_name,
                avatar_url=profile.avatar_url,
                full_name=profile.full_name,
                nickname=contact.nickname,
                aliases=list(contact.aliases or []),
                status_text=profile.status_text,
                interaction_score=contact.interaction_score,
            )
            for contact, profile in rows
        ]
    )


class PersonItCouldBe(BaseModel):
    """One of the people a name might have meant."""

    user_id: str
    display_name: str
    #: What a picker shows. Two namesakes have identical display names by
    #: definition, so the full name is the only label that can tell them
    #: apart.
    full_name: str
    known_as: str | None = None
    confidence: float


class WhoItCouldBeResponse(BaseModel):
    said: str
    reason: str
    #: Empty means nobody plausible, which is a different question — "who is
    #: Hari?" — and the client says so rather than showing an empty list
    #: under a prompt to choose.
    people: list[PersonItCouldBe] = []


@router.get(
    "/who",
    response_model=WhoItCouldBeResponse,
    summary="Which of them could this name be",
)
async def who_it_could_be(
    db: DbSession,
    user_id: CurrentUserId,
    said: Annotated[str, Query(min_length=1, max_length=120)],
) -> WhoItCouldBeResponse:
    """The people a name might mean, from this person's own address book.

    Declared above `POST ""` and far above anything parameterised — `/who`
    would otherwise be a perfectly good contact id as far as the router is
    concerned. See the note in `modules/obligations/router.py`: that exact
    mistake made place reminders silently stop working for two days.

    Not a people search, and the distinction is the privacy one that shapes
    this whole module. `POST /contacts` matches an email exactly because a
    fuzzy search over every account lets anybody enumerate the user base.
    This resolves against the people you already share a conversation with,
    which is a set you can see anyway.
    """
    meant = await PeopleNaming(db).settle_for(said, asked_by=user_id)
    known = await PeopleNaming(db).nicknames_for(
        owner_id=user_id, people=[one.candidate.target_id for one in meant.shortlist]
    )
    return WhoItCouldBeResponse(
        said=meant.said,
        reason=meant.reason,
        people=[
            PersonItCouldBe(
                user_id=one.candidate.target_id,
                display_name=one.candidate.display_name,
                full_name=one.candidate.label,
                known_as=known.get(one.candidate.target_id),
                confidence=round(one.confidence, 3),
            )
            for one in meant.shortlist
        ],
    )


@router.post(
    "",
    response_model=ContactSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Add someone by their email address",
)
async def add_contact(
    body: AddContactRequest, db: DbSession, user_id: CurrentUserId
) -> ContactSummary:
    target = await db.scalar(
        select(User).options(selectinload(User.profile)).where(User.email == body.email)
    )
    if target is None or not target.is_active:
        # Same message whether the address is unregistered or belongs to a
        # disabled account, so this cannot be used to probe who has an account.
        raise NotFoundError("No Tok-Tok account uses that email address.")

    if target.id == user_id:
        raise ValidationError("You are already yourself.")

    await db.execute(
        pg_insert(Contact)
        .values(
            id=new_id(),
            owner_id=user_id,
            contact_user_id=target.id,
            nickname=body.nickname,
            interaction_score=0.0,
        )
        # Adding someone twice is not an error; it is the same address book.
        .on_conflict_do_nothing(index_elements=["owner_id", "contact_user_id"])
    )
    await db.flush()

    contact = await db.scalar(
        select(Contact).where(Contact.owner_id == user_id, Contact.contact_user_id == target.id)
    )
    profile = target.profile
    return ContactSummary(
        user_id=target.id,
        display_name=profile.display_name if profile else "",
        avatar_url=profile.avatar_url if profile else None,
        full_name=profile.full_name if profile else "",
        nickname=contact.nickname if contact else body.nickname,
        aliases=list(contact.aliases or []) if contact else [],
        status_text=profile.status_text if profile else None,
        interaction_score=contact.interaction_score if contact else 0.0,
    )


class EditContactRequest(BaseModel):
    """What you call somebody, and what else you might say.

    Both optional and told apart by `exclude_unset` at the call site, so
    clearing a nickname and leaving it alone are different requests — the
    same distinction `UpdateObligationRequest` makes about deadlines, for the
    same reason.
    """

    model_config = ConfigDict(extra="forbid")

    nickname: Annotated[str, Field(max_length=120)] | None = None
    #: Capped at eight, which is generous for the job. Every alias is another
    #: surface the resolver compares against, and a list long enough to
    #: contain a common first name twice would make this person match
    #: *everything* — turning a tool for settling ambiguity into a source of
    #: it.
    aliases: Annotated[list[Annotated[str, Field(max_length=120)]], Field(max_length=8)] | None = (
        None
    )


# -- never record ----------------------------------------------------------
#
# Declared before the parameterised route below, which is the rule the
# routing-table test enforces repo-wide: a literal path registered after
# `/{contact_user_id}` is a literal path that parameterised route swallows.


class CallOptoutOut(BaseModel):
    id: str
    number: str
    #: What the person saw when they opted out — a name or the number again.
    #: Stored so this list renders without a contacts lookup on a different
    #: device years later.
    label: str | None


class CallOptoutListResponse(BaseModel):
    optouts: list[CallOptoutOut]


class AddCallOptoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: Annotated[str, Field(min_length=3, max_length=32)]
    label: Annotated[str, Field(max_length=120)] | None = None


@router.get(
    "/call-optouts",
    response_model=CallOptoutListResponse,
    summary="Numbers never to record",
)
async def list_call_optouts(db: DbSession, user_id: CurrentUserId) -> CallOptoutListResponse:
    """The whole list, because the decision it feeds is made on the phone.

    Whether to show the record prompt and whether to import the native
    recorder's file are both decided on the device at the moment of a call,
    when a round trip may not be affordable or possible — so the client
    caches this list and consults it locally, suffix-tolerant, via the same
    matching rule the server's `core/phone.py` defines.
    """
    rows = await db.scalars(
        select(CallRecordOptout)
        .where(CallRecordOptout.owner_id == user_id)
        .order_by(CallRecordOptout.created_at)
    )
    return CallOptoutListResponse(
        optouts=[CallOptoutOut(id=r.id, number=r.number, label=r.label) for r in rows]
    )


@router.post(
    "/call-optouts",
    response_model=CallOptoutOut,
    status_code=status.HTTP_201_CREATED,
    summary="Never record calls with this number",
)
async def add_call_optout(
    body: AddCallOptoutRequest, db: DbSession, user_id: CurrentUserId
) -> CallOptoutOut:
    """Upsert, not insert: opting out twice is emphasis, not an error.

    The label refreshes on conflict — the person may have been renamed in the
    phone book since — but the row and its id stay, so nothing referencing it
    dangles.
    """
    number = normalise_number(body.number)
    if not number:
        raise ValidationError("That is not a phone number.")

    statement = (
        pg_insert(CallRecordOptout)
        .values(
            id=new_id(),
            owner_id=user_id,
            number=number,
            label=(body.label or "").strip() or None,
        )
        .on_conflict_do_update(
            index_elements=[CallRecordOptout.owner_id, CallRecordOptout.number],
            set_={"label": (body.label or "").strip() or None},
        )
        .returning(CallRecordOptout.id, CallRecordOptout.number, CallRecordOptout.label)
    )
    row = (await db.execute(statement)).one()
    return CallOptoutOut(id=row.id, number=row.number, label=row.label)


@router.delete(
    "/call-optouts/{optout_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Allow recording this number again",
)
async def remove_call_optout(optout_id: str, db: DbSession, user_id: CurrentUserId) -> None:
    """Scoped to the owner in the query, not checked after the load.

    Fetch-then-compare is how one person deletes another's row during the
    window between the two; a WHERE clause has no window.
    """
    row = await db.scalar(
        select(CallRecordOptout).where(
            CallRecordOptout.id == optout_id,
            CallRecordOptout.owner_id == user_id,
        )
    )
    if row is None:
        raise NotFoundError("That number is not on your never-record list.")
    await db.delete(row)


@router.patch(
    "/{contact_user_id}",
    response_model=ContactSummary,
    summary="What you call them",
)
async def edit_contact(
    contact_user_id: str,
    body: EditContactRequest,
    db: DbSession,
    user_id: CurrentUserId,
) -> ContactSummary:
    """Set a nickname, or the other things you might say for this person.

    The only way to answer a genuine namesake. Two people called Hari with no
    surname on record are an unanswerable question every single time it is
    asked — the product can rank them, and ranking identical names is a coin
    toss — unless the person who knows them has written down what they call
    each one.

    So this is not a convenience. It is the mechanism, and until now there
    was no endpoint for it at all: `Contact.nickname` could be set when a
    contact was first added and never afterwards.

    Aliases are matched before honorifics are stripped, which is what makes
    "Hari anna" work as an answer. `core/resolver.py` normalises away "anna"
    when comparing two ordinary names — correctly, because it is a term of
    address — and that is exactly the distinguishing word here. An exact hit
    on a surface somebody wrote down wins outright; see `resolve`.
    """
    contact = await db.scalar(
        select(Contact).where(
            Contact.owner_id == user_id, Contact.contact_user_id == contact_user_id
        )
    )
    if contact is None:
        raise NotFoundError("They are not in your contacts.")

    fields = body.model_dump(exclude_unset=True)
    if "nickname" in fields:
        cleaned = (body.nickname or "").strip()
        contact.nickname = cleaned or None
    if "aliases" in fields:
        # Deduped, blanks dropped, order kept. Order is not meaningless: it
        # is the order the person typed them, which is the order they will
        # look for them in.
        contact.aliases = list(
            dict.fromkeys(alias.strip() for alias in (body.aliases or []) if alias.strip())
        )
    await db.flush()

    profile = await db.scalar(select(Profile).where(Profile.user_id == contact_user_id))
    return ContactSummary(
        user_id=contact_user_id,
        display_name=profile.display_name if profile else "",
        full_name=profile.full_name if profile else "",
        avatar_url=profile.avatar_url if profile else None,
        nickname=contact.nickname,
        aliases=list(contact.aliases or []),
        status_text=profile.status_text if profile else None,
        interaction_score=contact.interaction_score,
    )
