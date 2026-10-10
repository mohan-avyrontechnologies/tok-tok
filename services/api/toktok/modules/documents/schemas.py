"""What the documents endpoints accept and return."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DocumentDetail(BaseModel):
    """One specific value the document states."""

    # As the document names it — "Account number", "Policy holder", "Due date".
    label: str
    # Copied exactly, never reformatted: somebody is going to retype this into
    # a form, and a tidied account number is a wrong one.
    value: str
    kind: Literal["person", "organisation", "date", "amount", "identifier", "contact", "other"]


class DocumentOut(BaseModel):
    id: str
    filename: str
    # Three or four sentences: what the document is and what it says. None
    # when the extraction call failed — the document is still answerable.
    summary: str | None
    # What would matter a week later.
    key_points: list[str] = []
    # The specific values it states: names, dates, amounts, account numbers.
    details: list[DocumentDetail] = []
    # Whether the document ran past the extraction budget. When true, an empty
    # `details` means "not found in the part that was read" rather than "this
    # document has none" — a distinction somebody acts on.
    details_partial: bool = False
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


class AskedOut(BaseModel):
    """One exchange from this person's history with a document.

    Not `AnswerOut`. That carries `passages` — the raw chunks retrieval
    returned, several kilobytes each — which exist so somebody can check an
    answer against them *in the moment*. Replaying a long history would send
    the whole document back in pieces to redraw a conversation, so the
    stored record keeps the quotes and drops the rest.
    """

    id: str
    question: str
    # Null when the document did not answer, which is not the same as an
    # empty answer. The client draws "this file does not say" from `found`.
    answer: str | None
    found: bool
    quotes: list[str]
    asked_at: dt.datetime


class HistoryOut(BaseModel):
    """Everything this person has asked one document, oldest first."""

    exchanges: list[AskedOut]


class AnswerOut(BaseModel):
    # False when the document does not cover the question. A first-class
    # outcome, not an error: most documents do not answer most questions.
    found: bool
    answer: str
    # Verbatim from the passages, so an answer can be checked in a second
    # rather than taken on trust.
    quotes: list[str]
    passages: list[Passage]
