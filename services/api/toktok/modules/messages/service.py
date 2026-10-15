"""Messages.

Two properties this module has to guarantee, because everything above it
depends on them:

**Sequences are gapless and unique per conversation.** ``seq`` is what clients
sync against, so a duplicate or a hole means a client either sees a message
twice or silently misses one forever. Assignment is a single atomic UPDATE
that increments and returns under a row lock, not a read-then-write.

**Send is idempotent.** The client mints the message id before sending and
reuses it on every retry, so a reply that never arrived can be retried safely.
Sending an id that already exists returns the existing message rather than
creating a second one or raising.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core import languages
from toktok.core.errors import NotFoundError, PermissionDeniedError, ValidationError
from toktok.core.ids import is_valid_id, new_id
from toktok.core.permissions import can_delete_message, can_edit_message
from toktok.db.models import (
    Attachment,
    Contact,
    Conversation,
    ConversationMember,
    Message,
    MessageIntent,
    MessageTranslation,
    User,
    VoiceNote,
)
from toktok.logging import get_logger
from toktok.modules.conversations.service import ConversationService
from toktok.modules.media.service import MediaService
from toktok.modules.messages.schemas import (
    AssistMark,
    AttachmentRef,
    MessageOut,
    MessagePage,
    VoiceNoteInput,
    VoiceNoteOut,
)

log = get_logger(__name__)

#: The message types whose content is a file somebody uploaded.
#:
#: Listed rather than derived as "not text", which is how a location message
#: came to be required to have an attachment. A new type now has to say which
#: of the three kinds it is, and the default — neither text nor a file — is
#: the one that requires nothing.
CARRIES_A_FILE: frozenset[str] = frozenset({"image", "file", "voice"})

MAX_BODY_LENGTH = 8000
MAX_PAGE_SIZE = 200


class MessageService:
    def __init__(self, db: AsyncSession, media: MediaService | None = None) -> None:
        self.db = db
        self.conversations = ConversationService(db)
        # Optional so callers that only deal in text need not wire storage.
        self.media = media

    # -- sending ----------------------------------------------------------
    async def send(
        self,
        *,
        conversation_id: str,
        sender_id: str,
        message_id: str | None,
        body: str | None,
        message_type: str = "text",
        reply_to_id: str | None = None,
        attachments: list[AttachmentRef] | None = None,
        voice: VoiceNoteInput | None = None,
        routing_id: str | None = None,
        language: str | None = None,
        original_body: str | None = None,
        original_language: str | None = None,
    ) -> tuple[MessageOut, bool]:
        """Return the message and whether it was newly created."""
        await self.conversations.require_can_post(conversation_id, sender_id)

        message_id = message_id or new_id()
        if not is_valid_id(message_id):
            raise ValidationError("That message id is not valid.")

        # Idempotent retry: the same id means the same message.
        existing = await self.db.scalar(select(Message).where(Message.id == message_id))
        if existing is not None:
            if existing.conversation_id != conversation_id or existing.sender_id != sender_id:
                # A client reusing someone else's id, deliberately or by
                # accident, must not be able to overwrite or read their message.
                raise PermissionDeniedError("That message id is already in use.")
            return await self._to_out_full(existing), False

        attachments = attachments or []

        # Branched on what a type's content actually *is*, which is three
        # answers and not two.
        #
        # This used to be `text` against everything else, with everything else
        # required to have a file. That held for exactly as long as every
        # non-text message was a media message. A location message has no body
        # and no file — the coordinates are the content, and they live in the
        # share row — so sharing a location failed with "That message has no
        # file attached.", on the server, for every pin and every live share.
        #
        # The symptom on the phone was "Could not get location just now",
        # which is the client's message for a failed POST, and which sent the
        # entire investigation at permissions, precise location and the
        # foreground service. None of those were involved.
        if message_type == "text":
            cleaned = (body or "").strip()
            if not cleaned:
                raise ValidationError("A message cannot be empty.")
            if len(cleaned) > MAX_BODY_LENGTH:
                raise ValidationError(f"Messages are limited to {MAX_BODY_LENGTH:,} characters.")
            body = cleaned
        elif message_type in CARRIES_A_FILE:
            # A media message with nothing attached is a message with nothing
            # in it — a caption alone does not make it a picture.
            if not attachments:
                raise ValidationError("That message has no file attached.")
            if self.media is None:  # pragma: no cover - wiring error
                raise ValidationError("Attachments are not available here.")
            # Captions are optional, but still bounded.
            body = (body or "").strip() or None
            if body is not None and len(body) > MAX_BODY_LENGTH:
                raise ValidationError(f"Captions are limited to {MAX_BODY_LENGTH:,} characters.")
        else:
            # A type whose content is a row somewhere else: `location` now,
            # and `system`, whose body is built from `meta` by the client.
            # Nothing to validate and nothing to require — but any body that
            # did arrive is still bounded, because the column is.
            body = (body or "").strip() or None
            if body is not None and len(body) > MAX_BODY_LENGTH:
                raise ValidationError(f"Messages are limited to {MAX_BODY_LENGTH:,} characters.")

        if message_type == "voice" and voice is None:
            raise ValidationError("A voice message needs its duration.")

        if reply_to_id is not None:
            parent = await self.db.scalar(
                select(Message.id).where(
                    Message.id == reply_to_id, Message.conversation_id == conversation_id
                )
            )
            if parent is None:
                raise ValidationError("You can only reply to a message in this conversation.")

        # The language this is written in, so every other reader can be shown
        # it in theirs. A caller that knows better says so — voice routing
        # passes what the recogniser heard, which beats any setting, because
        # somebody reading Tok-Tok in English may still say a sentence in
        # Telugu. Otherwise the sender's own preference stands in, which is
        # the best available claim and the one the product decided drives
        # this.
        #
        # One PK lookup, and only when nobody told us. Cheaper than the
        # alternative it buys: knowing the languages match means a reader in
        # the same language is served the original and no model is called.
        declared = languages.normalise(language) if language else None
        if declared is None:
            declared = await self.db.scalar(
                select(User.preferred_language).where(User.id == sender_id)
            )
            declared = languages.normalise(declared) if declared else None

        seq = await self._next_seq(conversation_id)
        now = dt.datetime.now(dt.UTC)

        message = Message(
            id=message_id,
            conversation_id=conversation_id,
            sender_id=sender_id,
            seq=seq,
            type=message_type,
            body=body,
            reply_to_id=reply_to_id,
            language=declared,
            # What was actually said, when `body` is a rendering of it. Only
            # a spoken message has one; a typed message's own words are in
            # `body` already.
            original_body=(original_body or "").strip() or None,
            original_language=(
                languages.normalise(original_language) if original_language else None
            ),
            # Set when the AI router delivered this rather than the user
            # typing it. Undo needs to find exactly these messages, and the
            # audit trail needs to point at them.
            routing_id=routing_id,
        )
        self.db.add(message)
        await self.db.flush()

        # Attach only after the message exists, and only after storage has
        # confirmed what is actually there. A failure here rolls the whole
        # send back rather than leaving a message pointing at nothing.
        if attachments and self.media is not None:
            for ref in attachments:
                await self.media.attach(
                    message=message,
                    user_id=sender_id,
                    storage_key=ref.storage_key,
                    original_filename=ref.original_filename,
                )

        if voice is not None:
            self.db.add(
                VoiceNote(
                    message_id=message.id,
                    duration_ms=voice.duration_ms,
                    waveform_peaks=list(voice.waveform_peaks),
                )
            )

        await self.db.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(last_message_at=now)
        )

        # The sender has by definition read their own message.
        await self.conversations.mark_read(conversation_id, sender_id, seq)
        await self._bump_interaction(conversation_id, sender_id)

        await self.db.flush()
        await self.db.refresh(message)

        log.info("messages.sent", conversation_id=conversation_id, seq=seq, type=message_type)
        return await self._to_out_full(message), True

    async def _next_seq(self, conversation_id: str) -> int:
        """Atomically claim the next sequence number.

        One statement: the UPDATE takes a row lock on the conversation, so two
        concurrent senders serialise here and can never be handed the same
        number. A SELECT followed by an UPDATE would hand both of them the
        same value under load, and the unique constraint would turn a routine
        send into an error.
        """
        seq = await self.db.scalar(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(last_seq=Conversation.last_seq + 1)
            .returning(Conversation.last_seq)
        )
        if seq is None:  # pragma: no cover - membership implies existence
            raise NotFoundError("That conversation does not exist.")
        return int(seq)

    async def _bump_interaction(self, conversation_id: str, sender_id: str) -> None:
        """Nudge the contact prior P5's resolver reads.

        Sending to someone is the strongest available signal that you talk to
        them, which is exactly what the recipient resolver needs when a spoken
        name is ambiguous.
        """
        recipients = (
            select(ConversationMember.user_id)
            .where(
                ConversationMember.conversation_id == conversation_id,
                ConversationMember.user_id != sender_id,
            )
            .scalar_subquery()
        )

        await self.db.execute(
            update(Contact)
            .where(
                Contact.owner_id == sender_id,
                Contact.contact_user_id.in_(recipients),
            )
            .values(
                interaction_score=Contact.interaction_score + 1.0,
                last_interaction_at=dt.datetime.now(dt.UTC),
            )
        )

    # -- reading ----------------------------------------------------------
    async def history(
        self,
        *,
        conversation_id: str,
        user_id: str,
        after_seq: int | None = None,
        before_seq: int | None = None,
        limit: int = 50,
    ) -> MessagePage:
        """Two directions from one endpoint.

        ``after_seq`` is the reconnect path: give me everything I missed, in
        order, oldest first. ``before_seq`` is the scrollback path: give me the
        page above what I am looking at, newest first internally but returned
        oldest-first so the client never has to reverse anything.
        """
        await self.conversations.require_member(conversation_id, user_id)
        limit = max(1, min(limit, MAX_PAGE_SIZE))

        stmt = select(Message).where(Message.conversation_id == conversation_id)

        if after_seq is not None:
            stmt = stmt.where(Message.seq > after_seq).order_by(Message.seq.asc())
        elif before_seq is not None:
            stmt = stmt.where(Message.seq < before_seq).order_by(Message.seq.desc())
        else:
            stmt = stmt.order_by(Message.seq.desc())

        # One extra row tells us whether another page exists without a count.
        rows = list(await self.db.scalars(stmt.limit(limit + 1)))
        has_more = len(rows) > limit
        rows = rows[:limit]

        if after_seq is None:
            rows.reverse()

        conversation = await self.db.scalar(
            select(Conversation).where(Conversation.id == conversation_id)
        )
        messages = await self._to_out_many(rows)
        # The reader's own rendering, from cache. Never a model call: a thread
        # opening must not wait on a translation provider.
        await self._render_for(messages, user_id=user_id)
        return MessagePage(
            messages=messages,
            has_more=has_more,
            conversation_last_seq=conversation.last_seq if conversation else 0,
        )

    # -- editing ----------------------------------------------------------
    async def edit(self, *, message_id: str, user_id: str, body: str) -> MessageOut:
        message = await self._load_visible(message_id, user_id)

        if not can_edit_message(actor_id=user_id, author_id=message.sender_id or ""):
            raise PermissionDeniedError("You can only edit your own messages.")
        if message.deleted_at is not None:
            raise ValidationError("That message was deleted.")
        if message.type != "text":
            raise ValidationError("Only text messages can be edited.")

        cleaned = body.strip()
        if not cleaned:
            raise ValidationError("A message cannot be empty.")
        if len(cleaned) > MAX_BODY_LENGTH:
            raise ValidationError(f"Messages are limited to {MAX_BODY_LENGTH:,} characters.")

        message.body = cleaned
        message.edited_at = dt.datetime.now(dt.UTC)
        await self.db.flush()
        return await self._to_out_full(message)

    async def delete(self, *, message_id: str, user_id: str) -> MessageOut:
        message = await self._load_visible(message_id, user_id)
        role = await self.conversations.role_in(message.conversation_id, user_id)

        if not can_delete_message(actor_id=user_id, author_id=message.sender_id or "", role=role):
            raise PermissionDeniedError("You cannot delete that message.")

        # Soft delete: the sequence number has to stay, or every client's sync
        # position develops a hole.
        message.deleted_at = dt.datetime.now(dt.UTC)
        message.body = None
        # The file goes too: deleting a message must not leave the picture
        # reachable to anyone still holding a download link.
        await self._purge_attachments(message.id)
        await self.db.flush()
        return await self._to_out_full(message)

    async def _load_visible(self, message_id: str, user_id: str) -> Message:
        message = await self.db.scalar(select(Message).where(Message.id == message_id))
        if message is None:
            raise NotFoundError("That message does not exist.")
        # Membership check before anything else is revealed about it.
        await self.conversations.require_member(message.conversation_id, user_id)
        return message

    async def _purge_attachments(self, message_id: str) -> None:
        rows = list(
            await self.db.scalars(select(Attachment).where(Attachment.message_id == message_id))
        )
        for attachment in rows:
            if self.media is not None:
                # The original *and* anything derived from it. The thumbnail
                # is written later by the worker, under its own key in
                # `meta`, so deleting only `storage_key` left one behind for
                # every image ever deleted — invisible, because nothing
                # points at it once the row is gone, and billable forever.
                for key in self._stored_keys(attachment):
                    await self.media.storage.delete_object(storage_key=key)
            await self.db.delete(attachment)

    @staticmethod
    def _stored_keys(attachment: Attachment) -> list[str]:
        """Every object in storage that belongs to this attachment."""
        keys = [attachment.storage_key]
        derived = (attachment.meta or {}).get("thumbnail_key")
        # Guarded rather than assumed: `meta` is JSON a worker wrote, and a
        # thumbnail only exists for images it managed to decode.
        if isinstance(derived, str) and derived and derived != attachment.storage_key:
            keys.append(derived)
        return keys

    async def _render_for(self, out: list[MessageOut], *, user_id: str) -> None:
        """Fill in each message's rendering in this reader's language.

        One query for the whole page rather than one per message, and read
        from the cache only — nothing here calls a model. A translation that
        has not been made yet leaves `translated_body` null and the client
        shows the original, which is the right behaviour for the second after
        a message arrives and the only acceptable behaviour for a history
        load: a thread must not wait on a translation provider to draw.

        Messages already in the reader's language are skipped before the
        query. That is what `messages.language` bought — without a declared
        source there is no way to know, and the reader's own words would come
        back to them through a model.
        """
        if not out:
            return
        reader = languages.normalise(
            await self.db.scalar(select(User.preferred_language).where(User.id == user_id))
        )
        # Somebody reading in the language the message was *spoken* in gets
        # the words that were actually said, not a translation of the English
        # rendering of them. One hop fewer and a better answer: a round trip
        # back to Telugu would reconstruct a sentence we are still holding.
        for message in out:
            if message.original_body and languages.same_language(message.original_language, reader):
                message.translated_body = message.original_body

        wanted = [
            message.id
            for message in out
            if message.body
            and message.language
            and not message.translated_body
            and not languages.same_language(message.language, reader)
        ]
        if not wanted:
            return

        rows = await self.db.execute(
            select(MessageTranslation.message_id, MessageTranslation.text).where(
                MessageTranslation.message_id.in_(wanted),
                MessageTranslation.language == reader,
            )
        )
        rendered: dict[str, str] = {str(message_id): str(text) for message_id, text in rows.all()}
        for message in out:
            # `or` rather than assignment: the loop above may already have
            # served the spoken original to a reader of that language, and a
            # cached translation must not overwrite the real words.
            message.translated_body = message.translated_body or rendered.get(message.id)

    async def _to_out_many(self, messages: list[Message]) -> list[MessageOut]:
        """A page of messages, with everything attached, in four queries.

        `_to_out_full` is right for one message and wrong for forty: it asks
        for that message's attachments, its commitment mark and its voice
        note individually, so a page cost two queries per message plus the
        page itself. Measured against a real schema, a forty-message page
        issued **84 queries** — and every one of them is a round trip, which
        is the part that hurts on a database that is not on the same machine.

        Four instead, whatever the page size: one for the rows, one for the
        attachments, one for the marks, one for the voice notes. The work was
        never expensive — each lookup is a single indexed row — it was simply
        asked for one message at a time.
        """
        out = [self._to_out(message) for message in messages]
        if not out:
            return out

        ids = [message.id for message in messages]
        by_id = {item.id: item for item in out}

        attachments = list(
            await self.db.scalars(
                select(Attachment)
                .where(Attachment.message_id.in_(ids))
                .order_by(Attachment.created_at.asc())
            )
        )
        if attachments and self.media is not None:
            for attachment in attachments:
                item = by_id.get(attachment.message_id)
                if item is not None:
                    item.attachments.append(await self.media.to_out(attachment))

        # `kind = 'none'` is the common case and carries no mark, so this
        # filter keeps the result to the few messages that have one rather
        # than fetching a row per message to discard most of them.
        for intent in await self.db.scalars(
            select(MessageIntent).where(
                MessageIntent.message_id.in_(ids), MessageIntent.kind != "none"
            )
        ):
            item = by_id.get(intent.message_id)
            if item is not None:
                item.assist = AssistMark(
                    kind=cast(Any, intent.kind),
                    summary=str((intent.payload or {}).get("summary") or ""),
                )

        voice_ids = [m.id for m in messages if m.type == "voice"]
        if voice_ids:
            for note in await self.db.scalars(
                select(VoiceNote).where(VoiceNote.message_id.in_(voice_ids))
            ):
                item = by_id.get(note.message_id)
                if item is not None:
                    item.voice = VoiceNoteOut(
                        duration_ms=note.duration_ms,
                        waveform_peaks=list(note.waveform_peaks),
                        transcript=note.transcript,
                        language=note.language,
                    )

        return out

    async def _to_out_full(self, message: Message) -> MessageOut:
        """Message plus whatever is attached to it."""
        out = self._to_out(message)

        attachment_rows = list(
            await self.db.scalars(
                select(Attachment)
                .where(Attachment.message_id == message.id)
                .order_by(Attachment.created_at.asc())
            )
        )
        if attachment_rows and self.media is not None:
            out.attachments = [await self.media.to_out(a) for a in attachment_rows]

        # Only when something was found. `kind = 'none'` is the common
        # case and carries no mark, so the filter keeps this to the few
        # messages that actually have one.
        intent = await self.db.scalar(
            select(MessageIntent).where(
                MessageIntent.message_id == message.id,
                MessageIntent.kind != "none",
            )
        )
        if intent is not None:
            out.assist = AssistMark(
                kind=cast(Any, intent.kind),
                summary=str((intent.payload or {}).get("summary") or ""),
            )

        if message.type == "voice":
            note = await self.db.scalar(select(VoiceNote).where(VoiceNote.message_id == message.id))
            if note is not None:
                out.voice = VoiceNoteOut(
                    duration_ms=note.duration_ms,
                    waveform_peaks=list(note.waveform_peaks),
                    transcript=note.transcript,
                    language=note.language,
                )
        return out

    @staticmethod
    def _to_out(message: Message) -> MessageOut:
        return MessageOut(
            category=message.category,
            id=message.id,
            conversation_id=message.conversation_id,
            sender_id=message.sender_id,
            seq=message.seq,
            type=message.type,
            body=message.body,
            reply_to_id=message.reply_to_id,
            language=message.language,
            original_body=message.original_body,
            original_language=message.original_language,
            created_at=message.created_at,
            edited_at=message.edited_at,
            deleted_at=message.deleted_at,
            meta=message.meta or {},
        )
