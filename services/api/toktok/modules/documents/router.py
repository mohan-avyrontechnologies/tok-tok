"""Documents module — upload a file, ask it questions.

The file is read on arrival and never stored: its text, its chunks and their
embeddings are kept, the bytes are not. Answering questions needs the words,
and holding a copy of every PDF anybody ever asked about buys a re-download
nobody requested in exchange for a storage bill and a disclosure risk.

Upload is multipart straight to this endpoint rather than the presigned
object-storage path the media module uses, for the same reason: there is
nothing to put in a bucket. That also means documents work on a deployment
with no object storage configured at all, which media does not.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Response, UploadFile, status

from toktok.api.deps import CurrentUserId, DbSession, SettingsDep
from toktok.api.rate_limit import document_ask_rate_limit, document_upload_rate_limit
from toktok.db.models import Document
from toktok.modules.documents.schemas import (
    AnswerOut,
    AskedOut,
    AskRequest,
    DocumentListResponse,
    DocumentOut,
    HistoryOut,
    Passage,
    ProductOut,
    Source,
)
from toktok.modules.documents.service import DocumentService
from toktok.modules.media.service import MediaService
from toktok.providers.interfaces import LlmProvider, StorageProvider
from toktok.providers.registry import get_llm_provider, get_storage_provider

router = APIRouter(prefix="/documents", tags=["documents"])

LlmDep = Annotated[LlmProvider, Depends(get_llm_provider)]


def _service(db: DbSession, llm: LlmDep) -> DocumentService:
    return DocumentService(db, llm)


ServiceDep = Annotated[DocumentService, Depends(_service)]

StorageDep = Annotated[StorageProvider, Depends(get_storage_provider)]


def _media(db: DbSession, settings: SettingsDep, storage: StorageDep) -> MediaService:
    """The attachment side of an analysis.

    Composed in the router rather than inside `DocumentService`, which
    takes a database and a model and should not also learn about object
    storage and conversation membership. The two services meet here, which
    is the one place that already has both.
    """
    return MediaService(db, settings, storage)


MediaDep = Annotated[MediaService, Depends(_media)]


async def _present(service: DocumentService, document: Document) -> DocumentOut:
    return DocumentOut(
        id=document.id,
        filename=document.filename,
        summary=document.summary,
        key_points=document.key_points,
        details=document.details,
        details_partial=document.details_partial,
        page_count=document.page_count,
        chunk_count=await service.count_chunks(document.id),
        status=document.status,
        error=document.error,
        product=ProductOut(**document.product) if document.product else None,
        created_at=document.created_at,
    )


@router.post(
    "",
    dependencies=[Depends(document_upload_rate_limit)],
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a document and index it for questions",
)
async def upload_document(
    service: ServiceDep,
    user_id: CurrentUserId,
    file: Annotated[UploadFile, File(description="A PDF, text, Markdown or image file.")],
) -> DocumentOut:
    """Read the file, summarise it, and make it answerable.

    Synchronous on purpose. Somebody who has just uploaded a contract is
    waiting to ask about it, and handing them back a list with a spinner on
    it is a worse answer than the seconds the work actually takes.

    A file with no readable text — a scan, most often — comes back with
    status `failed` and a sentence saying so, rather than a 4xx. It uploaded
    fine; what it cannot do is answer, and the person should be able to see
    the thing they sent sitting there with the reason attached.

    Images take the same route. A screenshot is read by a vision model into
    prose and then chunked, embedded and answered exactly like a PDF — so
    "what does this error say?" and "what is the notice period?" are the
    same question to everything downstream of the first paragraph.
    """
    data = await file.read()
    document = await service.ingest(
        owner_id=user_id,
        filename=file.filename or "document",
        data=data,
    )
    return await _present(service, document)


@router.get("", response_model=DocumentListResponse, summary="Documents you have uploaded")
async def list_documents(service: ServiceDep, user_id: CurrentUserId) -> DocumentListResponse:
    documents = await service.list_for(owner_id=user_id)
    return DocumentListResponse(
        documents=[await _present(service, document) for document in documents]
    )


@router.get("/{document_id}", response_model=DocumentOut, summary="One document")
async def get_document(
    document_id: str, service: ServiceDep, user_id: CurrentUserId
) -> DocumentOut:
    document = await service.get(user_id=user_id, document_id=document_id)
    return await _present(service, document)


@router.post(
    "/{document_id}/ask",
    dependencies=[Depends(document_ask_rate_limit)],
    response_model=AnswerOut,
    summary="Ask this document a question",
)
async def ask_document(
    document_id: str,
    body: AskRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> AnswerOut:
    """Answer from the document, or say that it does not say.

    `found: false` is an ordinary outcome and not an error — most documents
    do not answer most questions, and a system that invents something rather
    than admit that is worse than useless for the one job this has.

    The passages that were searched come back either way, so the person can
    see what was looked at instead of taking the answer on trust.
    """
    answer = await service.ask(user_id=user_id, document_id=document_id, question=body.question)
    return AnswerOut(
        found=answer.found,
        answer=answer.answer,
        quotes=answer.quotes,
        passages=[Passage(**passage) for passage in answer.passages],
        grounded=answer.grounded,
        sources=[Source(**source) for source in answer.citations],
        asked_back=answer.asked_back,
    )


@router.get(
    "/{document_id}/questions",
    response_model=HistoryOut,
    summary="What you have asked this document",
)
async def document_history(
    document_id: str,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> HistoryOut:
    """Your own questions about this document, oldest first.

    Yours, and nobody else's. Several members of a group can open the same
    attachment and ask it different things; the service filters on the
    caller's id as well as the document's, so one member's questions never
    appear in another's history. That rule is the whole reason this is a
    separate table rather than rows hanging off the conversation.

    Empty is the ordinary first answer, and means exactly what it says —
    nothing has been asked yet. There is no history from before this
    endpoint existed, because until then the exchanges were never written
    down anywhere.
    """
    asked = await service.history(user_id=user_id, document_id=document_id)
    return HistoryOut(
        exchanges=[
            AskedOut(
                id=row.id,
                question=row.question,
                answer=row.answer,
                found=row.found,
                quotes=list(row.quotes),
                grounded=row.grounded,
                sources=[Source(**source) for source in row.citations],
                asked_at=row.created_at,
            )
            for row in asked
        ]
    )


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a document and everything read from it",
)
async def delete_document(document_id: str, service: ServiceDep, user_id: CurrentUserId) -> None:
    await service.delete(owner_id=user_id, document_id=document_id)


@router.post(
    "/attachments/{attachment_id}",
    # The same limit as a direct upload, deliberately shared rather than given
    # a scope of its own: this runs the identical ingest at the identical cost,
    # and a separate budget would let somebody spend twice as much by routing
    # files through a conversation instead of the Documents screen.
    dependencies=[Depends(document_upload_rate_limit)],
    response_model=DocumentOut,
    # 201 is the default because the first request does the work. A later one
    # overrides this to 200 to say the reading already existed and nothing was
    # spent on it — see the handler.
    status_code=status.HTTP_201_CREATED,
    summary="Read a file that was sent in a conversation",
    responses={200: {"description": "Already analysed; the stored reading."}},
)
async def analyse_attachment(
    attachment_id: str,
    service: ServiceDep,
    media: MediaDep,
    user_id: CurrentUserId,
    response: Response,
) -> DocumentOut:
    """Describe or summarise an attachment, and make it answerable.

    On demand rather than automatically. Every picture sent in a conversation
    would otherwise cost a vision call whether or not anybody wanted one, and
    on a chat product most of them nobody does — so this runs when a person
    asks for it by name: "Understand this image", "Summarise this document".

    ## Why a second request is free

    `attachment_id` is unique on `documents`, so an attachment has at most one
    reading. In a group several people will tap the same picture, and each
    after the first gets the stored analysis: **200** rather than 201, no model
    call, no second wording of the same file. The status code is the only
    difference, and it is there so a client can tell.

    ## Who may

    Membership of the conversation the file was sent to, which
    `MediaService.readable` enforces before a byte is read. Anybody who can
    open the message can read what is in it; nobody else can, including the
    person who happens to own the resulting row.

    Questions asked afterwards go to `/documents/{id}/ask` and are not stored
    anywhere, so one member's questions are not visible to another.
    """
    existing = await service.for_attachment(attachment_id=attachment_id)
    if existing is not None:
        # Authorisation still runs. The row existing says nothing about who is
        # asking for it, and skipping the check here would make a stored
        # analysis readable by anyone who could guess an attachment id.
        await media.readable(attachment_id=attachment_id, user_id=user_id)
        response.status_code = status.HTTP_200_OK
        return await _present(service, existing)

    attachment, data = await media.readable(attachment_id=attachment_id, user_id=user_id)

    document = await service.ingest(
        owner_id=user_id,
        # Named from the stored mime type, because `extract_text` and
        # `is_image` both dispatch on the suffix and an attachment may have no
        # filename at all.
        filename=media.describable_name(attachment),
        data=data,
        attachment_id=attachment.id,
    )
    return await _present(service, document)
