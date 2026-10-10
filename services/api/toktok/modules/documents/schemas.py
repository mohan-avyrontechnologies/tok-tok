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


class ProductOut(BaseModel):
    """What a photograph was identified as.

    `visible_cues` and `inferred` are kept apart all the way to the screen,
    because that split is the honesty in this feature. "Tata Nexon, 2023
    facelift" is two claims of different kinds — one read off a badge, one
    deduced from a headlamp — and a person deciding whether to trust it
    needs to see which is which.
    """

    category: str = ""
    brand: str = ""
    model: str = ""
    generation: str = ""
    variant: str = ""
    colour: str = ""
    confidence: str = "low"
    # What is actually visible: a badge, a grille, a body shape.
    visible_cues: list[str] = []
    # What was concluded from those, each with its reason.
    inferred: list[str] = []
    # The line a person reads, carrying its own uncertainty.
    headline: str = ""
    # Set only when confidence is low. The one question that would settle
    # it, asked instead of guessing.
    clarifying_question: str = ""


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
    # Present only for a photograph whose subject is a recognisable product.
    # None for a page, a screenshot or a spreadsheet — and None rather than
    # an empty object, so "no product here" and "never looked" read the same
    # way, which is the truth: neither has an identification.
    product: ProductOut | None = None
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


class Source(BaseModel):
    """A page a grounded answer was drawn from."""

    title: str
    uri: str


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
    # True when this was looked up live rather than read from the document.
    # The clients draw it differently: a looked-up figure is true as of a
    # date, and redrawing it as something the file said is the stale-price
    # failure arriving by the back door.
    grounded: bool = False
    sources: list[Source] = []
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
    # Looked up on the web rather than read from the document.
    grounded: bool = False
    # Where a grounded answer came from. Always present on one, because an
    # uncited grounded answer is refused before it reaches here — it would
    # be a remembered price wearing the clothes of a checked one.
    sources: list[Source] = []
    # Asked instead of answering, when the photograph could not be
    # identified confidently enough to answer about. Never set beside an
    # answer: guessing which car and then pricing it is the one output this
    # must not produce.
    asked_back: str = ""
