"""Rendering a message for everyone who will read it.

The product's rule is that the speaker's own words are the record and each
reader sees the message in the language they chose. Doing that at read time
would mean a thread opening waits on a translation provider, which is the
one thing a thread must never do — so it happens here, once, as soon as the
message exists, and the result lands in the same ``message_translations``
cache the on-demand path already fills.

Three things follow from that ordering and are worth stating.

**One call per distinct language, not per recipient.** A group of nine
people reading in two languages costs two translations. The cache is keyed
by message and language, which is exactly the shape of that saving.

**Nobody waits for it.** `translated_body` is allowed to be null, the
clients show the original when it is, and ``message:translated`` fills it in
when the work finishes. A message is readable the instant it arrives and
becomes readable *in your language* a second later, which is the right way
round — the alternative is a thread that shows nothing until a model answers.

**A message already in the reader's language is skipped before any call.**
That is what declaring ``messages.language`` bought. Without it there is no
way to tell "the same language" from "I do not know", and a reader would
have their own words handed back to them through a model.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from toktok.config import get_settings
from toktok.core import languages
from toktok.core.announcements import obviously_chit_chat
from toktok.db.models import ConversationMember, Message, User
from toktok.db.session import session_scope
from toktok.logging import get_logger
from toktok.modules.speech.service import SpeechService
from toktok.providers.registry import get_storage_provider, get_translation_provider
from toktok.realtime.events import MessageTranslatedPayload, ServerEvent
from toktok_worker import emit

log = get_logger(__name__)


async def translate_message(ctx: dict[str, Any], message_id: str) -> dict[str, Any]:
    """Translate a message into every language its readers chose.

    Never raises for a translation failure. A message that could not be
    rendered is shown in the original, which is the degradation the clients
    are already built for; refusing to finish the job would leave the rest of
    the languages unrendered too.
    """
    async with session_scope() as db:
        message = await db.scalar(select(Message).where(Message.id == message_id))
        if message is None or message.deleted_at is not None:
            return {"skipped": "gone"}
        if message.type == "system":
            # "Uday joined the group" is a structured event, rendered by each
            # client in the reader's own language already. Translating the
            # English the server never sent would be translating nothing.
            return {"skipped": "system"}
        if not (message.body or "").strip():
            return {"skipped": "no text"}
        if obviously_chit_chat(message.body or ""):
            # The same gate the classifier uses, and it was missing here.
            # "ok", "thanks", "done" were being sent to a translation model
            # once per reader language — the most expensive possible way to
            # render a word that is already understood in every language this
            # product supports, and on the commonest message in any chat.
            #
            # Deliberately the same function rather than a looser one. A gate
            # that skipped more here than there would mean a message labelled
            # `meeting` in the thread and left untranslated beneath the
            # label, which is a stranger failure than either.
            return {"skipped": "chit-chat"}
        if not message.language:
            # Nobody declared a source. Translating is still possible — the
            # provider would detect it — but then "already in your language"
            # is undetectable and every reader pays for a model call to be
            # handed back what they wrote. The on-demand endpoint remains for
            # these, which are the rows written before the column existed.
            return {"skipped": "no declared language"}

        source = languages.normalise(message.language)

        # Everybody who will read this, except the person who wrote it: their
        # copy is the original by definition.
        readers = list(
            await db.scalars(
                select(User.preferred_language)
                .join(ConversationMember, ConversationMember.user_id == User.id)
                .where(
                    ConversationMember.conversation_id == message.conversation_id,
                    User.id != message.sender_id,
                )
            )
        )
        # The language it was spoken in needs no translation either: the
        # real words are on the row, and `_render_for` serves them directly.
        # Translating English back into Telugu to reconstruct a sentence we
        # are already holding is a model call for a worse answer.
        held = {source}
        if message.original_language:
            held.add(languages.normalise(message.original_language))

        wanted = sorted(
            {
                languages.normalise(reader)
                for reader in readers
                if languages.normalise(reader) not in held
            }
        )
        if not wanted:
            return {"skipped": "everyone reads the source language", "source": source}

        service = SpeechService(
            db,
            get_settings(),
            get_translation_provider(),
            get_storage_provider(),
        )
        done: list[str] = []
        for target in wanted:
            try:
                # The on-demand path, reused whole: it checks the cache, calls
                # the provider, writes the row and handles two readers racing
                # for the same language. Asking it as the sender is correct —
                # they can read their own message, and the translation it
                # caches is not per-reader.
                result = await service.translate(
                    message_id=message.id,
                    user_id=message.sender_id or "",
                    target_language=target,
                )
            except Exception as exc:
                log.warning(
                    "translate.failed",
                    message_id=message.id,
                    target=target,
                    error=type(exc).__name__,
                )
                continue
            done.append(target)

            # To the conversation, not to one reader. Everyone in a group who
            # chose this language wants the same rendering, and a client
            # ignores a language that is not theirs.
            await emit.to_conversation(
                ServerEvent.MESSAGE_TRANSLATED.value,
                MessageTranslatedPayload(
                    id=message.id,
                    conversation_id=message.conversation_id,
                    language=target,
                    text=result.text,
                ).model_dump(mode="json"),
                conversation_id=message.conversation_id,
            )

    log.info(
        "translate.message",
        message_id=message_id,
        source=source,
        languages=done,
        requested=len(wanted),
    )
    return {"source": source, "translated": done}
