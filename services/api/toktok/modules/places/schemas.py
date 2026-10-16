"""Somewhere worth naming.

A place is the input to a geofence, so the bounds here are the bounds in
`geofence.ts` and in the `places` table — three copies of the same two
numbers, which is three chances to disagree and is still the right
arrangement: the client needs them to disable a slider, the server needs them
to refuse a request, and the table needs them so no path at all can write a
radius that turns a phone on a desk into a notification every thirty seconds.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

#: What a place can be called, in the one field that is not free text.
#:
#: Three, and the two named ones carry meaning the custom ones do not: `home`
#: and `office` are the places a person has exactly one of, and knowing which
#: is which is what lets a brief say "recorded at Office" rather than
#: "recorded at a place you saved".
PlaceKind = Literal["home", "office", "custom"]

#: The same numbers as `clampRadius` in `geofence.ts` and the `sane_radius`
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
