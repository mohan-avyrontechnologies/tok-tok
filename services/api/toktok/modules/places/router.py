"""Places: save where you are, name one you only mentioned, forget one.

Six endpoints. A place is a name and a circle, and everything interesting
that happens because of one happens in `obligations` — which is why this is
deliberately a small module of its own rather than a corner of the location
one. It is the only part of the location feature that *stores* a coordinate,
and keeping it separate is what makes that sentence checkable.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from toktok.api.deps import CurrentUserId, DbSession

# Imported under its own name rather than as `naming`, which is what the
# resolve endpoint calls its local `PlaceNaming`. The alias looked tidier and
# meant the module was shadowed exactly where it was needed.
from toktok.core import named_places
from toktok.modules.places.naming import PlaceNaming
from toktok.modules.places.schemas import (
    CandidateOut,
    ConfirmPlaceRequest,
    PlaceListResponse,
    PlaceOut,
    ResolvePlaceRequest,
    ResolvePlaceResponse,
    SavePlaceRequest,
    UpdatePlaceRequest,
)
from toktok.modules.places.service import PlaceService
from toktok.providers.interfaces import GeocodingProvider
from toktok.providers.registry import get_geocoding_provider

router = APIRouter(prefix="/places", tags=["places"])

GeocoderDep = Annotated[GeocodingProvider, Depends(get_geocoding_provider)]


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
    "/resolve",
    response_model=ResolvePlaceResponse,
    summary="What does this person mean by this place name?",
)
async def resolve_place(
    body: ResolvePlaceRequest,
    db: DbSession,
    user_id: CurrentUserId,
    geocoder: GeocoderDep,
) -> ResolvePlaceResponse:
    """A name, and either the answer or the question.

    Declared before `/{place_id}` so the matcher cannot read "resolve" as a
    place id — the lesson from `/fences`, which answered 404 for everybody
    for a week because a literal route sat below a parameterised one.

    Three outcomes and the client reads them in order. A `place` means this
    person has already chosen for this name and nothing is asked, which is
    what makes the confirmation one-time. `candidates` is a choice to put in
    front of them. `unavailable` is the geocoder being unreachable, which is
    a different thing from there being no such place: one is worth retrying.
    """
    naming = PlaceNaming(db, geocoder)
    near = (
        (body.latitude, body.longitude)
        if body.latitude is not None and body.longitude is not None
        else None
    )
    found = await naming.resolve(user_id=user_id, said=body.said, near=near)
    service = PlaceService(db)
    counts = await service.task_counts(user_id=user_id) if found.place else {}
    return ResolvePlaceResponse(
        said=found.said,
        place=(
            service.to_out(found.place, task_count=counts.get(found.place.id, 0))
            if found.place
            else None
        ),
        candidates=[
            CandidateOut(
                label=one.label,
                latitude=one.latitude,
                longitude=one.longitude,
                kind=one.kind,
                # How far, when they said where they are. The card shows it,
                # and it is what makes "Aminpur, Utkoor mandal, Narayanpet"
                # visibly the wrong Aminpur rather than merely an unfamiliar
                # district name.
                distance_km=(
                    round(named_places.km_between(near, (one.latitude, one.longitude)), 1)
                    if near is not None
                    else None
                ),
            )
            for one in found.candidates
        ],
        unavailable=found.failed,
    )


@router.post(
    "/mentioned",
    response_model=PlaceOut,
    status_code=status.HTTP_201_CREATED,
    summary="Yes, that one",
)
async def confirm_place(
    body: ConfirmPlaceRequest,
    db: DbSession,
    user_id: CurrentUserId,
    geocoder: GeocoderDep,
) -> PlaceOut:
    """Record which candidate a person picked, and remember it for ever.

    The whole candidate rather than an index into the list they were shown:
    that list came from a cache which may have been refreshed between the
    question and the answer, and an index would then point at a different
    place.

    Not in the Places screen. A mentioned place belongs to the task that
    named it until a second task names it too — see
    `PlaceService.for_user`.
    """
    place = await PlaceNaming(db, geocoder).confirm(
        user_id=user_id,
        said=body.said,
        label=body.label,
        latitude=body.latitude,
        longitude=body.longitude,
        radius_m=body.radius_m,
    )
    service = PlaceService(db)
    counts = await service.task_counts(user_id=user_id)
    return service.to_out(place, task_count=counts.get(place.id, 0))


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
