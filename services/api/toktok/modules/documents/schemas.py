"""What the documents endpoints accept and return."""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict, Field


class DocumentOut(BaseModel):
    id: str
    filename: str
    # Two or three sentences saying what the document is. None when the
    # summary call failed — the document is still answerable without it.
    summary: str | None
    page_count: int | None
    chunk_count: int
    status: str
    # Why it is not answerable, when it is not. Written for a person: "no
    # text could be read from this file, it may be a scan" rather than a
    # code they have to look up.
    error: str | None
    created_at: dt.datetime


class DocumentListResponse(BaseModel):
    documents: list[DocumentOut]


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=1000)


class Passage(BaseModel):
    """A piece of the document the search returned.

    Sent back whether or not the answer used it, so a person can see what was
    looked at. Retrieval is as capable of being wrong as the model is, and an
    answer of "it does not say" is much easier to trust — or to doubt — when
    you can see which paragraphs were considered.
    """

    ordinal: int
    page: int | None
    content: str


class AnswerOut(BaseModel):
    # False when the document does not cover the question. A first-class
    # outcome, not an error: most documents do not answer most questions.
    found: bool
    answer: str
    # Verbatim from the passages, so an answer can be checked in a second
    # rather than taken on trust.
    quotes: list[str]
    passages: list[Passage]
