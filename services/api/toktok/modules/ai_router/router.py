"""AI router module — the flagship.

A transcript comes in; a message addressed to the people the speaker named
goes out. Between those two things sits the only rule that matters here:
**nothing is delivered to someone the speaker did not clearly name.**

Delivery happens in one place, ``_deliver``, whether it was auto-sent or
confirmed by a tap — so the two paths cannot drift into treating recipients
differently.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy import select

from toktok.api.deps import CurrentUserId, DbSession, SettingsDep, SioDep
from toktok.api.rate_limit import route_rate_limit, transcribe_rate_limit
from toktok.core import languages
from toktok.core.errors import ValidationError
from toktok.db.models import AiRouting, Conversation, Message
from toktok.jobs import after_message_sent
from toktok.modules.ai_router.schemas import (
    ConfirmRoutingRequest,
    RouteTranscriptRequest,
    RoutingDelivery,
    RoutingOut,
    TranscriptOut,
)
from toktok.modules.ai_router.service import (
    MAX_UTTERANCE_BYTES,
    UNDO_WINDOW_SECONDS,
    VoiceRoutingService,
)
from toktok.modules.conversations.service import ConversationService
from toktok.modules.media.service import MediaService
from toktok.modules.messages.service import MessageService
from toktok.providers.interfaces import LlmProvider, StorageProvider
from toktok.providers.registry import (
    get_asr_provider,
    get_llm_provider,
    get_storage_provider,
)
from toktok.realtime.broadcast import (
    broadcast_conversation_created,
    broadcast_message_new,
    broadcast_message_updated,
)

router = APIRouter(prefix="/ai", tags=["ai-router"])

LlmDep = Annotated[LlmProvider, Depends(get_llm_provider)]
StorageDep = Annotated[StorageProvider, Depends(get_storage_provider)]


def _service(db: DbSession, settings: SettingsDep, llm: LlmDep) -> VoiceRoutingService:
    return VoiceRoutingService(db, settings, llm)


ServiceDep = Annotated[VoiceRoutingService, Depends(_service)]


async def _deliver(
    *,
    db: DbSession,
    settings: SettingsDep,
    storage: StorageDep,
    sio: SioDep,
    routing: AiRouting,
    user_id: str,
    body: str,
    original_body: str | None,
    target_ids: list[str],
    auto_sent: bool,
) -> RoutingDelivery:
    """Send one message to each resolved recipient.

    A target is either a person — in which case the direct conversation with
    them is opened, creating it if this is the first time — or a group, which
    is already a conversation.
    """
    if not body.strip():
        raise ValidationError("There is no message to send.")

    conversations = ConversationService(db)
    messages = MessageService(db, MediaService(db, settings, storage))

    message_ids: list[str] = []
    conversation_ids: list[str] = []

    for target_id in target_ids:
        group = await db.scalar(
            select(Conversation).where(Conversation.id == target_id, Conversation.type == "group")
        )
        if group is not None:
            conversation_id = group.id
        else:
            conversation, created = await conversations.open_direct(user_id, target_id)
            conversation_id = conversation.id
            if created:
                await broadcast_conversation_created(
                    sio,
                    conversation_id=conversation_id,
                    created_by=user_id,
                    member_ids=[m.user_id for m in conversation.members],
                )

        message, _ = await messages.send(
            conversation_id=conversation_id,
            sender_id=user_id,
            message_id=None,
            body=body,
            routing_id=routing.id,
            # The body is English, canonically, so `language` says so. The
            # recogniser's answer describes `original_body` instead — which is
            # what lets a Telugu reader be shown the words that were really
            # spoken rather than a round trip back through English.
            language=None if original_body else routing.language,
            original_body=original_body,
            original_language=routing.language if original_body else None,
        )
        await broadcast_message_new(sio, message)
        # The line this path never had. Without it a spoken message reached
        # the thread and nothing else: no category, no label, no push, no
        # announcement, no commitment reading.
        await after_message_sent(message.id)

        message_ids.append(message.id)
        conversation_ids.append(conversation_id)

    return RoutingDelivery(
        routing_id=routing.id,
        message_ids=message_ids,
        conversation_ids=conversation_ids,
        auto_sent=auto_sent,
        undo_seconds=UNDO_WINDOW_SECONDS if auto_sent else 0,
    )


@router.post(
    "/transcribe",
    response_model=TranscriptOut,
    status_code=status.HTTP_200_OK,
    summary="Turn a recorded utterance into words",
    dependencies=[Depends(transcribe_rate_limit)],
)
async def transcribe(
    service: ServiceDep,
    user_id: CurrentUserId,
    audio: Annotated[UploadFile, File(description="The recorded utterance.")],
    language: Annotated[str | None, Form()] = None,
) -> TranscriptOut:
    """The first stage of the pipeline.

    Kept separate from ``/route`` rather than folded into one call, because
    the speaker gets to see and correct the words before anything is
    resolved — a misheard name should be fixable before it becomes a
    delivery rather than after.

    What comes back is English, whatever was spoken. The engine is chosen per
    language, because whichever adapter hears Telugu best is not necessarily
    the one that hears Hindi best.

    ``language`` here is the speaker's *app* language, used only to pick an
    adapter. It is not asserted to the engine: someone whose app is in English
    may still say a sentence in Telugu, and that is the case this product
    exists for.
    """
    # Bounded read. Trusting a client-declared length would let one request
    # pull an arbitrary amount of audio into memory.
    raw = await audio.read(MAX_UTTERANCE_BYTES + 1)
    asr = get_asr_provider(language)
    result = await service.transcribe(
        user_id=user_id,
        audio=raw,
        mime_type=audio.content_type or "",
        asr=asr,
        language=language,
    )
    return TranscriptOut(
        # English. `Transcript.text` is the English rendering by contract, so
        # there is no regional-language field to forget to strip here.
        text=result.text,
        language=result.language,
        language_name=languages.get(result.language).name,
        confidence=result.confidence,
        duration_ms=result.duration_ms,
        provider=asr.name,
        # Said plainly so the interface can ask for typed words rather than
        # presenting a placeholder as though it were heard speech.
        stub=asr.name == "stub",
    )


@router.post(
    "/route",
    dependencies=[Depends(route_rate_limit)],
    response_model=RoutingOut,
    status_code=status.HTTP_201_CREATED,
    summary="Work out who a spoken message is for",
)
async def route_transcript(
    body: RouteTranscriptRequest, service: ServiceDep, user_id: CurrentUserId
) -> RoutingOut:
    outcome = await service.route(
        user_id=user_id,
        transcript=body.transcript,
        language=body.language,
        source_attachment_id=body.source_attachment_id,
    )
    return service.to_out(outcome)


@router.post(
    "/routings/{routing_id}/send",
    response_model=RoutingDelivery,
    summary="Send a routing the resolver was already sure about",
)
async def send_routing(
    routing_id: str,
    service: ServiceDep,
    db: DbSession,
    settings: SettingsDep,
    storage: StorageDep,
    sio: SioDep,
    user_id: CurrentUserId,
) -> RoutingDelivery:
    routing = await service.load(routing_id, user_id)
    if routing.status in ("sent", "cancelled"):
        raise ValidationError("That message has already been dealt with.")
    if routing.status != "pending":
        # Some of the names did not resolve. Sending to the ones that did
        # would drop the others without saying so, and the speaker would
        # believe everyone got it.
        raise ValidationError("Not everyone was recognised. Choose the recipients.")
    if not routing.chosen_ids:
        raise ValidationError("Nobody was resolved for that message.")

    delivery = await _deliver(
        db=db,
        settings=settings,
        storage=storage,
        sio=sio,
        routing=routing,
        user_id=user_id,
        body=routing.message_body or "",
        original_body=routing.message_body_original,
        target_ids=list(routing.chosen_ids),
        auto_sent=True,
    )
    await service.record_delivery(routing=routing, message_ids=delivery.message_ids, auto_sent=True)
    return delivery


@router.post(
    "/routings/{routing_id}/confirm",
    response_model=RoutingDelivery,
    summary="Choose the recipients and send",
)
async def confirm_routing(
    routing_id: str,
    body: ConfirmRoutingRequest,
    service: ServiceDep,
    db: DbSession,
    settings: SettingsDep,
    storage: StorageDep,
    sio: SioDep,
    user_id: CurrentUserId,
) -> RoutingDelivery:
    routing, chosen = await service.confirm_targets(
        routing_id=routing_id, user_id=user_id, target_ids=body.target_ids
    )
    if body.message_body is not None:
        routing.message_body = body.message_body
        # They rewrote it, so it is theirs now and not a rendering of
        # anything. Keeping the old original beside an edited body would
        # offer "Show original" and reveal a sentence that no longer
        # corresponds to what is on screen.
        routing.message_body_original = None

    delivery = await _deliver(
        db=db,
        settings=settings,
        storage=storage,
        sio=sio,
        routing=routing,
        user_id=user_id,
        body=routing.message_body or "",
        original_body=routing.message_body_original,
        target_ids=chosen,
        auto_sent=False,
    )
    await service.record_delivery(
        routing=routing, message_ids=delivery.message_ids, auto_sent=False
    )
    return delivery


@router.post(
    "/routings/{routing_id}/undo",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Take back a message that sent on its own",
)
async def undo_routing(
    routing_id: str,
    service: ServiceDep,
    db: DbSession,
    settings: SettingsDep,
    storage: StorageDep,
    user_id: CurrentUserId,
    sio: SioDep,
) -> None:
    """Delete what was just sent, inside the undo window.

    Only applies to messages the feature sent on its own. Something the user
    confirmed by tapping is theirs, and is deleted the ordinary way.
    """
    routing = await service.load(routing_id, user_id)
    if routing.status != "sent":
        raise ValidationError("There is nothing to undo.")
    if routing.confirmed_by_user:
        raise ValidationError("That message was sent deliberately. Delete it instead.")

    age = dt.datetime.now(dt.UTC) - routing.updated_at
    if age > dt.timedelta(seconds=UNDO_WINDOW_SECONDS * 2):
        # Generous compared with what the interface offers, so a slow network
        # does not turn a fair undo into a refusal.
        raise ValidationError("Too late to undo. Delete the message instead.")

    messages = MessageService(db, MediaService(db, settings, storage))
    for message_id in await _messages_for(db, routing.id):
        deleted = await messages.delete(message_id=message_id, user_id=user_id)
        await broadcast_message_updated(sio, deleted)

    routing.status = "cancelled"
    await db.flush()


async def _messages_for(db: DbSession, routing_id: str) -> list[str]:
    rows = await db.scalars(select(Message.id).where(Message.routing_id == routing_id))
    return list(rows)


@router.post(
    "/routings/{routing_id}/cancel",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Discard a routing without sending",
)
async def cancel_routing(routing_id: str, service: ServiceDep, user_id: CurrentUserId) -> None:
    await service.cancel(routing_id=routing_id, user_id=user_id)
