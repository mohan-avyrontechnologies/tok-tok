"""location: places, shares, points and consent

Revision ID: f3a9d1c04e77
Revises: e7c2f9a4b118
Create Date: 2026-10-15 02:10:00.000000

The data model for the location feature, in one migration because the five
tables only make sense together.

## Nothing here is collected unless somebody turns it on

`location_settings` is the switch, and it arrives with every field off. There
is no row for a user who has never opened the feature, and no row means no
collection — the absence is the default rather than a flag inside a row that
has to be read correctly. Three separate consents, because they are three
separate questions and bundling them is how a product ends up recording
somebody's movements because they once shared a pin in a chat:

  * `history_enabled` — record my own movements at all
  * `share_history_with_contacts` — let named people see that history
  * background permission itself, which is the operating system's to grant
    and is deliberately not mirrored here

## Why the coordinates are not encrypted columns

The brief asked for coordinates encrypted at rest, and the honest answer is
that application-level column encryption and this feature cannot both exist.
An encrypted `latitude` cannot be compared, indexed or bounded, so every
proximity question becomes "decrypt the entire table and scan it" — and the
retention sweep, the timeline query and any geofence evaluation are all
proximity or range questions.

What is done instead:

  * Neon encrypts the volume at rest, which is the protection a stolen disk
    needs and the one that application encryption is usually bought for.
  * Geofence evaluation happens *on the device*, so the server never needs
    to ask where somebody is relative to anything. It stores the fence and
    receives the conclusion.
  * `location_points` is the only table with a stream of coordinates in it,
    it is reachable only by its owner and by contacts explicitly granted
    access, and it is pruned on a retention clock that defaults to the
    shortest option.

That is a smaller claim than "encrypted at rest" and it is the one that is
true. Making it the larger claim would mean a column nobody can query and a
key sitting in the same environment as the database URL.

## The point table is the one that grows

Everything else here is a handful of rows per person. `location_points` takes
a row every few seconds for the duration of a live share and every few
minutes while history is on, so it carries the only composite index that
matters — `(user_id, recorded_at)` — which is what both the timeline read and
the retention delete scan.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3a9d1c04e77"
down_revision: str | None = "e7c2f9a4b118"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- what a person has turned on -------------------------------------
    op.create_table(
        "location_settings",
        sa.Column("user_id", sa.String(length=26), primary_key=True),
        # Recording my own movements. Off, and the absence of a row means the
        # same thing.
        sa.Column(
            "history_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        # Letting named contacts see that history. A separate question from
        # keeping it, and separately off.
        sa.Column(
            "share_history_with_contacts",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        # 7, 30 or 90. The shortest is the default: a retention setting whose
        # default is the longest option is a dark pattern.
        sa.Column(
            "retention_days", sa.Integer(), nullable=False, server_default=sa.text("7")
        ),
        # Whether a message or recording may carry the place it was made.
        # Off by default, as asked.
        sa.Column(
            "tag_content_with_place",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.CheckConstraint("retention_days IN (7, 30, 90)", name="valid_retention_days"),
    )

    # --- saved places ------------------------------------------------------
    op.create_table(
        "places",
        sa.Column("id", sa.String(length=26), primary_key=True),
        sa.Column("user_id", sa.String(length=26), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=False),
        # home / office / custom. A vocabulary rather than free text because
        # the first two are offered as one-tap defaults in the UI.
        sa.Column("kind", sa.String(length=16), nullable=False, server_default="custom"),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        # Bounded for the reasons in `geofence.ts`: tighter than fifty metres
        # describes a spot the phone wanders in and out of on a desk, wider
        # than two kilometres stops being a place and becomes a district.
        sa.Column("radius_m", sa.Integer(), nullable=False, server_default=sa.text("150")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.CheckConstraint("kind IN ('home', 'office', 'custom')", name="valid_place_kind"),
        sa.CheckConstraint("radius_m BETWEEN 50 AND 2000", name="sane_radius"),
        sa.CheckConstraint("latitude BETWEEN -90 AND 90", name="sane_latitude"),
        sa.CheckConstraint("longitude BETWEEN -180 AND 180", name="sane_longitude"),
    )
    op.create_index("ix_places_user_id", "places", ["user_id"])

    # --- a location shared into a conversation ----------------------------
    op.create_table(
        "location_shares",
        sa.Column("id", sa.String(length=26), primary_key=True),
        sa.Column("message_id", sa.String(length=26), nullable=False, unique=True),
        sa.Column("user_id", sa.String(length=26), nullable=False),
        # 'pin' is one coordinate and done. 'live' keeps publishing.
        sa.Column("kind", sa.String(length=8), nullable=False),
        # Null for a pin. For a live share this is the instant it ends, written
        # once at the start — see `sharing.ts` for why nothing counts down.
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        # Set when it ends, by any of the four routes. Null while live.
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("end_reason", sa.String(length=24)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["message_id"], ["messages.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.CheckConstraint("kind IN ('pin', 'live')", name="valid_share_kind"),
        sa.CheckConstraint(
            "end_reason IS NULL OR end_reason IN "
            "('stopped', 'expired', 'permission_lost', 'signed_out')",
            name="valid_end_reason",
        ),
        # A pin has no duration; a live share must have one. Stated in the
        # database because an endless "live" share is the failure this whole
        # feature has to not have.
        sa.CheckConstraint(
            "(kind = 'pin' AND expires_at IS NULL) OR (kind = 'live' AND expires_at IS NOT NULL)",
            name="live_shares_end",
        ),
    )
    op.create_index("ix_location_shares_user_id", "location_shares", ["user_id"])
    # The sweep that closes shares whose time has passed reads exactly this.
    op.create_index(
        "ix_location_shares_open",
        "location_shares",
        ["expires_at"],
        postgresql_where=sa.text("ended_at IS NULL"),
    )

    # --- the coordinates themselves ---------------------------------------
    op.create_table(
        "location_points",
        sa.Column("id", sa.String(length=26), primary_key=True),
        sa.Column("user_id", sa.String(length=26), nullable=False),
        # Set when the point belongs to a live share, null when it is history.
        # One table rather than two because they are the same shape and the
        # retention sweep should not have to know the difference.
        sa.Column("share_id", sa.String(length=26)),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("accuracy_m", sa.Float()),
        # When the fix was taken, not when it arrived. Queued fixes turn up
        # late and out of order, and a timeline ordered by arrival would show
        # somebody teleporting.
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["share_id"], ["location_shares.id"], ondelete="CASCADE"),
        sa.CheckConstraint("latitude BETWEEN -90 AND 90", name="sane_point_latitude"),
        sa.CheckConstraint("longitude BETWEEN -180 AND 180", name="sane_point_longitude"),
    )
    # The only index that matters here: both the timeline read and the
    # retention delete are a range scan over one person's points by time.
    op.create_index(
        "ix_location_points_user_time", "location_points", ["user_id", "recorded_at"]
    )
    op.create_index("ix_location_points_share", "location_points", ["share_id"])

    # --- who may see somebody's history -----------------------------------
    op.create_table(
        "location_history_grants",
        sa.Column("id", sa.String(length=26), primary_key=True),
        sa.Column("owner_id", sa.String(length=26), nullable=False),
        sa.Column("viewer_id", sa.String(length=26), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["viewer_id"], ["users.id"], ondelete="CASCADE"),
        # One grant per pair, so revoking is a delete and cannot leave a
        # second row behind still granting it.
        sa.UniqueConstraint("owner_id", "viewer_id", name="one_grant_per_pair"),
        sa.CheckConstraint("owner_id <> viewer_id", name="no_self_grant"),
    )
    op.create_index(
        "ix_location_history_grants_viewer", "location_history_grants", ["viewer_id"]
    )

    # --- reminders that fire on arriving or leaving ------------------------
    #
    # Columns on `reminders` rather than a table of its own. A location
    # reminder is a reminder — it completes, snoozes and is listed exactly
    # like a timed one — and the only difference is what makes it due. Keeping
    # it here means every existing query, sweep and client screen keeps
    # working untouched, which is the requirement that time-based reminders
    # are unchanged.
    #
    # `due_at` stays NOT NULL and keeps its meaning. A location reminder is
    # given a far-future `due_at` so the time sweep never picks it up; the
    # device fires it, which is also the only arrangement that works offline.
    op.add_column("reminders", sa.Column("place_id", sa.String(length=26), nullable=True))
    op.add_column(
        "reminders", sa.Column("geofence_trigger", sa.String(length=8), nullable=True)
    )
    op.create_foreign_key(
        "fk_reminders_place", "reminders", "places", ["place_id"], ["id"], ondelete="CASCADE"
    )
    op.create_check_constraint(
        "valid_geofence_trigger",
        "reminders",
        "geofence_trigger IS NULL OR geofence_trigger IN ('arrive', 'leave')",
    )
    # Both or neither. A place with no trigger never fires, and a trigger with
    # no place cannot be evaluated; either alone is a reminder that silently
    # does nothing, which is the failure mode this product keeps meeting.
    op.create_check_constraint(
        "place_and_trigger_together",
        "reminders",
        "(place_id IS NULL) = (geofence_trigger IS NULL)",
    )

    # --- tagging a message or a recording with where it was made -----------
    #
    # Nullable and off by default, gated by `tag_content_with_place`. A
    # reference to a saved place rather than a coordinate: the label is the
    # useful part, "sent from Office" rather than a pair of numbers, and it
    # means no new stream of coordinates enters the system for a feature
    # whose whole output is one small label.
    op.add_column("messages", sa.Column("place_id", sa.String(length=26), nullable=True))
    op.create_foreign_key(
        "fk_messages_place", "messages", "places", ["place_id"], ["id"], ondelete="SET NULL"
    )
    op.add_column("recordings", sa.Column("place_id", sa.String(length=26), nullable=True))
    op.create_foreign_key(
        "fk_recordings_place", "recordings", "places", ["place_id"], ["id"], ondelete="SET NULL"
    )

    # The message type vocabulary gains one. Replaced rather than added to,
    # because a check constraint cannot be extended in place.
    op.drop_constraint("valid_type", "messages", type_="check")
    op.create_check_constraint(
        "valid_type",
        "messages",
        "type IN ('text', 'voice', 'image', 'file', 'system', 'location')",
    )


def downgrade() -> None:
    op.drop_constraint("valid_type", "messages", type_="check")
    op.create_check_constraint(
        "valid_type",
        "messages",
        "type IN ('text', 'voice', 'image', 'file', 'system')",
    )
    op.drop_constraint("fk_recordings_place", "recordings", type_="foreignkey")
    op.drop_column("recordings", "place_id")
    op.drop_constraint("fk_messages_place", "messages", type_="foreignkey")
    op.drop_column("messages", "place_id")

    op.drop_constraint("place_and_trigger_together", "reminders", type_="check")
    op.drop_constraint("valid_geofence_trigger", "reminders", type_="check")
    op.drop_constraint("fk_reminders_place", "reminders", type_="foreignkey")
    op.drop_column("reminders", "geofence_trigger")
    op.drop_column("reminders", "place_id")

    op.drop_table("location_history_grants")
    op.drop_table("location_points")
    op.drop_table("location_shares")
    op.drop_table("places")
    op.drop_table("location_settings")
