"""Recordings: meetings and calls.

One set of endpoints for both. They are the same object — audio, then a
transcript, then what was agreed — and `kind` is the only difference, so a
second set would be a second thing to keep in step for no gain.

Transcription is queued rather than awaited. An hour of audio is minutes of
model time, and nobody should hold a request open for it: the recording
comes back `transcribing` and the client sees it become `ready`.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from toktok.api.deps import CurrentUserId, DbSession
from toktok.api.rate_limit import (
    recording_ingest_rate_limit,
    recording_rework_rate_limit,
    recording_start_rate_limit,
)
from toktok.core import speakers as speaker_rules
from toktok.db.models import Recording
from toktok.jobs import TRANSCRIBE_RECORDING, enqueue
from toktok.modules.obligations.engine import ObligationEngine
from toktok.modules.obligations.schemas import ObligationListResponse, ObligationOut
from toktok.modules.obligations.service import ObligationService
from toktok.modules.recordings.schemas import (
    ActionItem,
    AttachRecordingRequest,
    MovedTask,
    PlaybackResponse,
    RecordingKind,
    RecordingListResponse,
    RecordingOut,
    RenameRecordingRequest,
    Segment,
    SetSpeakersRequest,
    SetSpeakersResponse,
    SpeakerOut,
    StartRecordingRequest,
    StartRecordingResponse,
    TranslateRecordingRequest,
)
from toktok.modules.recordings.service import RecordingService
from toktok.providers.interfaces import LlmProvider, StorageProvider
from toktok.providers.registry import get_llm_provider, get_storage_provider

router = APIRouter(prefix="/recordings", tags=["recordings"])

StorageDep = Annotated[StorageProvider, Depends(get_storage_provider)]
LlmDep = Annotated[LlmProvider, Depends(get_llm_provider)]


def _service(db: DbSession, storage: StorageDep, llm: LlmDep) -> RecordingService:
    return RecordingService(db, storage, llm)


ServiceDep = Annotated[RecordingService, Depends(_service)]


def _out(recording: Recording, *, full: bool) -> RecordingOut:
    """One recording, with or without everything read out of it.

    A listing sends no transcripts. Fifty meetings of prose is megabytes
    nobody asked for, to render a list of titles.
    """
    out = RecordingOut(
        id=recording.id,
        kind=recording.kind,
        title=recording.title,
        contact_user_id=recording.contact_user_id,
        counterparty_text=recording.counterparty_text,
        status=recording.status,
        error=recording.error,
        language=recording.language,
        spoken_language=recording.spoken_language,
        duration_ms=recording.duration_ms,
        size_bytes=recording.size_bytes,
        created_at=recording.created_at,
    )
    if full:
        out.transcript = recording.transcript
        out.summary = recording.summary
        out.segments = [Segment(**s) for s in recording.segments if isinstance(s, dict)]
        out.key_points = [str(p) for p in recording.key_points]
        out.action_items = [ActionItem(**a) for a in recording.action_items if isinstance(a, dict)]
        # Sent whole rather than one language at a time: it is a handful of
        # short strings, and having them all means switching language on screen
        # needs no round trip at all once each has been asked for once.
        out.translations = recording.translations
        # Resolved rather than echoed: `is_me` is the question the feature is
        # named after, and two clients working it out from id comparisons is
        # two chances to answer it differently.
        out.speakers = {
            label: SpeakerOut(
                user_id=voice.user_id,
                name=voice.name,
                is_me=voice.user_id == recording.owner_id,
            )
            for label, voice in speaker_rules.read_map(recording.speakers).items()
        }
    else:
        # The summary is the one thing a list genuinely wants — it is what
        # tells somebody which meeting this was.
        out.summary = recording.summary
    return out


@router.post(
    "",
    dependencies=[Depends(recording_start_rate_limit)],
    response_model=StartRecordingResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Start a recording and get somewhere to put the audio",
)
async def start_recording(
    body: StartRecordingRequest, service: ServiceDep, user_id: CurrentUserId
) -> StartRecordingResponse:
    """Create the recording, then hand back a presigned upload.

    The row exists before the audio does. A recording that failed to upload
    is still something the person made, and showing it as `pending` with a
    reason beats it never having existed.
    """
    recording, ticket = await service.start(
        owner_id=user_id,
        kind=body.kind,
        title=body.title,
        language=body.language,
        mime_type=body.mime_type,
        size_bytes=body.size_bytes,
        counterparty_text=body.counterparty_text,
        contact_user_id=body.contact_user_id,
    )
    return StartRecordingResponse(
        recording=_out(recording, full=False),
        upload_url=ticket.url,
        fields=ticket.fields,
        storage_key=ticket.storage_key,
        expires_in=ticket.expires_in,
    )


@router.post(
    "/{recording_id}/attach",
    dependencies=[Depends(recording_ingest_rate_limit)],
    response_model=RecordingOut,
    summary="The audio has landed; read it",
)
async def attach_recording(
    recording_id: str,
    body: AttachRecordingRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> RecordingOut:
    """Verify the upload and queue the transcription.

    Size and type are read back from storage rather than believed from the
    client: what it said it was uploading is not evidence of what it did.
    """
    recording = await service.attach(
        owner_id=user_id, recording_id=recording_id, duration_ms=body.duration_ms
    )
    await enqueue(TRANSCRIBE_RECORDING, recording.id)
    return _out(recording, full=False)


@router.post(
    "/{recording_id}/retry",
    dependencies=[Depends(recording_rework_rate_limit)],
    response_model=RecordingOut,
    summary="Read a recording again",
)
async def retry_recording(
    recording_id: str,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> RecordingOut:
    """Hand a recording back to the worker.

    Covers two states that look different and are not: a reading that failed
    for a reason belonging to the provider rather than the audio, and a
    recording whose upload landed but whose `attach` never did. In both, the
    bytes are in storage and nothing is going to read them.

    Storage is what gets asked, not the status column — see the service.
    """
    recording = await service.retry(owner_id=user_id, recording_id=recording_id)
    await enqueue(TRANSCRIBE_RECORDING, recording.id)
    return _out(recording, full=False)


@router.post(
    "/{recording_id}/translate",
    dependencies=[Depends(recording_rework_rate_limit)],
    response_model=RecordingOut,
    summary="Read it in another language",
)
async def translate_recording(
    recording_id: str,
    body: TranslateRecordingRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> RecordingOut:
    """The whole reading in another language — transcript included.

    The transcript used to be excluded, on the grounds that it is the record
    of what was said and a translated one is a different document. That is
    true and it was the wrong trade: somebody who does not read Telugu gets
    nothing from a Telugu transcript, so the choice was never between the
    real words and a translation, it was between a translation and an
    unreadable page. The spoken words stay on the recording and the clients
    keep them one tap away.

    Cached per language on the recording — not per viewer — so nine people
    reading one meeting in two languages cost two translations, and
    switching back and forth costs nothing after the first look.
    """
    recording = await service.translate(
        owner_id=user_id, recording_id=recording_id, language=body.language
    )
    return _out(recording, full=True)


@router.get("", response_model=RecordingListResponse, summary="Your recordings")
async def list_recordings(
    service: ServiceDep,
    user_id: CurrentUserId,
    kind: Annotated[RecordingKind | None, Query()] = None,
) -> RecordingListResponse:
    rows = await service.list_for(owner_id=user_id, kind=kind)
    return RecordingListResponse(recordings=[_out(r, full=False) for r in rows])


@router.get("/{recording_id}", response_model=RecordingOut, summary="One recording, in full")
async def get_recording(
    recording_id: str, service: ServiceDep, user_id: CurrentUserId
) -> RecordingOut:
    recording = await service.get(owner_id=user_id, recording_id=recording_id)
    return _out(recording, full=True)


@router.get(
    "/{recording_id}/obligations",
    response_model=ObligationListResponse,
    summary="What this recording committed people to",
)
async def recording_obligations(
    recording_id: str, service: ServiceDep, db: DbSession, user_id: CurrentUserId
) -> ObligationListResponse:
    """The action items from this meeting, as tracked obligations.

    Deliberately read through the same engine that tracks chat commitments
    rather than returning the `action_items` text from the summary. A line in
    a summary is a note; an obligation has an owner, a deadline and a state,
    and the whole point of Example 2 is that each person named in one meeting
    gets tracked independently of the others.
    """
    # Ownership is checked first — the obligation rows are keyed on the
    # recording id, so without this the id alone would read somebody else's.
    await service.get(owner_id=user_id, recording_id=recording_id)
    rows = await ObligationService(db).for_source(source_kind="recording", source_id=recording_id)
    return ObligationListResponse(
        obligations=[ObligationOut.model_validate(r, from_attributes=True) for r in rows]
    )


@router.get(
    "/{recording_id}/audio",
    response_model=PlaybackResponse,
    summary="A link to play the audio",
)
async def play_recording(
    recording_id: str, service: ServiceDep, user_id: CurrentUserId
) -> PlaybackResponse:
    """A presigned link rather than the bytes.

    The audio goes from storage to the player without touching this API,
    which is the same reasoning as the upload.
    """
    return PlaybackResponse(
        url=await service.playback_url(owner_id=user_id, recording_id=recording_id)
    )


@router.put(
    "/{recording_id}/speakers",
    dependencies=[Depends(recording_rework_rate_limit)],
    response_model=SetSpeakersResponse,
    summary="Say who each voice in the transcript is",
)
async def set_speakers(
    recording_id: str,
    body: SetSpeakersRequest,
    service: ServiceDep,
    db: DbSession,
    user_id: CurrentUserId,
    llm: LlmDep,
) -> SetSpeakersResponse:
    """Who was speaking, and what that changes.

    Two things happen here and both have to, which is why they are one
    request. The map is saved, so the transcript reads with names instead of
    `Speaker 2`. And the tasks already found in this recording are
    re-attributed, because they were attributed by the guess this map
    replaces — saving the map alone would relabel the transcript and leave
    every task belonging to the wrong person, which is a worse state than
    before: the screen would now be visibly inconsistent with itself.

    Done in the request rather than queued. It is a handful of rows and no
    model call, and the person is looking at the result — a roster that
    corrects itself a few seconds after they close the sheet is the kind of
    thing that reads as a bug.

    `moved` and `left_alone` are both returned because the honest answer is
    sometimes "three of five": a task somebody has already accepted keeps its
    owner, on purpose. See `ObligationEngine.reattribute`.
    """
    recording = await service.set_speakers(
        owner_id=user_id,
        recording_id=recording_id,
        speakers={label: (voice.user_id, voice.name) for label, voice in body.speakers.items()},
    )
    result = await ObligationEngine(db, llm).reattribute(recording_id)
    return SetSpeakersResponse(
        recording=_out(recording, full=True),
        moved=[
            MovedTask(
                obligation_id=entry.obligation.id,
                task=entry.obligation.task,
                owner_id=entry.obligation.owner_id,
                previous_owner_id=entry.previous_owner_id,
            )
            for entry in result.moved
        ],
        left_alone=result.left_alone,
    )


@router.patch("/{recording_id}", response_model=RecordingOut, summary="Rename a recording")
async def rename_recording(
    recording_id: str,
    body: RenameRecordingRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> RecordingOut:
    recording = await service.rename(owner_id=user_id, recording_id=recording_id, title=body.title)
    return _out(recording, full=True)


@router.delete(
    "/{recording_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a recording and its audio",
)
async def delete_recording(recording_id: str, service: ServiceDep, user_id: CurrentUserId) -> None:
    await service.delete(owner_id=user_id, recording_id=recording_id)
