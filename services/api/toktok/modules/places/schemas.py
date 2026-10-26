"""Somewhere worth naming.

A place is the input to a geofence, so the bounds here are the bounds in
the phone's `DEFAULT_RADIUS_M` and in the `places` table — copies of the same two
numbers, which is three chances to disagree and is still the right
arrangement: the client needs them to disable a slider, the server needs them
to refuse a request, and the table needs them so no path at all can write a
radius that turns a phone on a desk into a notification every thirty seconds.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from toktok.core.named_places import NEAR_WORDING

#: What a place can be called, in the one field that is not free text.
#:
#: Three, and the two named ones carry meaning the custom ones do not: `home`
#: and `office` are the places a person has exactly one of, and knowing which
#: is which is what lets a brief say "recorded at Office" rather than
#: "recorded at a place you saved".
#: Deliberately *not* including `mentioned`: this is what a client may ask
#: for, and a mentioned place is never created by a client asking. It comes
#: from confirming a geocoded name, which is its own endpoint — so a request
#: naming this kind is a request to be refused.
PlaceKind = Literal["home", "office", "custom"]

#: The same numbers as the `sane_radius`
#: constraint on the table.
#:
#: Fifty metres is about the accuracy of a good urban fix, so anything tighter
#: fires on the noise between two readings. Two kilometres is the point past
#: which "you have arrived" stops meaning anything a person would recognise.
MIN_RADIUS_M = 50
MAX_RADIUS_M = 2000
DEFAULT_RADIUS_M = 150


class SavePlaceRequest(BaseModel):
    """Save where the phone is now, under a name.

    The coordinate comes from the client because the server has no other way
    to know it — and this is the one endpoint in the location feature that
    stores one, which is why `places` is its own module with its own consent
    rather than a corner of the sharing one.
    """

    model_config = ConfigDict(extra="forbid")

    label: Annotated[str, Field(min_length=1, max_length=64)]
    kind: PlaceKind = "custom"
    latitude: Annotated[float, Field(ge=-90, le=90)]
    longitude: Annotated[float, Field(ge=-180, le=180)]
    radius_m: Annotated[int, Field(ge=MIN_RADIUS_M, le=MAX_RADIUS_M)] = DEFAULT_RADIUS_M


class UpdatePlaceRequest(BaseModel):
    """Rename it, or widen it. Not move it.

    Moving a place would silently change what every task tied to it means,
    and "my reminder stopped working" is the symptom. Somebody who has moved
    house saves a new Home.
    """

    model_config = ConfigDict(extra="forbid")

    label: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    radius_m: Annotated[int, Field(ge=MIN_RADIUS_M, le=MAX_RADIUS_M)] | None = None


class PlaceOut(BaseModel):
    id: str
    label: str
    #: A plain string and not `PlaceKind`, which matters more than it looks.
    #:
    #: What a client may *ask* for is three kinds; what the server may
    #: *report* is four, because a mentioned place is a place. Narrowing this
    #: to the request Literal would make every response carrying a mentioned
    #: place a validation error raised inside the serialiser, after the work
    #: had committed — which is precisely how three closed Literals have
    #: failed in this codebase already.
    kind: str
    latitude: float
    longitude: float
    radius_m: int
    created_at: dt.datetime
    #: How many live tasks fire here. On the row because the delete
    #: confirmation needs it: removing a place that three reminders depend on
    #: should say so, and a client counting it would need every task.
    task_count: int = 0


class PlaceListResponse(BaseModel):
    places: list[PlaceOut]


class CandidateOut(BaseModel):
    """One answer a geocoder gave, for the confirmation card.

    `label` is the geocoder's own description — "Manikonda, Rangareddy,
    Telangana" — rather than the word somebody said, because the card's whole
    job is to tell two Manikondas apart and two identical buttons would not.
    """

    label: str
    latitude: float
    longitude: float
    kind: str = "unknown"
    #: How far this is from where the person is, in kilometres.
    #:
    #: Null when they did not share a position. Shown on the card, and the
    #: reason it exists is a saved reminder pointing at a village 137 km from
    #: Hyderabad: the label read "Aminpur, Utkoor mandal, Narayanpet", which
    #: names a district nobody outside it recognises, and nothing on the card
    #: said how far away it was. "137 km away" is the one piece of
    #: information that makes a wrong answer obviously wrong.
    distance_km: float | None = None


class ResolvePlaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The words as the task named them: "Manikonda", "at the clinic".
    said: Annotated[str, Field(min_length=1, max_length=120)]
    #: Where the phone is, as context for the search.
    #:
    #: Optional, and stronger than it used to be. This was passed to the
    #: geocoder as a preference, which is a thing the geocoder is free to
    #: ignore and did — "hi tech city" near Hyderabad came back with a
    #: mobile-repair shop in Pune. The search is now run twice, once
    #: restricted to the area and once not, so local answers lead and
    #: distant ones are still offered. See `NominatimGeocoder.geocode`.
    #:
    #: Never the answer. The name comes from what somebody said; this only
    #: decides which place of that name was meant.
    latitude: float | None = None
    longitude: float | None = None


class ResolvePlaceResponse(BaseModel):
    """The answer, the question, or the reason there is neither."""

    said: str
    #: Set when this person has already chosen for this name. Nothing is
    #: asked — that is what makes the confirmation one-time.
    place: PlaceOut | None = None
    candidates: list[CandidateOut] = []
    #: Set when the geocoder could not be reached. Different from an empty
    #: candidate list, which means there is no such place: one is worth
    #: retrying, the other is not, and a card that said "no such place" for a
    #: network failure would be lying.
    unavailable: str | None = None
    #: How a place trigger is described, so no client invents its own
    #: phrasing. Android's geofencing is not punctual and the words must not
    #: promise that it is.
    wording: str = NEAR_WORDING


class ConfirmPlaceRequest(BaseModel):
    """ "Yes, that Manikonda."

    The whole candidate rather than an index into the list: the list came
    from a cache that may have been refreshed between the question and the
    answer, and an index would then point at a different place.
    """

    model_config = ConfigDict(extra="forbid")

    said: Annotated[str, Field(min_length=1, max_length=120)]
    label: Annotated[str, Field(min_length=1, max_length=120)]
    latitude: float
    longitude: float
    radius_m: Annotated[int, Field(ge=50, le=2000)] | None = None
