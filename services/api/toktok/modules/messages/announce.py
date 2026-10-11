"""Classifying a message, and deciding whose phone should say so.

Sits between `core.announcements`, which holds the rules, and the worker
task, which holds the plumbing. Everything here needs a database or a model
and so cannot live in `core`; everything here is also the part that must not
slow a message down.

## Why this is in the worker and not the send path

A message is committed, emitted over the socket, and *then* this runs. The
person who sent it never waits for a model, and the person receiving it sees
it in the thread at socket speed whatever happens here. If the classifier is
slow, the label appears late. If it fails, there is no label and no
announcement, and the ordinary notification goes out exactly as it did
before this feature existed.

That ordering is the requirement — "never blocks delivery" — and it is
enforced by where the code is called from rather than by anything in it.

## Two gates before the model

`classifiable` drops what has no words to read — system notices, empty
bodies, attachments with no caption. `obviously_chit_chat` drops what has
words that cannot matter: "ok", "thanks", a thumbs up. Between them most
of a busy thread never reaches Gemini, which is the difference between a
cost that scales with messages and one that scales with *interesting*
messages.

Both are timid on purpose. A message wrongly let through costs one short
call; a message wrongly skipped is never classified, never labelled and
never announced, and because the row caches the outcome nothing ever
reconsiders it.

## Why the row is the cache

`messages.category` is written once and read from then on. A retried job, a
redelivery, a second reader all find the column set and make no call. There
is no separate cache to expire, nothing to invalidate, and the label a
message carries in the thread is by construction the same one the
announcement used.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core.announcements import (
    CLASSIFY_SCHEMA,
    CLASSIFY_SYSTEM,
    addressed_in_group,
    announces,
    normalise_category,
    obviously_chit_chat,
)
from toktok.db.models import Conversation, ConversationMember, Message, Profile, User
from toktok.logging import get_logger
from toktok.providers.interfaces import LlmProvider

log = get_logger(__name__)

#: How much of a message the classifier is shown.
#:
#: A category is decided by the first sentence or two in nearly every case,
#: and a pasted wall of text costs tokens to reach the same answer. Cutting
#: is also the privacy-shaped choice: less of somebody's message leaves this
#: server than would otherwise.
MAX_CHARS = 600

#: Members listed to the model when deciding who was addressed.
#:
#: A cap, because the list goes in the prompt and a hundred-person group
#: would cost more in names than in message. Beyond this the message is
#: classified but addressed-to nobody, which means a group that large
#: announces only on a direct mention the model can still see in the text.
MAX_MEMBERS = 40


def classifiable(message: Message) -> bool:
    """Whether this message is worth a model call at all.

    Three exclusions, each of which would otherwise pay for an answer that
    cannot be used.

    A system notice — "Uday joined the group" — has a category in no useful
    sense. An attachment with no caption has no words to classify; the file
    may be a work document, but that is what the document pipeline is for.
    And an empty body is nothing.
    """
    if message.deleted_at is not None:
        return False
    if message.type != "text":
        return False
    return bool((message.body or "").strip())


async def classify(
    db: AsyncSession, llm: LlmProvider, message: Message
) -> tuple[str | None, list[str]]:
    """What this message is about, and who it was aimed at.

    Returns `(category, addressed_names)`. The category is written to the
    row as a side effect, which is what makes the second call free.

    `addressed_names` is *not* stored. It is only meaningful alongside the
    membership as it was at that moment, it is used once, and keeping it
    would be keeping a model's guess about who somebody meant — which is a
    different and more uncomfortable thing to have in a database than a
    one-word label.

    Never raises. A failed classification returns `(None, [])`, which every
    caller reads as "no announcement, ordinary notification" — the exact
    behaviour this feature replaced.
    """
    if not classifiable(message):
        return None, []

    if message.category is not None:
        # Already decided. The row is the cache, so a retried job pays
        # nothing — and returns no addressees, which matters: a retry
        # should not re-announce. The caller treats a cached category as
        # "label this, do not interrupt anybody again".
        return message.category, []

    if obviously_chit_chat(message.body or ""):
        # "ok", "thanks 🙏", "ठीक है". Decided without a model, and stored
        # so the decision is as permanent as any other — a retry finds the
        # category set and does not reconsider.
        #
        # `personal` rather than `other` because that is what it is. Both
        # are silent and neither is labelled, so nothing on screen changes;
        # the difference is that the stored answer is true, which matters
        # the day somebody wants to count how much of a thread was chat.
        message.category = "personal"
        await db.flush()
        log.info("announce.skipped_cheaply", message_id=message.id)
        return "personal", []

    names = await _member_names(db, message)
    prompt = _prompt(message, names)
    try:
        result = await llm.extract(
            system=CLASSIFY_SYSTEM,
            prompt=prompt,
            schema=CLASSIFY_SCHEMA,
            max_tokens=120,
        )
    except Exception as exc:
        # Logged at info, not warning. A classifier that cannot reach its
        # model is a feature that is quietly off, not an incident: the
        # message was delivered, and the notification goes out plain.
        log.info("announce.classify_failed", error=type(exc).__name__)
        return None, []

    category = normalise_category(result.data.get("category"))
    addressed = [str(name) for name in (result.data.get("addressed") or [])]

    message.category = category
    await db.flush()

    log.info(
        "announce.classified",
        message_id=message.id,
        category=category,
        addressed=len(addressed),
    )
    return category, addressed


async def recipients(
    db: AsyncSession,
    *,
    message: Message,
    candidates: list[str],
    category: str,
    addressed: list[str],
) -> dict[str, tuple[str | None, str | None]]:
    """Who gets an announcement, and the name and language to make it with.

    Maps user id to `(display_name, preferred_language)` for the people who
    should be interrupted. Everyone else falls back to the ordinary
    notification the caller was going to send anyway.

    Two filters, and the group one is the reason this is not a one-liner.

    **The group filter.** In a direct conversation the message is for the
    other person by definition. In a group it is for whoever it names — the
    model's `addressed` list, resolved against the real membership — and for
    nobody otherwise. Announcing a group message to all nine members turns
    one message into nine interruptions, and the message was usually meant
    for one of them.

    **The personal filter.** Each remaining candidate's own switch and
    category list, read from their row. A setting that is only honoured in
    the UI is not a setting.
    """
    if not candidates:
        return {}

    conversation = await db.scalar(
        select(Conversation).where(Conversation.id == message.conversation_id)
    )
    is_group = conversation is not None and conversation.type != "direct"

    if is_group:
        member_names = await _member_names(db, message)
        aimed_at = addressed_in_group(
            addressed=addressed,
            member_names=member_names,
            exclude=message.sender_id,
        )
        # Nobody named means nobody announced. Deliberately not "everybody":
        # a group message addressed to the room is the common case, and the
        # common case should be quiet.
        candidates = [user_id for user_id in candidates if user_id in aimed_at]
        if not candidates:
            return {}

    rows = (
        await db.execute(
            select(
                User.id,
                User.announce_enabled,
                User.announce_categories,
                User.preferred_language,
                Profile.display_name,
            )
            .join(Profile, Profile.user_id == User.id, isouter=True)
            .where(User.id.in_(candidates))
        )
    ).all()

    chosen_by_user: dict[str, tuple[str | None, str | None]] = {}
    for user_id, enabled, categories, language, display_name in rows:
        chosen = None if categories is None else {str(item) for item in categories}
        if announces(category, enabled=bool(enabled), chosen=chosen):
            chosen_by_user[user_id] = (display_name, language)
    return chosen_by_user


async def _member_names(db: AsyncSession, message: Message) -> dict[str, str]:
    """Display names of everyone in the conversation, by user id."""
    rows = (
        await db.execute(
            select(ConversationMember.user_id, Profile.display_name)
            .join(Profile, Profile.user_id == ConversationMember.user_id, isouter=True)
            .where(ConversationMember.conversation_id == message.conversation_id)
            .limit(MAX_MEMBERS)
        )
    ).all()
    return {user_id: name for user_id, name in rows if name}


def _prompt(message: Message, member_names: dict[str, str]) -> str:
    """The message, and who is in the room to be addressed.

    The names are included even for a direct conversation. It costs two
    words and it means "Uday, can you approve this?" in a one-to-one chat
    resolves the same way it does in a group, rather than the model being
    asked to guess who Uday is from nothing.
    """
    body = (message.body or "").strip()[:MAX_CHARS]
    people = ", ".join(sorted(member_names.values()))
    if people:
        return f"Members: {people}\n\nMessage: {body}"
    return f"Message: {body}"
