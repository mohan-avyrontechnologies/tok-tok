"""What crosses the wire for location.

Every coordinate is bounded here as well as in the database. A latitude of
200 is not a place, and the two ways it arrives — a client bug and a
deliberate probe — both want the same answer, which is 422 naming the field
rather than a row that breaks the map for everybody in the conversation.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

#: A latitude, bounded. `ge`/`le` rather than a validator so the constraint
#: reaches the generated TypeScript and the OpenAPI document.
Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]

#: How long a live share may run, in minutes. The three the clients offer —
#: a Literal rather than an int, so a request for a twelve-hour share is a
#: 422 naming the field rather than a share nobody can explain later.
LiveMinutes = Literal[15, 60, 480]

ShareKind = Literal["pin", "live"]
EndReason = Literal["stopped", "expired", "permission_lost", "signed_out"]


class StartShareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    kind: ShareKind
    latitude: Latitude
    longitude: Longitude
    accuracy_m: float | None = Field(default=None, ge=0)
    # Required for a live share and refused for a pin. Checked in the service
    # rather than by a validator pair, so the message says which of the two
    # mistakes was made.
    minutes: LiveMinutes | None = None
    # The client's own id for the message, so a retry on a flaky network is
    # the same share rather than a second one. Matches how `POST /messages`
    # already works.
    message_id: str | None = None


class PublishPointRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latitude: Latitude
    longitude: Longitude
    accuracy_m: float | None = Field(default=None, ge=0)
    # When the fix was taken. Supplied by the client because it is the only
    # thing that knows: a point that spent four minutes in an offline queue
    # has a `recorded_at` four minutes before it arrived, and a track drawn
    # in arrival order teleports.
    recorded_at: dt.datetime


class StopShareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Why, because the four are not interchangeable on the recipient's map.
    # Defaults to the deliberate one: a client that does not say is a person
    # who pressed stop.
    reason: Literal["stopped", "permission_lost", "signed_out"] = "stopped"


class LocationPointOut(BaseModel):
    latitude: float
    longitude: float
    accuracy_m: float | None
    recorded_at: dt.datetime


class ShareOut(BaseModel):
    id: str
    message_id: str
    conversation_id: str
    user_id: str
    kind: ShareKind
    expires_at: dt.datetime | None
    ended_at: dt.datetime | None
    end_reason: EndReason | None
    # Whether it is still running *right now*, computed rather than stored:
    # a share whose instant has passed is over whether or not any sweep has
    # got to it yet, and a client that trusted `ended_at` alone would show a
    # live marker for a share that ended an hour ago.
    is_live: bool
    latest: LocationPointOut | None


class ShareTrackOut(BaseModel):
    """The path so far, oldest first.

    Capped, and the cap is visible: a share that has been running for eight
    hours has thousands of points and no map needs them all. The client draws
    what it is given.
    """

    share: ShareOut
    points: list[LocationPointOut]
    truncated: bool
