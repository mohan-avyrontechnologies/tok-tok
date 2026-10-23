"""Saving, listing and forgetting places.

Small on purpose. The interesting rules about a place live elsewhere — the
radius bounds are a constraint on the table, and
what a place *does* is decided by `task_triggers.py` — so this is the part
that owns rows.

## The one rule that is here

A person has at most one home and at most one office. Saving a second
replaces the first rather than adding to it, because "home" is a word that
means one place and two of them would make every reminder tied to it
ambiguous. Custom places have no such limit: somebody with four chemists
needs four.

## And one that arrived with named places

A `mentioned` place — one the product geocoded out of "meet Hari at
Manikonda" — is a real place in every way a fence cares about and is not
listed on the Places screen. See `for_user`, and `modules/places/naming.py`
for how one is created and how it earns promotion.
"""

from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core import named_places as naming
from toktok.core import obligations as machine
from toktok.core.errors import NotFoundError
from toktok.core.ids import new_id
from toktok.db.models import Obligation, Place
from toktok.logging import get_logger
from toktok.modules.places.schemas import PlaceOut

log = get_logger(__name__)

#: The kinds a person may only have one of.
SINGULAR = ("home", "office")


class PlaceService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def save(
        self,
        *,
        user_id: str,
        label: str,
        kind: str,
        latitude: float,
        longitude: float,
        radius_m: int,
    ) -> Place:
        """Store where the phone is, under a name.

        A second `home` replaces the first. Deleted rather than updated, so
        that any task pointing at the old row loses its trigger visibly — the
        foreign key is `SET NULL`, and `is_ready_to_confirm` then reports the
        task as needing a place, which is true. Silently repointing somebody's
        reminders at a new coordinate would be the worse answer: a reminder
        that fires somewhere nobody chose.
        """
        if kind in SINGULAR:
            await self.db.execute(delete(Place).where(Place.user_id == user_id, Place.kind == kind))

        place = Place(
            id=new_id(),
            user_id=user_id,
            label=label.strip()[:64],
            kind=kind,
            latitude=latitude,
            longitude=longitude,
            radius_m=radius_m,
        )
        self.db.add(place)
        await self.db.flush()
        # No coordinates in the log. This is the one table in the product that
        # records where somebody lives.
        log.info("place.saved", place_id=place.id, kind=kind, radius_m=radius_m)
        return place

    async def for_user(self, *, user_id: str, mentioned: bool = False) -> list[Place]:
        """The places this person set up.

        Mentioned places are excluded by default, and that is the whole of
        what makes them a different kind. Manikonda came out of one sentence
        — it is a detail of the task that named it, not something this person
        chose to keep — and a Places screen that filled up with every
        locality anybody said would stop being a list of *their* places. The
        one list somebody curates by hand has to stay short.

        They become visible by being promoted: a place two separate tasks
        name is somewhere this person actually goes, and
        `PlaceNaming.mention` changes its kind to `custom` at that point. So
        the screen grows by evidence rather than by mention.

        `mentioned=True` is for the paths that genuinely need all of them —
        the fence list, which has to watch every place with a live task
        whatever kind it is.
        """
        query = select(Place).where(Place.user_id == user_id)
        if not mentioned:
            query = query.where(Place.kind != naming.MENTIONED)
        rows = await self.db.scalars(query.order_by(Place.created_at))
        return list(rows)

    async def mine(self, *, user_id: str, place_id: str) -> Place:
        place = await self.db.scalar(
            select(Place).where(Place.id == place_id, Place.user_id == user_id)
        )
        if place is None:
            raise NotFoundError("That place does not exist.")
        return place

    async def update(
        self, *, user_id: str, place_id: str, label: str | None, radius_m: int | None
    ) -> Place:
        """Rename or resize. Never move — see `UpdatePlaceRequest`."""
        place = await self.mine(user_id=user_id, place_id=place_id)
        if label is not None:
            place.label = label.strip()[:64]
        if radius_m is not None:
            place.radius_m = radius_m
        await self.db.flush()
        return place

    async def forget(self, *, user_id: str, place_id: str) -> None:
        """Delete it. Tasks tied to it keep existing and lose their trigger.

        `SET NULL` on the foreign key rather than a cascade, decided in the
        migration: the task is still a real thing somebody agreed to, it has
        just lost the door it was waiting at.
        """
        place = await self.mine(user_id=user_id, place_id=place_id)
        await self.db.delete(place)
        await self.db.flush()
        log.info("place.forgotten", place_id=place_id)

    async def task_counts(self, *, user_id: str) -> dict[str, int]:
        """How many live tasks fire at each place.

        One grouped query rather than one per place. Used by the delete
        confirmation: removing a place three reminders depend on should say so
        before it happens.
        """
        rows = await self.db.execute(
            select(Obligation.place_id, func.count())
            .where(
                Obligation.owner_id == user_id,
                Obligation.place_id.is_not(None),
                Obligation.state.in_(tuple(machine.LIVE)),
                Obligation.deleted_at.is_(None),
            )
            .group_by(Obligation.place_id)
        )
        return {place_id: count for place_id, count in rows if place_id}

    def to_out(self, place: Place, *, task_count: int = 0) -> PlaceOut:
        return PlaceOut(
            id=place.id,
            label=place.label,
            kind=place.kind,
            latitude=place.latitude,
            longitude=place.longitude,
            radius_m=place.radius_m,
            created_at=place.created_at,
            task_count=task_count,
        )
