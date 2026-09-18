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

from fastapi import APIRouter, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import selectinload

from toktok.api.deps import CurrentUserId, DbSession
from toktok.core.errors import NotFoundError, ValidationError
from toktok.core.ids import new_id
from toktok.db.models import Contact, Profile, User

router = APIRouter(prefix="/contacts", tags=["contacts"])


class ContactSummary(BaseModel):
    user_id: str
    display_name: str
    avatar_url: str | None
    nickname: str | None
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
                nickname=contact.nickname,
                status_text=profile.status_text,
                interaction_score=contact.interaction_score,
            )
            for contact, profile in rows
        ]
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
        nickname=contact.nickname if contact else body.nickname,
        status_text=profile.status_text if profile else None,
        interaction_score=contact.interaction_score if contact else 0.0,
    )
