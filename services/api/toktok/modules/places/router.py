"""Places: save where you are, list them, forget one.

Four endpoints. A place is a name and a circle, and everything interesting
that happens because of one happens in `obligations` — which is why this is
deliberately a small module of its own rather than a corner of the location
one. It is the only part of the location feature that *stores* a coordinate,
and keeping it separate is what makes that sentence checkable.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from toktok.api.deps import CurrentUserId, DbSession
from toktok.modules.places.schemas import (
    PlaceListResponse,
    PlaceOut,
    SavePlaceRequest,
    UpdatePlaceRequest,
)
from toktok.modules.places.service import PlaceService

router = APIRouter(prefix="/places", tags=["places"])


@router.get("", response_model=PlaceListResponse, summary="Places you have saved")
async def list_places(db: DbSession, user_id: CurrentUserId) -> PlaceListResponse:
    """With a count of the live tasks that fire at each.

    The count is on the row rather than fetched per place, because the only
    thing that needs it is the delete confirmation and that needs all of them
    at once.
    """
    service = PlaceService(db)
    places = await service.for_user(user_id=user_id)
    counts = await service.task_counts(user_id=user_id)
    return PlaceListResponse(
        places=[service.to_out(place, task_count=counts.get(place.id, 0)) for place in places]
    )


@router.post(
    "",
    response_model=PlaceOut,
    status_code=status.HTTP_201_CREATED,
    summary="Save where this phone is",
)
async def save_place(body: SavePlaceRequest, db: DbSession, user_id: CurrentUserId) -> PlaceOut:
    """Home, office, or anything else.

    A second home replaces the first: "home" means one place, and two would
    make every reminder tied to it ambiguous. Custom places have no limit —
    somebody with four chemists needs four.
    """
    service = PlaceService(db)
    place = await service.save(
        user_id=user_id,
        label=body.label,
        kind=body.kind,
        latitude=body.latitude,
        longitude=body.longitude,
        radius_m=body.radius_m,
    )
    return service.to_out(place)


@router.patch("/{place_id}", response_model=PlaceOut, summary="Rename or resize a place")
async def update_place(
    place_id: str, body: UpdatePlaceRequest, db: DbSession, user_id: CurrentUserId
) -> PlaceOut:
    """Not move.

    Moving a place would silently change what every task tied to it means, and
    "my reminder stopped working" is the symptom. Somebody who has moved house
    saves a new Home.
    """
    service = PlaceService(db)
    place = await service.update(
        user_id=user_id, place_id=place_id, label=body.label, radius_m=body.radius_m
    )
    counts = await service.task_counts(user_id=user_id)
    return service.to_out(place, task_count=counts.get(place.id, 0))


@router.delete("/{place_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Forget a place")
async def forget_place(place_id: str, db: DbSession, user_id: CurrentUserId) -> None:
    """Tasks tied to it survive and lose their trigger.

    Deliberately not a cascade — the task is still a real thing somebody
    agreed to, it has just lost the door it was waiting at, and
    `is_ready_to_confirm` is what reports that.
    """
    await PlaceService(db).forget(user_id=user_id, place_id=place_id)
