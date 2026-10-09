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

from fastapi import APIRouter, Depends, File, UploadFile, status

from toktok.api.deps import CurrentUserId, DbSession
from toktok.api.rate_limit import document_ask_rate_limit, document_upload_rate_limit
from toktok.db.models import Document
from toktok.modules.documents.schemas import (
    AnswerOut,
    AskRequest,
    DocumentListResponse,
    DocumentOut,
    Passage,
)
from toktok.modules.documents.service import DocumentService
from toktok.providers.interfaces import LlmProvider
from toktok.providers.registry import get_llm_provider

router = APIRouter(prefix="/documents", tags=["documents"])

LlmDep = Annotated[LlmProvider, Depends(get_llm_provider)]


def _service(db: DbSession, llm: LlmDep) -> DocumentService:
    return DocumentService(db, llm)


ServiceDep = Annotated[DocumentService, Depends(_service)]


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
    document = await service.get(owner_id=user_id, document_id=document_id)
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
    answer = await service.ask(owner_id=user_id, document_id=document_id, question=body.question)
    return AnswerOut(
        found=answer.found,
        answer=answer.answer,
        quotes=answer.quotes,
        passages=[Passage(**passage) for passage in answer.passages],
    )


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a document and everything read from it",
)
async def delete_document(document_id: str, service: ServiceDep, user_id: CurrentUserId) -> None:
    await service.delete(owner_id=user_id, document_id=document_id)
