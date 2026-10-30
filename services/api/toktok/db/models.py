"""The schema.

One module rather than one file per table: the whole data model fits on a
couple of screens and reads better as a single narrative, and Alembic gets a
single import target. Split it when it stops fitting.

Presence and typing state deliberately do not appear here — they live in
Redis with a TTL, because writing them to Postgres at chat frequency would
be the first thing to fall over.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from toktok.core import person_names
from toktok.core.ids import ID_LENGTH
from toktok.db.base import Base, TimestampMixin, id_column

# Matches the default embedding width we generate in P7. Changing this is a
# migration plus a re-embed, so it is a constant rather than a setting.
EMBEDDING_DIM = 1536


# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------
class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[str] = id_column()
    email: Mapped[str | None] = mapped_column(String(320), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(32), unique=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    preferred_language: Mapped[str] = mapped_column(String(16), default="en-IN")
    # IANA zone name. Reminders are the first feature that needs to know what
    # "tomorrow at 10 AM" means for *this* person: the instant is stored in
    # UTC, but the rule it came from is only meaningful in a zone, and a
    # recurring 9 AM has to stay at 9 AM when the offset moves under it.
    # Clients send their own zone on sign-in; this is the fallback and the
    # value the worker uses when it recomputes the next occurrence.
    # server_default as well as default: the column was added to a populated
    # table, so the database needs its own answer for the rows that predate
    # it, and declaring it here is what keeps `alembic check` clean.
    timezone: Mapped[str] = mapped_column(
        String(64), default="Asia/Kolkata", server_default="Asia/Kolkata", nullable=False
    )
    # One axis for job title and privilege alike — see core.permissions for
    # why. Indexed because the admin dashboard filters on it.
    platform_role: Mapped[str] = mapped_column(String(16), default="user", index=True)
    # Free text rather than a table of departments: an organisation renames
    # and reshapes these constantly, and a foreign key would turn "we are
    # calling it Platform now" into a migration. Indexed for the filter.
    department: Mapped[str | None] = mapped_column(String(64), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_seen_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    # --- what this person wants to be told, and when ---
    #
    # On `users` rather than a preferences table of its own. There is one row
    # per person either way, every read of them happens alongside a read of
    # the user, and a second table would be a join on every notification
    # decision for no benefit. If this grows past a dozen columns it earns its
    # own table; six is not that.
    #
    # Every default reproduces the behaviour that was hardcoded before it, so
    # adding these changes nothing for anybody until they say otherwise.
    # `server_default` as well as `default`, for the reason `timezone` above
    # documents: the columns arrive on a populated table.

    # Whether the quiet window applies at all. Off ignores the hours below
    # rather than resetting them, so turning it back on restores the window
    # this person chose rather than one we would have guessed.
    quiet_hours_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    # Local hours, in this user's own `timezone`. 21 and 8 are the values
    # `core.obligations.Policy` has always used; they are per person now.
    quiet_start_hour: Mapped[int] = mapped_column(
        Integer, default=21, server_default="21", nullable=False
    )
    quiet_end_hour: Mapped[int] = mapped_column(
        Integer, default=8, server_default="8", nullable=False
    )
    # Push to this person's devices at all. Distinct from having no device
    # registered: this is a decision and that is a circumstance, and a client
    # saying "notifications are off" needs to tell them apart.
    notify_push: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    # Being chased about commitments specifically. Separate from `notify_push`
    # because "tell me when a message arrives but stop nagging me about tasks"
    # is a position people actually hold, and the obligation engine is the
    # half most likely to be experienced as nagging.
    notify_obligations: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    #: When a task with no time and no place starts asking.
    #:
    #: One of `obligations.OPEN_TASK_CHOICES`. Such a task used to say nothing
    #: for ever, which is the one failure a reminder product cannot have:
    #: "call the bank" with no "when" is still something somebody wanted
    #: reminding of, and silence decided otherwise on their behalf.
    #:
    #: A string rather than a number of minutes. The useful answers are a
    #: short list, and a minutes field invites somebody to type 2, get
    #: pestered, and turn the whole feature off.
    #:
    #: Read through `obligations.open_task_delay`, which coerces anything
    #: unrecognised to the default rather than refusing it — an unreadable
    #: value must not resolve to silence, because silence is the bug.
    open_task_reminders: Mapped[str] = mapped_column(
        String(16), default="after_1h", server_default="after_1h", nullable=False
    )
    #: How long somebody gets to answer a question before both people hear
    #: about it.
    #:
    #: One of `obligations.DELAY_CHOICES`, same vocabulary as
    #: `open_task_reminders` and a different default — four hours rather than
    #: one. An open task is a note to yourself and an hour of quiet is
    #: politeness; an unanswered question is somebody *else* being chased,
    #: and four hours is about the span in which a normal conversation
    #: answers itself.
    #:
    #: The asker's setting, not the awaited person's. It is the asker who
    #: decides how long they are willing to wait before saying anything, and
    #: reading it off the person being chased would let them turn off their
    #: own chasing.
    reply_wait: Mapped[str] = mapped_column(
        String(16), default="after_4h", server_default="after_4h", nullable=False
    )
    # What language a recording's summary comes back in. NULL means "whatever
    # `preferred_language` is", which is today's behaviour — not a second copy
    # of it, because somebody who changes their interface language should not
    # have to remember to change this too.
    default_recording_language: Mapped[str | None] = mapped_column(String(16))
    # Whether work messages are announced by name and read out loud.
    #
    # Defaults on, which is the uncomfortable half of the decision. The
    # announcement replaces the notification *title* — "Hey Uday, you got a
    # meeting message" above the message itself — so with it off nothing is
    # lost but a personalised line, and with it on a phone can speak. Off by
    # default would make the feature one nobody finds; the sound is gated
    # again on the device by the notification channel, which is where Do Not
    # Disturb and the system volume already live.
    announce_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    # Which categories they kept. NULL means "has not chosen", which reads as
    # all of the announcing ones — distinct from `[]`, which is somebody who
    # deliberately kept none and should hear nothing.
    announce_categories: Mapped[list[str] | None] = mapped_column(JSONB)

    profile: Mapped[Profile | None] = relationship(back_populates="user", uselist=False)

    __table_args__ = (
        CheckConstraint(
            "email IS NOT NULL OR phone IS NOT NULL",
            name="identity_present",
        ),
        # The four, spelled out. `open_task_delay` coerces an unknown value
        # on read, which protects the application from a stale row; this
        # protects the row from being written wrong in the first place, so a
        # typo fails loudly rather than reverting quietly to the default.
        CheckConstraint(
            "open_task_reminders IN ('immediately', 'after_1h', 'after_4h', 'when_i_ask')",
            name="open_task_reminders_known",
        ),
        CheckConstraint(
            "reply_wait IN ('immediately', 'after_1h', 'after_4h', 'when_i_ask')",
            name="reply_wait_known",
        ),
        # Hours, not instants. Checked in the database as well as in the schema
        # because the sweep reads these to decide whether to stay quiet, and a
        # 25 that arrived by any other route would make `is_quiet` wrong for
        # one person in a way nothing would ever report.
        CheckConstraint(
            "quiet_start_hour >= 0 AND quiet_start_hour <= 23",
            name="quiet_start_hour_is_an_hour",
        ),
        CheckConstraint(
            "quiet_end_hour >= 0 AND quiet_end_hour <= 23",
            name="quiet_end_hour_is_an_hour",
        ),
    )


class Profile(Base, TimestampMixin):
    __tablename__ = "profiles"

    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    #: What a row, a notification and a picker chip say. Always the first
    #: name — see `core/person_names.py`.
    #:
    #: Still stored rather than derived, because every read of it is a read
    #: of *this* column: forty call sites, a trigram index, and an admin
    #: search. Written only by `person_names.display_from`, so the two
    #: cannot drift.
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    #: The name as its owner gave it, in the two halves it was given in.
    #:
    #: `last_name` is nullable and that is deliberate, twice over: a person
    #: with one name has one name, and a row migrated from a `display_name`
    #: with no space in it has nothing to put there. An empty string would
    #: make "no last name" and "a last name we never had" the same value.
    #:
    #: The full name is not a column. See `person_names.full_name` for why —
    #: a third copy is the one that goes stale.
    first_name: Mapped[str] = mapped_column(String(60), nullable=False, server_default="")
    last_name: Mapped[str | None] = mapped_column(String(60))
    #: When this person last confirmed the two halves are right.
    #:
    #: Null means they have never been asked, which is true of every account
    #: that predates the split — the migration guessed by cutting
    #: `display_name` at its first space, and a guess that nobody has checked
    #: should not pass for a fact. The client asks once, and only while this
    #: is null.
    #:
    #: It matters because the full name is a *matching* surface now. A wrong
    #: split does not merely look odd: it is what the product compares two
    #: Haris with, so an unchecked guess is a disambiguator built on a coin
    #: toss.
    names_confirmed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # Alternate spellings and transliterations of the display name. This is the
    # column the voice recipient resolver leans on hardest: "Abhilash" spoken in
    # Telugu will never match a Latin-stored name on equality.
    name_variants: Mapped[list[str]] = mapped_column(
        ARRAY(String(120)), default=list, nullable=False
    )
    avatar_url: Mapped[str | None] = mapped_column(String(1024))
    status_text: Mapped[str | None] = mapped_column(String(255))

    user: Mapped[User] = relationship(back_populates="profile")

    @property
    def full_name(self) -> str:
        """Both halves, for telling two people with one first name apart.

        A property rather than a column — see `person_names.full_name`. Read
        by the resolver as a matching surface and by the "which one?" picker
        as its label, which are the two places the second half earns its
        keep.
        """
        return person_names.full_name(self.first_name, self.last_name)

    __table_args__ = (
        # Trigram index over the spoken-name surface, for fuzzy resolution.
        Index(
            "ix_profiles_display_name_trgm",
            "display_name",
            postgresql_using="gin",
            postgresql_ops={"display_name": "gin_trgm_ops"},
        ),
    )


class RefreshToken(Base, TimestampMixin):
    """Rotating refresh tokens.

    Stored hashed, one row per issued token, revoked on use. ``replaced_by``
    makes reuse detectable: if a token that was already rotated comes back,
    the whole chain is compromised and gets revoked.
    """

    __tablename__ = "refresh_tokens"

    id: Mapped[str] = id_column()
    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by_id: Mapped[str | None] = mapped_column(String(ID_LENGTH))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    ip_address: Mapped[str | None] = mapped_column(String(64))


class PasswordReset(Base, TimestampMixin):
    """A single-use ticket to choose a new password.

    Stored hashed, exactly like a refresh token and for the same reason: a
    leaked database should not hand out working reset links. The raw value
    exists only in the URL the admin passes on.

    Kept after use rather than deleted — ``used_at`` is what lets a replayed
    link be recognised as replayed instead of merely unknown, and what
    answers "who reset this account, and when" afterwards.
    """

    __tablename__ = "password_resets"

    id: Mapped[str] = id_column()
    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # Which administrator issued it. SET NULL rather than CASCADE: the record
    # of a reset outlives the account of whoever performed it.
    issued_by_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="SET NULL")
    )


class Contact(Base, TimestampMixin):
    """The address book voice routing resolves against."""

    __tablename__ = "contacts"

    id: Mapped[str] = id_column()
    owner_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    contact_user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: What the owner calls them, shown instead of their own display name.
    nickname: Mapped[str | None] = mapped_column(String(120))
    #: The other things the owner might *say* when they mean this person.
    #:
    #: Separate from `nickname`, which is a label — one string, rendered in
    #: pickers and the speaker sheet. These are matching surfaces, and there
    #: are usually several: "Hari anna", "Hari from office", "the Hyderabad
    #: Hari". One column could not be both, because a label has to be a
    #: single value and a matcher has to be a list.
    #:
    #: They exist because they are the only thing that can settle a genuine
    #: namesake. Two people called Hari with no distinguishing surname on
    #: record are an unanswerable question every single time it is asked —
    #: unless the person who knows them has written down what they call each
    #: one. `Profile.name_variants` cannot do this job: those belong to the
    #: person named, and this is about what *this* owner says.
    aliases: Mapped[list[str]] = mapped_column(
        ARRAY(String(120)), default=list, nullable=False, server_default="{}"
    )
    # Recency/frequency prior for the resolver: who this user actually talks to.
    interaction_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    last_interaction_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("owner_id", "contact_user_id", name="uq_contacts_owner_contact"),
    )


class NamePick(Base, TimestampMixin):
    """ "When I say Hari, I mean this Hari." Asked once, remembered after.

    The point of the whole same-name feature. Refusing to guess between two
    Haris is right, and asking every single time would be worse than
    guessing — a product that asks the same question for ever has not
    learned anything, and the tenth time it asks, the honest reading is that
    it is not listening.

    So the answer is kept, per person and per name. `said_key` is the
    normalised form of what was said, so "hari", "Hari" and "Hari " are one
    question rather than three.

    ## Per owner, deliberately

    Who *I* mean by "Hari" is not who anybody else means. This is scoped to
    the person who answered, and a second person saying "Hari" gets asked
    their own version of the question.

    ## Overwritable, and that matters

    One row per (owner, name), replaced when they pick again. People change
    which Hari they mostly mean, and a remembered pick that could never be
    corrected would be worse than no memory at all — it would be a wrong
    guess with the authority of an answer. Correcting it is the same tap as
    making it: pick somebody else on the next row and this updates.
    """

    __tablename__ = "name_picks"

    id: Mapped[str] = id_column()
    owner_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: What was said, normalised by `resolver.normalise`.
    said_key: Mapped[str] = mapped_column(String(120), nullable=False)
    #: Who they meant. `CASCADE`, because a remembered pick pointing at a
    #: deleted account is an answer that would resolve to nobody — and the
    #: right behaviour then is to ask again, which is what its absence does.
    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )

    __table_args__ = (UniqueConstraint("owner_id", "said_key", name="uq_name_picks_owner_said"),)


# ---------------------------------------------------------------------------
# Conversations and messages
# ---------------------------------------------------------------------------
class Conversation(Base, TimestampMixin):
    __tablename__ = "conversations"

    id: Mapped[str] = id_column()
    type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    # For a direct conversation, the two member ids sorted and joined. A unique
    # index on it is what makes "open the chat with Uday" idempotent: two
    # simultaneous opens collide on the constraint instead of quietly creating
    # two conversations that then diverge. NULL for groups.
    direct_key: Mapped[str | None] = mapped_column(String(56), unique=True)
    title: Mapped[str | None] = mapped_column(String(160))
    # What the group is for. Shown in the admin dashboard and the group panel;
    # NULL for directs, which have no name either.
    description: Mapped[str | None] = mapped_column(Text)
    avatar_url: Mapped[str | None] = mapped_column(String(1024))
    created_by_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Whether Tok-Tok reads this conversation for commitments — questions
    # somebody is waiting on, promises with a deadline.
    #
    # Three-valued on purpose. NULL means "whatever the default is for this
    # kind of conversation", which is on for a direct chat and off for a
    # group: a group is where a casual aside becomes a tracked commitment in
    # front of other people, and that should be asked for rather than
    # assumed. True and False are somebody's explicit choice and outrank the
    # default forever.
    #
    # A plain boolean with a default would have frozen today's policy into
    # every row ever written, and changing it later would mean guessing which
    # values were chosen and which were merely inherited.
    assist_enabled: Mapped[bool | None] = mapped_column(Boolean)

    # Monotonic counter handed out to messages. Lives here so assigning a
    # sequence is one row lock rather than a scan of the messages table.
    last_seq: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    last_message_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), index=True)

    members: Mapped[list[ConversationMember]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("type IN ('direct', 'group')", name="valid_type"),
        Index(
            "ix_conversations_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
    )


class ConversationMember(Base, TimestampMixin):
    __tablename__ = "conversation_members"

    conversation_id: Mapped[str] = mapped_column(
        String(ID_LENGTH),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(16), default="member", nullable=False)
    muted_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_read_seq: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    last_delivered_seq: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    joined_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    conversation: Mapped[Conversation] = relationship(back_populates="members")

    __table_args__ = (
        CheckConstraint("role IN ('owner', 'admin', 'member')", name="valid_role"),
        Index("ix_conversation_members_user_archived", "user_id", "archived"),
    )


class Message(Base, TimestampMixin):
    __tablename__ = "messages"

    # Client-generated ULID. The client mints it, renders optimistically, and
    # retries with the same value — which is what makes send idempotent.
    id: Mapped[str] = mapped_column(String(ID_LENGTH), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    sender_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    reply_to_id: Mapped[str | None] = mapped_column(String(ID_LENGTH))
    # Optional, off by default, and gated by `tag_content_with_place`. A
    # reference to a saved place rather than a coordinate: the label is the
    # useful part — "sent from Office" rather than a pair of numbers — and it
    # means no new stream of coordinates enters the system for a feature whose
    # whole output is one small label.
    place_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("places.id", ondelete="SET NULL")
    )
    # The language `body` is written in, so every other reader can be shown it
    # in theirs. For a voice message it is what the recogniser heard, which
    # beats any setting — somebody reading Tok-Tok in English may still say a
    # sentence in Telugu. For a typed message it is the sender's own language
    # preference, which is the best available claim and the one the product
    # decided should drive this.
    #
    # Nullable, and NULL means "nobody declared one" rather than English. Every
    # row written before this column existed is in that state, and the
    # translator detects the source for them exactly as it always did. The
    # value of declaring it is the case that needs no model at all: a message
    # already in the reader's language.
    language: Mapped[str | None] = mapped_column(String(16))
    # What was actually said, when `body` is a rendering of it rather than
    # the thing itself.
    #
    # Only voice messages have these. A spoken message is stored canonically
    # in English — one agreed original, so every other language is produced
    # from the same text rather than each reader getting a translation of a
    # translation — and this is the sentence the person really spoke.
    #
    # Null for everything typed, and that is not a gap. Somebody who types in
    # Telugu already has their own words in `body`; copying them here would
    # make the column mean two different things, and `original_body IS NOT
    # NULL` is precisely the question both the API and the translation worker
    # need to ask: is the stored body a rendering?
    original_body: Mapped[str | None] = mapped_column(Text)
    original_language: Mapped[str | None] = mapped_column(String(16))
    # Set when this message was delivered by the AI router rather than typed.
    routing_id: Mapped[str | None] = mapped_column(String(ID_LENGTH), index=True)
    # Payload for type='system': {"event": "member_added", "actor": id,
    # "targets": [...]}. Structured rather than a rendered sentence, because
    # "Abhilash added Uday" cannot be shown in Telugu to a Telugu reader if
    # the server already baked it into English.
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    # What this message is about, from `core.announcements.CATEGORIES`.
    #
    # NULL until the classifier has run, and NULL for ever on the messages it
    # never looks at — system notices, empty bodies, attachments with no
    # text. The column is therefore three-valued in practice: a category, or
    # "not classified", or "nothing to classify". All three render as no
    # label, which is the right answer for each.
    #
    # Written once and read many times. It is also the cache: the job that
    # classifies checks this column first, so a retried delivery does not pay
    # for a second model call, and an edited message keeps the label its
    # original wording earned until something re-runs it.
    category: Mapped[str | None] = mapped_column(String(16))
    edited_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("type IN ('text', 'voice', 'image', 'file', 'system')", name="valid_type"),
        UniqueConstraint("conversation_id", "seq", name="uq_messages_conversation_seq"),
        # The sync query: everything after a client's last known sequence.
        Index("ix_messages_conversation_seq_desc", "conversation_id", "seq"),
    )


class Attachment(Base, TimestampMixin):
    __tablename__ = "attachments"

    id: Mapped[str] = id_column()
    message_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    original_filename: Mapped[str | None] = mapped_column(String(255))
    # Width/height for images, page count for documents, and so on.
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)

    __table_args__ = (CheckConstraint("kind IN ('image', 'audio', 'document')", name="valid_kind"),)


class VoiceNote(Base, TimestampMixin):
    __tablename__ = "voice_notes"

    message_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    # Downsampled amplitude peaks, so the client draws the waveform without
    # decoding the audio first.
    waveform_peaks: Mapped[list[float]] = mapped_column(ARRAY(Float), default=list, nullable=False)
    transcript: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(16))
    confidence: Mapped[float | None] = mapped_column(Float)
    transcribed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


# A per-message receipts table was in the original design. Watermarks on
# conversation_members replace it: a conversation is linear, so "read up to
# seq N" carries exactly the same information as a row per message, in one
# row per member instead of members x messages. It also makes catching up
# after a week one event rather than a thousand.


class MessageTranslation(Base, TimestampMixin):
    """A message rendered in another language.

    Cached because translation is paid for per call and a group message gets
    opened by everyone in the group. The composite key means the same message
    can only ever hold one translation per language.
    """

    __tablename__ = "message_translations"

    message_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    language: Mapped[str] = mapped_column(String(16), primary_key=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # What the source turned out to be. A message typed in Telugu is not
    # tagged as Telugu; it is just text, and the provider tells us after.
    source_language: Mapped[str | None] = mapped_column(String(16))
    provider: Mapped[str] = mapped_column(String(32), nullable=False)


class ConversationInvite(Base, TimestampMixin):
    """A shareable link that admits someone to a group.

    Deliberately bounded on three axes — expiry, use count, and revocation —
    because a link that is forwarded once lives forever otherwise, and a
    group has no way to un-share it.
    """

    __tablename__ = "conversation_invites"

    id: Mapped[str] = id_column()
    conversation_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    # High-entropy and unguessable: this is the only thing standing between a
    # stranger and the group's messages.
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_by_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="SET NULL")
    )
    expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    max_uses: Mapped[int | None] = mapped_column(Integer)
    uses: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------------------
# Documents (P7)
# ---------------------------------------------------------------------------
class Document(Base, TimestampMixin):
    """A file somebody asked questions about.

    Two ways one arrives, and the difference is `attachment_id`.

    A document that came from a *message* has an attachment: the file is in
    object storage, the thread shows it, and ownership follows the
    conversation it was sent to.

    A document uploaded *directly* has none. Its text, chunks and vectors are
    stored; the original bytes are not kept. That is deliberate rather than a
    shortcut — answering questions needs the text and the embeddings, and
    holding a copy of every PDF anybody ever asked about is a storage bill
    and a disclosure risk in exchange for a re-download nobody asked for. It
    does mean the file cannot be re-chunked later without being uploaded
    again, which is the honest cost.

    `owner_id` exists because of that second shape: with no attachment there
    is no message and no conversation to inherit ownership from, and a
    document nobody owns is a document everybody can read.
    """

    __tablename__ = "documents"

    id: Mapped[str] = id_column()
    owner_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # NULL for a direct upload. Set when the document came from a message,
    # in which case the file itself is in object storage.
    attachment_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("attachments.id", ondelete="CASCADE"), unique=True
    )
    # What the person called it. Without an attachment there is no other
    # record of the name, and "document 01JQ..." is not something anybody can
    # pick out of a list.
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    # Written once, when the text is first read. Shown on the card so the
    # list says what each document is rather than only what it is called.
    summary: Mapped[str | None] = mapped_column(Text)
    # What would matter a week later, and the specific values the document
    # states — names, dates, amounts, account and reference numbers.
    #
    # JSONB beside the row rather than tables of their own: nothing queries a
    # detail on its own, nothing joins them across documents, and they are
    # only ever read *with* the document they came from. Two tables that
    # always have to be joined back together are two tables too many.
    key_points: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    details: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    # Whether the document was longer than the extraction budget.
    #
    # The difference between "this document states no account number" and "we
    # stopped reading before we reached one". Without it an empty `details`
    # says the first while sometimes meaning the second, which is the kind of
    # quiet wrongness somebody acts on.
    details_partial: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # What was identified in a photograph, when its subject is a product.
    #
    # NULL for everything else — a page, a screenshot, a spreadsheet — and
    # NULL rather than an empty object, so "no product in this image" and
    # "this image was read before identification existed" are the same
    # answer, which is the honest one: neither has an identification.
    #
    # JSONB for the reason `key_points` and `details` are: nothing queries a
    # field of it on its own, nothing joins it across documents, and it is
    # only ever read with the document it belongs to. A `products` table
    # would be a join on every follow-up question for no benefit.
    product: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    page_count: Mapped[int | None] = mapped_column(Integer)
    extracted_text: Mapped[str | None] = mapped_column(Text)
    ocr_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    language: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False, index=True)
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processing', 'ready', 'failed')", name="valid_status"
        ),
    )


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[str] = id_column()
    document_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))

    __table_args__ = (
        UniqueConstraint("document_id", "ordinal", name="uq_document_chunks_doc_ordinal"),
        # HNSW over cosine distance — the index P7's grounded answers query.
        Index(
            "ix_document_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )


class DocumentQuestion(Base, TimestampMixin):
    """One question somebody asked a document, and what came back.

    ## Why `user_id` is not merely an author column

    It is the access rule. Phase 6 decided that questions stay private to the
    person who asked, including in a group where several members can all open
    the same attachment — "what is the settlement amount on this" is not
    something the thread is entitled to.

    Until now that was achieved by storing nothing at all, which is airtight
    and also means the history is gone the moment a screen unmounts. Keeping
    it costs a row, so the privacy has to be enforced rather than implied:
    every read filters on `user_id`, and two people asking the same document
    the same question get two rows and never see each other's.

    ## Why the answer is copied in rather than referenced

    `answer` and `quotes` are what the model said *at the time*, stored flat.
    Re-deriving them later from the chunks would be cheaper in bytes and
    wrong in substance: the document can be re-read, the chunking can change,
    and an answer that silently rewrites itself is not a record of anything.
    """

    __tablename__ = "document_questions"

    id: Mapped[str] = id_column()
    document_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    # CASCADE: a deleted account takes its questions with it. They are
    # personal to it by definition, and there is nobody left to read them.
    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    # NULL when the document did not answer. Distinct from an empty string,
    # which would be a model that answered with nothing.
    answer: Mapped[str | None] = mapped_column(Text)
    # Whether the document said. `found: false` is an ordinary outcome, not a
    # failure, and the stored row has to be able to say so — otherwise a
    # reloaded history turns every "this file does not say" into a blank.
    found: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # The passages the answer was drawn from, as shown at the time.
    quotes: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    # Whether this answer came from a live web search rather than from the
    # document. Stored because the two must not be confused on reload: a
    # looked-up price is true as of a date, and redrawing it as though the
    # file had said it is the remembered-price failure arriving by the back
    # door.
    grounded: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Where a grounded answer came from. Kept for the same reason the answer
    # is: a price with no source is not checkable, and a history that drops
    # the sources turns a cited figure into a bare assertion.
    citations: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, default=list, server_default="'[]'::jsonb", nullable=False
    )

    __table_args__ = (
        # The only query there is: this person's questions about this
        # document, oldest first. Composite and in this order because
        # `user_id` alone would scan every document somebody ever asked
        # about, and the filter is never on document alone — that would be
        # the privacy leak.
        Index("ix_document_questions_doc_user", "document_id", "user_id", "created_at"),
    )


# ---------------------------------------------------------------------------
# AI routing (P5) — the audit surface that makes accuracy measurable
# ---------------------------------------------------------------------------
class AiRouting(Base, TimestampMixin):
    __tablename__ = "ai_routings"

    id: Mapped[str] = id_column()
    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    source_attachment_id: Mapped[str | None] = mapped_column(String(ID_LENGTH))
    transcript: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(16))
    intent: Mapped[str | None] = mapped_column(String(32))
    message_body: Mapped[str | None] = mapped_column(Text)
    # The same message in the words it was spoken in, when those differ.
    # Kept on the routing row as well as on the message because this is the
    # audit record of what the model was given and what it produced — and the
    # two legitimately diverge, since the message can be edited before it is
    # sent.
    message_body_original: Mapped[str | None] = mapped_column(Text)
    # Every candidate the resolver scored, with its per-signal breakdown.
    # Keeping the losers is what lets us debug a misroute after the fact.
    candidates: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    chosen_ids: Mapped[list[str]] = mapped_column(
        ARRAY(String(ID_LENGTH)), default=list, nullable=False
    )
    confidence: Mapped[float | None] = mapped_column(Float)
    # False means we auto-sent on confidence; True means a human confirmed.
    confirmed_by_user: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # 32, not 16: "awaiting_confirmation" is 21 characters. The check
    # constraint below permitted a value the column could not hold.
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'awaiting_confirmation', 'sent', 'cancelled', 'failed')",
            name="valid_status",
        ),
    )


# ---------------------------------------------------------------------------
# Reminders — the same understand-then-confirm pipeline, pointed at a clock
# ---------------------------------------------------------------------------
class Reminder(Base, TimestampMixin):
    """One thing a person asked to be reminded about.

    ``due_at`` is always the **next** firing as a UTC instant, for both
    one-offs and repeats. Storing the next instant rather than a list of
    future ones is what keeps the sweep a single indexed range scan
    (``status='pending' AND due_at <= now``) no matter how many reminders
    recur forever, and it means editing a repeating reminder touches one row.

    The recurrence rule is kept beside it in pieces rather than as an RFC-5545
    string: the fields are what the worker actually reads, and a parsed
    representation cannot drift from its own serialisation.
    """

    __tablename__ = "reminders"

    id: Mapped[str] = id_column()
    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # English, always — the same guarantee the routing pipeline makes. A
    # reminder created by speaking Telugu is stored and shown in English,
    # because that is what the recogniser returns and there is no
    # regional-language field here to leak.
    title: Mapped[str] = mapped_column(Text, nullable=False)
    due_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # The zone the rule is expressed in, copied from the user at creation.
    # Kept on the row rather than read from the user each time: someone who
    # moves to another country should not silently have every existing
    # reminder shift by five and a half hours.
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)

    # No index=True: the two composite indexes below both lead with a column
    # that makes a standalone status index redundant, and an extra index on a
    # four-value column is write cost for nothing.
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)

    # Removed from every list, and still here. See the note on
    # `Obligation.deleted_at`: cancelling and deleting are different acts, and
    # a deleted completed reminder is still a thing somebody did.
    deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    # What kind of thing this is, which is *not* the same question as what it
    # does. Every type fires the same way; the type says where it came from
    # and what the app should do around it — a `reply_required` closes itself
    # when a reply arrives, a `promise` belongs to one person and is chased by
    # another. The engine that acts on those differences does not exist yet;
    # the column does, so nothing has to be backfilled later from a guess.
    #
    # `recurring` overlaps with `freq`, deliberately and uncomfortably: a row
    # with `freq` set already *is* recurring, so the two can disagree. `freq`
    # remains the only thing the scheduler reads — nothing anywhere branches
    # on `type == 'recurring'` — but it is worth knowing the redundancy is
    # there rather than discovering it when they drift.
    type: Mapped[str] = mapped_column(String(16), default="personal", nullable=False)

    # --- recurrence. NULL freq means this fires once. ---
    freq: Mapped[str | None] = mapped_column(String(16))
    interval: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # 0 = Monday, matching datetime.weekday(). Empty for daily and monthly.
    by_weekday: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list, nullable=False)
    by_monthday: Mapped[int | None] = mapped_column(Integer)
    at_hour: Mapped[int] = mapped_column(Integer, default=9, nullable=False)
    at_minute: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # --- history ---
    # Where due_at sat before a snooze, so "snooze" is visibly distinct from
    # "reschedule" in the record and a recurring reminder can return to its
    # rule rather than drifting by the snooze each cycle.
    # --- a reminder that fires on arriving or leaving ---------------------
    #
    # Columns here rather than a table of their own, because a location
    # reminder *is* a reminder: it completes, snoozes and lists exactly like a
    # timed one, and every existing query, sweep and screen keeps working
    # untouched. That is the requirement that time-based reminders are
    # unchanged, met by not touching them.
    #
    # `due_at` keeps its meaning and its NOT NULL. A location reminder is
    # given a far-future one so the time sweep never picks it up — the device
    # fires it, which is also the only arrangement that works with no network.
    #
    # Both or neither, enforced in the database: a place with no trigger never
    # fires and a trigger with no place cannot be evaluated, and either alone
    # is a reminder that silently does nothing.
    place_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("places.id", ondelete="CASCADE")
    )
    geofence_trigger: Mapped[str | None] = mapped_column(String(8))
    snoozed_from: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_fired_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    fire_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    # --- provenance ---
    # The message this came out of, when something said in a chat created it
    # rather than a person asking directly. Both halves of a promise point
    # at the same message — the nudge to whoever promised and the follow-up
    # for whoever is waiting — which is what makes them one commitment
    # rather than two unrelated rows.
    source_message_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(16), default="text", nullable=False)
    # The English transcript this came from, when it came from speech. Kept
    # for the audit trail and for "why did it think I said that".
    source_transcript: Mapped[str | None] = mapped_column(Text)
    # The language that was *spoken*, as a tag. A label, never a sample.
    language: Mapped[str | None] = mapped_column(String(16))

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'completed', 'cancelled', 'paused')",
            name="valid_status",
        ),
        CheckConstraint(
            "freq IS NULL OR freq IN ('daily', 'weekly', 'monthly')",
            name="valid_freq",
        ),
        CheckConstraint("interval >= 1", name="positive_interval"),
        CheckConstraint(
            "at_hour BETWEEN 0 AND 23 AND at_minute BETWEEN 0 AND 59",
            name="valid_clock",
        ),
        CheckConstraint("source IN ('text', 'voice')", name="valid_source"),
        CheckConstraint(
            "type IN ('personal', 'reply_required', 'follow_up', 'promise', "
            "'deadline', 'meeting', 'task', 'recurring')",
            name="valid_type",
        ),
        # The sweep's query, verbatim. Without this the worker seq-scans the
        # whole table once a minute, which is fine at ten rows and not at ten
        # million.
        Index("ix_reminders_due_sweep", "status", "due_at"),
        # The listing queries: today, and upcoming, both scoped to one owner.
        Index("ix_reminders_user_status_due", "user_id", "status", "due_at"),
        # The live-row partial indexes, declared here because they exist.
        #
        # They were created in `b93f7a2c15d8` and never added to the metadata,
        # so `alembic check` correctly reported an index in the database that
        # the models do not know about — and the only fix it can propose for
        # that is to drop it. Dropping either one takes the index off the two
        # unbounded sweeps in the product.
        #
        # `postgresql_where` cannot be compared by autogenerate, so the
        # predicate is not something `alembic check` will police. The name and
        # the columns are, which is what stops it proposing a drop.
        Index(
            "ix_reminders_live_due",
            "due_at",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


# ---------------------------------------------------------------------------
# Delivery and oversight
# ---------------------------------------------------------------------------
class NotificationDelivery(Base):
    """Why a message made a sound, or did not. One row per person per message.

    ## Why this exists

    "It was silent" and "it was late" have been debugged by hand, five times,
    by plugging a phone into a laptop and reading a logcat — and three of
    those turned out to be somewhere nobody had looked. The reason it took so
    long each time is that the path has six places to fail and left no
    evidence at any of them: the classifier, the announcement decision, the
    presence check, the channel the push named, the provider's answer, and
    whether the phone did anything when it arrived.

    So the path records itself. One query answers "why was message X silent
    for me", and the answer is a row rather than an inference.

    ## One row per recipient, not per message

    Because the interesting failures are per person: their phone was online
    and somebody else's was not, their device asked for a hidden channel,
    their announcement was the one that got a `speak` push. A row per message
    would average all of that away.

    ## What it deliberately does not hold

    The message body. The log says a notification was sent on a named
    channel, not what it said — the thread already holds the words, and a
    diagnostic table is a bad place for a second copy of everybody's
    messages.
    """

    __tablename__ = "notification_deliveries"

    id: Mapped[str] = id_column()
    message_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    recipient_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE")
    )

    # --- what was decided about it ---
    #: 'work', 'personal', or null when the classifier found neither.
    category: Mapped[str | None] = mapped_column(String(16))
    #: Whether this person was named in the message.
    addressed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    #: Whether they were given a spoken line of their own.
    announced: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    classified_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    #: How it was meant to reach them: 'socket' when their app was open,
    #: 'push' when it was not, 'none' when they are not a recipient of
    #: anything audible. The presence check is the single most common reason
    #: for an unexplained silence — a phone the server believed was online.
    route: Mapped[str] = mapped_column(String(16), nullable=False)

    # --- the notification the system draws ---
    push_channel: Mapped[str | None] = mapped_column(String(64))
    push_sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    push_ok: Mapped[bool | None] = mapped_column(Boolean)
    #: The provider's own answer when it refused. Its words, not ours: "token
    #: not registered" and "sender id mismatch" are different problems with
    #: different fixes, and a generic failure message loses both.
    push_detail: Mapped[str | None] = mapped_column(Text)

    # --- the data-only push that wakes the native speaker ---
    speak_sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    speak_ok: Mapped[bool | None] = mapped_column(Boolean)
    speak_detail: Mapped[str | None] = mapped_column(Text)

    # --- what the phone reported back ---
    #: When the phone said it had the message. Null for a push that arrived
    #: while the app was not running: nothing executes to report it, and
    #: claiming otherwise would make every closed-app delivery look lost.
    received_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    #: Milliseconds from the message being accepted to the phone having it.
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    #: What the app did with it: shown, spoken, or the engine's refusal.
    client_detail: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        # "My last twenty", which is what the health screen asks for.
        Index("ix_deliveries_recipient_time", "recipient_id", "created_at"),
    )


# ---------------------------------------------------------------------------
class Device(Base, TimestampMixin):
    __tablename__ = "devices"

    id: Mapped[str] = id_column()
    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    push_token: Mapped[str] = mapped_column(String(512), unique=True)
    # Whether this phone wants message text kept off its lock screen.
    #
    # On the device rather than the user because that is what it means:
    # somebody with a locked phone at work and an unlocked tablet at home
    # wants one hidden and not the other.
    #
    # The server has to know, even though the app lock itself is entirely
    # local, because on Android lock-screen visibility belongs to a
    # notification's *channel* — and a channel freezes at creation, so the
    # only way to ship different settings is a different channel id, which
    # is named by the push payload the server builds.
    hide_notification_content: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Whether this phone rings its own reminder alarms, from the native
    # ringer, rather than relying on the pushed notification's channel sound.
    #
    # Here for the same reason as the column above, and it is the same
    # mechanism: the sound belongs to the channel, a channel freezes at
    # creation, and the channel is named by the push payload the server
    # builds. A phone that rings natively needs its reminder pushes addressed
    # to a *silent* channel, or the system plays sixty seconds of alarm that
    # nothing can stop over the top of the one the app is looping and can.
    #
    # Reported by the client only when it is sure — the module present *and*
    # exact alarms permitted. False is the safe direction: it means the old
    # sounding channel, which is a reminder that rings the way it used to,
    # where a wrong true would be a reminder that makes no sound at all.
    rings_natively: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Whether this phone can read a whole announcement aloud with Android's
    # own TextToSpeech, rather than playing the bundled recording.
    #
    # The third of these columns, and the same mechanism as the other two: the
    # sound belongs to the channel, the channel freezes at creation, and the
    # server names it. A phone that speaks needs its announcement pushes on a
    # *silent* channel, or it says the line twice over itself — once as the
    # clip the system plays and once in its own voice.
    #
    # Reported true only when the engine answered that it has a voice for at
    # least one of the three languages, not merely when the module is present.
    # False means the clip, which is what every build before this did.
    speaks_natively: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    last_seen_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("platform IN ('web', 'android', 'ios')", name="valid_platform"),
    )


class MessageIntent(Base, TimestampMixin):
    """What reading a message found in it, kept so it is never read twice.

    One row per message, enforced by a unique constraint. That is the point:
    extraction costs a model call, and a retried job, a replayed queue or a
    second worker must not pay for it again — nor produce a second promise
    from one sentence.

    `kind` is recorded even when it is ``none``. A message examined and found
    to contain no commitment is a different thing from a message never
    examined, and only the record can tell them apart — which matters the
    first time somebody asks why their promise was not picked up.
    """

    __tablename__ = "message_intents"

    id: Mapped[str] = id_column()
    message_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    # 'none', 'reply_required' or 'promise'.
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    # How sure the model was. Stored rather than only compared against the
    # threshold, so the threshold can be retuned against real traffic instead
    # of guessed at again.
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # The structured answer, whatever shape the kind implies.
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    # Which model said so, for when the answers change and nobody knows why.
    model: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (
        CheckConstraint("kind IN ('none', 'reply_required', 'promise')", name="valid_kind"),
        # One reading per message, forever.
        UniqueConstraint("message_id", name="uq_message_intents_message"),
    )


class ReplyWatch(Base, TimestampMixin):
    """Somebody asked, and is waiting.

    Closed by the next message the awaited person sends in that conversation
    — any message, deliberately. Judging whether a particular reply actually
    answered the question would need a model call on every message in every
    watched chat, and would still be wrong sometimes. Closing eagerly is
    wrong in the cheap direction: the cost is a nudge that does not happen,
    against the cost of chasing somebody about a thing they already answered,
    which is how an app gets muted.
    """

    __tablename__ = "reply_watches"

    id: Mapped[str] = id_column()
    conversation_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    # The question.
    message_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )
    asker_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Who owes the answer, and therefore who gets nudged.
    awaited_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # 'open' or 'answered'. No 'expired': one that is never answered stays
    # open and visible under Follow-ups, because a watch that deleted itself
    # would take the only record of the unanswered question with it.
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)
    answered_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # The nudge this created, so closing the watch can cancel it.
    reminder_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("reminders.id", ondelete="SET NULL")
    )

    __table_args__ = (
        CheckConstraint("status IN ('open', 'answered')", name="valid_status"),
        # The closing query: everything this person owes in this conversation.
        Index("ix_reply_watches_awaited_open", "awaited_id", "conversation_id", "status"),
    )


class CallRecordOptout(Base, TimestampMixin):
    """A number this person has said never to record calls with.

    Keyed by phone number rather than by the contacts table, because the
    other person need not be a Tok-Tok user and need not be in the phone
    book — "never record my lawyer" has to survive both. The label is
    whatever the person saw when they opted out (name or number) so the
    settings list can render without a contacts lookup.

    Server-side on the account for the same reason every account-level
    setting is: two phones disagreeing about who may be recorded would mean
    one of them records somebody the other promised not to.

    Consulted by both capture paths — it suppresses the record prompt and
    the native-recorder import alike. A promise about recording is a promise
    about recordings, not about one mechanism.
    """

    __tablename__ = "call_record_optouts"

    id: Mapped[str] = id_column()
    owner_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    #: Digits and a leading +, as `normalise_number` leaves it. Matching is
    #: suffix-tolerant in the service, because the same phone shows the same
    #: caller as "+919876543210" one day and "09876543210" the next.
    number: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str | None] = mapped_column(String(120))

    __table_args__ = (
        # Opting out twice is a no-op, not a second row.
        Index("ux_call_optouts_owner_number", "owner_id", "number", unique=True),
    )


class Recording(Base, TimestampMixin):
    """A meeting or a call, and everything read out of it.

    One table rather than four. The transcript, the segments, the points and
    the action items are only ever read *with* the recording — nothing
    queries an action item on its own or joins segments across meetings — so
    they live in JSONB beside it rather than in tables that would need
    joining back together on every read.

    If action items ever become things people tick off, they become
    reminders with `source_recording_id`, the same way a promise becomes two
    reminders pointing at one message. That is a migration, not a rewrite,
    and it is not worth doing before anybody has asked to tick one off.

    The audio is the one part that is not here: it lives in object storage
    under `storage_key`, because a forty-megabyte file in a row is a row
    nobody can afford to select.
    """

    __tablename__ = "recordings"

    id: Mapped[str] = id_column()
    owner_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # 'meeting' or 'call'. One section shows both — they are the same object
    # and only the provenance differs — and this is the provenance.
    kind: Mapped[str] = mapped_column(String(16), default="meeting", nullable=False)

    # Who a call recording was with, in two columns because the two facts
    # degrade separately. `contact_user_id` is a Tok-Tok account when the
    # number matched one; `counterparty_text` is what the phone could say —
    # the phone-book name, or just the number, or nothing. A meeting has
    # neither, and that is what NULL means here rather than "unknown".
    #
    # SET NULL rather than CASCADE: deleting an account must not delete
    # another person's recording of their own call, only the link to it.
    contact_user_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="SET NULL")
    )
    counterparty_text: Mapped[str | None] = mapped_column(String(120))
    # What the person called it. Defaulted to the date and renamed later:
    # nobody names a meeting before it happens.
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # Where it was recorded, when the person has that turned on. A saved
    # place rather than a coordinate, for the reason on `Message.place_id`:
    # "recorded at Office" is the useful part, and nothing new is collected
    # to produce it.
    place_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("places.id", ondelete="SET NULL")
    )

    # --- the audio ---
    storage_key: Mapped[str | None] = mapped_column(String(512))
    mime_type: Mapped[str | None] = mapped_column(String(128))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)

    # 'pending' before the audio lands, then 'transcribing', then 'ready' or
    # 'failed'. A recording that failed keeps its audio and its reason, so
    # it can be retried rather than silently lost.
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    error: Mapped[str | None] = mapped_column(Text)

    # The language the summary comes back in, which is not necessarily the
    # language anybody spoke. A meeting held in Telugu can be explained in
    # English, and that is the point of asking.
    language: Mapped[str] = mapped_column(String(16), default="en-IN", nullable=False)
    # What was actually spoken, judged from the transcript rather than taken
    # from the chip above.
    #
    # Two fields because they answer two questions and the product kept
    # confusing them: `language` is what the reader asked to read, this is
    # what the microphone heard. Conflating them meant a Telugu conversation
    # recorded with the English chip selected had an English summary over a
    # transcript of romanised Telugu, and nothing on the screen would
    # translate it — the row said English, the chip said English, so there
    # was by definition nothing to do.
    #
    # Null for every recording read before this existed. Null means unknown,
    # not "the same as `language`", and the reader treats it that way.
    spoken_language: Mapped[str | None] = mapped_column(String(16))
    # The same reading, in other languages, keyed by BCP-47 tag:
    # {"hi-IN": {"summary": ..., "key_points": [...], "action_items": [...]}}.
    #
    # Kept rather than translated each time it is asked for. Translating is a
    # model call, and somebody switching between two languages to compare them
    # should pay for each once rather than once per glance.
    #
    # The transcript is here too, under `segments`, which reverses the
    # original decision. A translated transcript *is* a different document —
    # but somebody who cannot read Telugu gets nothing at all from the Telugu
    # one, so the choice was never "the real words or a translation", it was
    # "a translation or an unreadable page". The real words stay one tap away.
    translations: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)

    # --- what was read out of it ---
    transcript: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    # [{"speaker": "Speaker 1", "start": "00:14", "text": "..."}]
    segments: Mapped[list[Any]] = mapped_column(JSONB, default=list, nullable=False)
    # Who each of those voices belongs to, once somebody has said:
    # {"Speaker 1": {"user_id": "usr_abc", "name": "Dinesh"}}
    #
    # Diarisation can tell two voices apart and cannot know whose they are,
    # so this is the person's own answer and the only reliable source there
    # is. `user_id` is what attribution needs — it turns an action item into
    # somebody's obligation rather than a name in a sentence — and `name` is
    # what the transcript needs. Both are kept even together, so the page
    # still reads if that account is deleted and so somebody who is not in
    # the app can still be named on their own words. Either may be absent.
    #
    # Empty means nobody has said, which is not the same as "the labels are
    # right".
    speakers: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    # ["The deploy is blocked on the migration", ...]
    key_points: Mapped[list[Any]] = mapped_column(JSONB, default=list, nullable=False)
    # [{"what": "Send the deck", "who": "Mohan", "due": "Friday"}]
    action_items: Mapped[list[Any]] = mapped_column(JSONB, default=list, nullable=False)
    # Debts the recording mentioned, before anything has decided whether they
    # are real: [{"who": "Hari", "direction": "owed_to_me", "amount": "2000",
    # "currency": "INR", "confidence": 0.96}].
    #
    # Written here rather than straight into the ledger because the reading
    # that creates entries is a separate job — the transcript has to be
    # committed before anything reads it, which is what lets a long meeting
    # survive a worker restart. `core/money.py` decides which of these
    # survive the trip.
    money: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )

    __table_args__ = (
        CheckConstraint("kind IN ('meeting', 'call')", name="valid_kind"),
        CheckConstraint(
            "status IN ('pending', 'transcribing', 'ready', 'failed')", name="valid_status"
        ),
        # The listing: one person's recordings, newest first.
        Index("ix_recordings_owner_created", "owner_id", "created_at"),
    )


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[str] = id_column()
    actor_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_type: Mapped[str | None] = mapped_column(String(32))
    target_id: Mapped[str | None] = mapped_column(String(ID_LENGTH), index=True)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    # No updated_at: the audit log is append-only by design.
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


# ---------------------------------------------------------------------------
# Money
#
# One person's private note of who owes whom. Deliberately one-sided: an entry
# lives in exactly one ledger, never appears on the counterparty's side, and
# never notifies them. A shared ledger needs both people to agree about every
# row, which is a much larger feature — and the one-sidedness is also what
# makes this table safe to fill in automatically, since a wrong row
# embarrasses nobody but the person who can delete it.
#
# The migration `a7d35e81b602` carries the longer argument, including why the
# amounts are integers and why a part payment is its own row.


class LedgerEntry(Base):
    """A debt, in one direction, in one currency."""

    __tablename__ = "ledger_entries"

    id: Mapped[str] = id_column()
    owner_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Null when the other party has no account. The text is kept either way:
    # it is what was actually said, and it is what the row still reads as if
    # that account is deleted.
    counterparty_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="SET NULL")
    )
    counterparty_text: Mapped[str | None] = mapped_column(String(120))

    # 'owed_to_me' or 'owed_by_me', from the owner's side. Two words rather
    # than a signed amount: a negative number in a money column is read
    # wrongly by somebody about half the time, and the two directions have
    # different consequences — one is a thing to chase, the other a thing to
    # pay.
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    # Whole units of the currency's smallest denomination — paise, cents.
    # Never a float: see `core/money.py`.
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Per row, not per account. ₹2,000 from a cousin and $50 from a colleague
    # are two debts, and nothing may add them together.
    currency: Mapped[str] = mapped_column(String(8), nullable=False)

    # 'open' | 'settled' | 'void'. `void` is a row the person said was never
    # real, which is a different fact from `deleted` (tidying) and from
    # `settled` (money moved) — and keeping them apart is what lets "what did
    # the assistant get wrong" stay a countable number.
    state: Mapped[str] = mapped_column(
        String(16), default="open", server_default=text("'open'"), nullable=False
    )

    #: What it was for, in the words that were used.
    note: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    due_text: Mapped[str | None] = mapped_column(String(200))

    source_kind: Mapped[str] = mapped_column(
        String(16), default="manual", server_default=text("'manual'"), nullable=False
    )
    # A reference, not always an id: one recording can mention two debts, so
    # this holds "this recording, the second debt in it". Wider than
    # `ID_LENGTH` for exactly that reason.
    source_id: Mapped[str | None] = mapped_column(String(64))
    #: The sentence this was read out of: the answer to "why does my ledger
    #: think this", which somebody will ask about money before anything else.
    evidence: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(
        Float, default=0.0, server_default=text("'0'"), nullable=False
    )
    #: When this was created without anybody being asked, if it was. The same
    #: field, for the same reason, as `Obligation.auto_created_at`.
    auto_created_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    settled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("direction IN ('owed_to_me', 'owed_by_me')", name="valid_ledger_direction"),
        CheckConstraint("state IN ('open', 'settled', 'void')", name="valid_ledger_state"),
        # Here as well as in `core/money.py`: this is the one that still holds
        # if a future caller skips the parser.
        CheckConstraint("amount_minor > 0", name="positive_ledger_amount"),
        Index("ix_ledger_owner_state", "owner_id", "state", "created_at"),
        Index("ix_ledger_owner_party", "owner_id", "counterparty_id"),
        Index(
            "ix_ledger_source",
            "owner_id",
            "source_kind",
            "source_id",
            postgresql_where=text("source_id IS NOT NULL"),
        ),
    )


class LedgerPayment(Base):
    """Money that actually moved, against one entry.

    Its own table rather than a running total on the entry, because "when did
    they give me the first five hundred" is exactly the question a ledger is
    kept for. Settling in full is a payment for the whole outstanding amount,
    so there is one code path and not a settle flow and a part-payment flow
    that have to agree with each other.
    """

    __tablename__ = "ledger_payments"

    id: Mapped[str] = id_column()
    entry_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("ledger_entries.id", ondelete="CASCADE"), nullable=False
    )
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    paid_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    note: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="positive_payment_amount"),
        Index("ix_ledger_payments_entry", "entry_id", "paid_at"),
    )


class Obligation(Base):
    """Something somebody owes somebody else, and what state it is in.

    One row for what used to be a `reply_watch` plus two reminders with no
    column joining them — which is precisely why "B accepted the thing A
    assigned" could not be written down before.

    Every source feeds this one table. A task found in a chat message and a
    task found in a meeting recording differ in `source_kind` and in nothing
    else; the state machine, the reminders and the views do not know or care
    which it was.

    `reminders` is untouched and keeps its own job: things a person asked to
    be reminded of themselves. Those have no assigner, no acceptance and
    nobody waiting, and giving them an escalation path would give them a
    meaning they do not have.
    """

    __tablename__ = "obligations"

    id: Mapped[str] = id_column()

    # `kind` is how it arrived; `state` is where it has got to. A question
    # that is answered and a task that is completed are different kinds
    # sharing a terminal state.
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    # No index=True: both composite indexes below lead with a person, which
    # is how this is always queried, and a standalone index on an
    # eleven-value column is write cost for nothing.
    state: Mapped[str] = mapped_column(String(32), nullable=False)

    # In the words that were used. Not tidied: "complete this task" is what
    # somebody recognises in a list a day later.
    task: Mapped[str] = mapped_column(Text, nullable=False)
    # A short hash of the normalised task, so the uniqueness guard below can
    # include *which* task without indexing two thousand characters of text.
    #
    # It exists because of the recording case: one meeting routinely gives one
    # person three things to do, and keying uniqueness on the source and the
    # owner alone would have kept the first and silently dropped the rest.
    task_key: Mapped[str] = mapped_column(String(32), nullable=False)

    # --- who ---
    # Null for a promise made unprompted: there was no assigner.
    assigner_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE")
    )
    # Never null. An obligation nobody owns is one nobody can be reminded of,
    # so the engine refuses to create one — an unresolved name produces no row
    # rather than a row pointing at a label like "Speaker 2".
    owner_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Anyone else who should see how it ends. Usually just the assigner.
    waiting_ids: Mapped[list[str]] = mapped_column(
        ARRAY(String(ID_LENGTH)), default=list, nullable=False
    )

    # --- where it came from ---
    source_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    source_id: Mapped[str] = mapped_column(String(ID_LENGTH), nullable=False)
    conversation_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("conversations.id", ondelete="CASCADE")
    )
    # The words that justified creating this, quoted verbatim. Required of the
    # model and shown to anybody who asks why they were reminded: a model that
    # cannot quote what it relied on did not find it.
    evidence: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    # --- when ---
    deadline_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # "tomorrow at 11 AM", as said. Kept beside the instant because the phrase
    # is what a person recognises, and because a parse that turns out wrong is
    # debuggable only against the words it came from.
    deadline_text: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    accepted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    # --- what the reminder surface needs. Item 7, stage 4. ---
    #
    # `/v1/reminders` is becoming a facade over this table, and these are the
    # facts it carries that an obligation had nowhere to keep. All three are
    # null for anything that did not come through that surface, which is the
    # truth about every row written before it existed — a reminder type on a
    # task extracted from a meeting would be an invention.
    #
    # Not here: `source_transcript`. For a reminder somebody spoke, the words
    # it came from *are* the evidence for it, and `evidence` already means
    # exactly that — "the words that justified creating this, shown to
    # anybody who asks why they were reminded". A second column holding the
    # same sentence for a different reason would be two places to look.
    #
    # The client's category taxonomy: personal, reply_required, follow_up,
    # promise, deadline, meeting, task, recurring. Distinct from `kind`,
    # which is how the thing arrived and which the engine branches on. This
    # one nothing server-side reads — but the app's own filters do, so a
    # facade that lost it would empty two screens with no error anywhere.
    reminder_type: Mapped[str | None] = mapped_column(String(16))
    # Typed or spoken. Orthogonal to `source_kind`, which is *where* it came
    # from: a message is a source, speech is a manner.
    source: Mapped[str | None] = mapped_column(String(16))
    # The language that was spoken, as a tag. A label, never a sample of the
    # speech — the task itself is English by the time it reaches here.
    language: Mapped[str | None] = mapped_column(String(16))
    # How many times this has actually spoken, over its whole life.
    #
    # Neither of the two counters above it: `nag_count` is per chasing
    # episode and `reminder_count` is per phase, and both are reset on
    # purpose. "How many times has this thing reminded me" survives all of
    # that, which is why it is a third number and not a reuse of either.
    fire_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)

    # --- how it repeats. NULL freq means once, which is almost everything. ---
    #
    # Named and shaped exactly as the six on `reminders`, deliberately: this
    # table is becoming the one place a thing-to-be-done lives, and when the
    # reminders move across, a column-for-column copy is a migration anybody
    # can read and check. A tidier shape here would have to be translated,
    # and a translation is where a repeat rule would quietly change meaning.
    #
    # `deadline_at` keeps its meaning and holds the *next* occurrence, not a
    # list of future ones — the same arrangement reminders use, for the same
    # reason: the sweep stays one indexed range scan however many things
    # recur for ever, and editing a repeat touches one row.
    #
    # The arithmetic is not duplicated. `core/reminders.next_occurrence` is
    # already free of the database and of any model, so both tables walk
    # occurrences with the same function rather than two that drift.
    freq: Mapped[str | None] = mapped_column(String(16))
    interval: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    # 0 = Monday, matching datetime.weekday(). Empty for daily and monthly.
    by_weekday: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), default=list, server_default="{}", nullable=False
    )
    by_monthday: Mapped[int | None] = mapped_column(Integer)
    at_hour: Mapped[int] = mapped_column(Integer, default=9, server_default="9", nullable=False)
    at_minute: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)

    # Removed from every list, and still here.
    #
    # Three things need the row to exist: the event log points at it, the
    # uniqueness guard uses it to refuse a duplicate, and a completed task is
    # a fact about what somebody did. A timestamp rather than a state,
    # because being deleted is orthogonal to every state the machine has —
    # a deleted overdue task is still overdue.
    deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    # --- how much it is allowed to insist ---
    # 'normal' | 'important' | 'medical'. Drives two things and no more: the
    # gap between nags, and whether the night applies. See
    # `core/obligations.py`.
    importance: Mapped[str] = mapped_column(
        String(16), default="normal", server_default="normal", nullable=False
    )

    # --- where and when it starts chasing ---
    # 'none' | 'arrive' | 'leave' | 'time'. `none` is the common case: most
    # tasks are a line in a list and want no notification at all.
    trigger: Mapped[str] = mapped_column(
        String(8), default="none", server_default="none", nullable=False
    )
    # The place an `arrive` or `leave` trigger watches. `SET NULL` rather than
    # cascade: deleting a saved place must not delete the task that mentioned
    # it — the task is still real, it has just lost its trigger, and
    # `is_ready_to_confirm` is what notices.
    place_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("places.id", ondelete="SET NULL")
    )
    # Where it applies, in the words that were used — "at home", "at the
    # chemist". Kept even when no saved place matches, because it is what
    # makes a suggestion recognisable, and because it is the text somebody
    # would use to pick the place themselves.
    place_text: Mapped[str | None] = mapped_column(Text)

    #: Who it is for, in the words that were used, when that could not be
    #: settled to a person.
    #:
    #: Set when a name matched two people about equally — two Haris — or
    #: nobody at all. The row then stays with whoever was speaking, in
    #: `suggested`, chasing no one, and reads "for Hari — which one? tap to
    #: pick". Picking hands it over, which puts it through the ordinary
    #: consent gate: it arrives on their list as something to accept.
    #:
    #: The alternative was picking the better-scoring Hari, which is a coin
    #: toss that ends with somebody else's task on somebody's list — and the
    #: one before that was dropping the row entirely, so a commitment said
    #: out loud left no trace because a name was ambiguous.
    #:
    #: Null once settled. The candidate list is not stored: contacts and
    #: aliases change, and a stored shortlist is the copy that goes stale
    #: between the recording and the tap.
    for_text: Mapped[str | None] = mapped_column(String(120))

    #: When the person who was asked said something back.
    #:
    #: A column and not a state, for the reason `snoozed_until` and
    #: `paused_at` are columns: `state` says where the *work* has got to, and
    #: "they replied" is not a verdict on the work. Reading a reply as
    #: `accepted` would record an agreement nobody made — "no, I can't"
    #: would become a promise.
    #:
    #: Set by any message from the awaited person in that conversation, and
    #: only for a `question`. What it does is stop the chase: see
    #: `schedule_for`.
    answered_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    #: When the person waiting was given the heads-up before the deadline.
    #:
    #: Theirs is one touch, two hours out — `Policy.assigner_lead` — against
    #: the owner's three. More than one makes Tok-Tok a nag about somebody
    #: else's work, and the owner is already hearing about it.
    #:
    #: A column rather than a counter because `reminder_count` belongs to the
    #: owner's reminders and is reset on every state change. Cleared whenever
    #: the deadline moves, in `apply`: without that a repeating task would
    #: tell the person waiting about its first occurrence and no other.
    waiting_lead_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    # --- the nag loop ---
    # Asleep until this instant. The one thing both triggers check, so a
    # snooze cannot be overridden by walking through a door.
    snoozed_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # Held, until the person says otherwise. Item 7, stage 3.
    #
    # A column and not a state, which is the whole decision. `state` says
    # where the work has got to — agreed, promised, due soon, being chased —
    # and a `paused` state would have to replace whichever of those was true,
    # leaving nothing to resume *to*. A row that was `promised` must come
    # back `promised`, so the hold is kept beside the state rather than
    # instead of it. `awaiting_exit` and `snoozed_until` have the same shape
    # for the same reason.
    #
    # Distinct from `snoozed_until`: a snooze is "not now" and expires by
    # itself; this is "not until I say" and does not. Both are consulted by
    # everything that could make a task speak — the time sweep, the fence
    # list, and the crossing handler, which matters most because the phone
    # may still hold a fence registered before the hold.
    paused_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # Counted per chasing episode and reset when the trigger fires again, so a
    # task snoozed and re-triggered tomorrow is not already at its cap.
    nag_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    last_nag_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    # --- reminding ---
    # Null means nothing is scheduled: the normal state of a finished
    # obligation, and of one with no deadline to remind about.
    # Indexed by `ix_obligations_due` below rather than here: declaring both
    # produces two identical indexes, which alembic duly noticed.
    next_reminder_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # Counted per phase, not per lifetime. The waiting-for-response nudges and
    # the deadline reminders have separate caps, and resetting is what stops
    # the second lot being silenced by the first.
    reminder_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    escalated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # Whether this task is waiting for the phone to leave before an arrival
    # at its place counts again.
    #
    # Set when a phone reports standing inside the place — which Android
    # volunteers the moment a fence is registered, and registering happens
    # whenever the fence set changes or the process restarts. Without this, a
    # reminder set to fire near home, set while at home, fired in the
    # kitchen. Cleared by a departure. See `crossed`.
    awaiting_exit: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    # When this was created without anybody being asked, if it was.
    #
    # The difference between a task a person made and a task that appeared
    # because a model was confident — which is the whole of whether "undo" is
    # an honest word for reversing it. Null means nobody did this
    # automatically, and that is also the truthful value for every row
    # written before the distinction existed. See `core/autonomy.py`.
    auto_created_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "kind IN ('assignment', 'question', 'promise', 'information')",
            name="obligation_valid_kind",
        ),
        CheckConstraint(
            "state IN ('suggested', 'waiting_for_response', 'accepted', 'promised', "
            "'due_soon', 'completed', 'overdue', 'abandoned', 'declined', "
            "'unacknowledged', 'cancelled', 'reassigned', 'nagging', 'dismissed')",
            name="obligation_valid_state",
        ),
        CheckConstraint(
            "importance IN ('normal', 'important', 'medical')",
            name="obligation_valid_importance",
        ),
        CheckConstraint(
            "trigger IN ('none', 'arrive', 'leave', 'time')",
            name="obligation_valid_trigger",
        ),
        # A place trigger without a place cannot fire, so it must not be
        # storable. Enforced here as well as in `is_ready_to_confirm` because
        # the UI check is about what to ask the person for, and this is about
        # what the table is allowed to contain.
        CheckConstraint(
            "trigger NOT IN ('arrive', 'leave') OR place_id IS NOT NULL",
            name="obligation_place_trigger_has_place",
        ),
        CheckConstraint(
            # `ledger` is a debt with a date on it, chased through this table
            # rather than through a second reminder path written for money.
            #
            # `reminder` is a person asking to be reminded of something
            # themselves — no assigner, nobody waiting, no model involved.
            # It is a source like the others because it answers the same
            # question: where did this row come from. It is also what
            # `/v1/reminders` selects on, so that surface keeps showing
            # exactly what it showed before and not every obligation in the
            # table.
            # `typed` is a task somebody wrote down in the Notes box with no
            # time and no place. Its own source rather than `reminder`, and
            # the distinction is load-bearing: `/v1/reminders` selects on
            # `reminder`, and `ReminderOut.due_at` is not nullable — so a
            # timeless row arriving there would fail to serialise. A task is
            # not a reminder that forgot its time.
            "source_kind IN ('message', 'recording', 'document', 'ledger', 'reminder', 'typed')",
            name="obligation_valid_source",
        ),
        # The same three the reminders table carries, for the same reason:
        # a repeat rule the occurrence walker cannot read is a task that
        # stops firing silently, and silence is the one failure nobody
        # reports because there is nothing to see.
        CheckConstraint(
            "freq IS NULL OR freq IN ('daily', 'weekly', 'monthly')",
            name="obligation_valid_freq",
        ),
        CheckConstraint("interval >= 1", name="obligation_positive_interval"),
        # The client filters on these eight words, so a ninth arriving from
        # anywhere would be a row the app cannot categorise.
        CheckConstraint(
            "reminder_type IS NULL OR reminder_type IN ('personal', 'reply_required', "
            "'follow_up', 'promise', 'deadline', 'meeting', 'task', 'recurring')",
            name="obligation_valid_reminder_type",
        ),
        CheckConstraint(
            "source IS NULL OR source IN ('text', 'voice')",
            name="obligation_valid_manner",
        ),
        CheckConstraint(
            "at_hour BETWEEN 0 AND 23 AND at_minute BETWEEN 0 AND 59",
            name="obligation_sane_clock",
        ),
        # The two list queries: what I owe, and what I am owed.
        Index("ix_obligations_owner_state", "owner_id", "state"),
        Index("ix_obligations_assigner_state", "assigner_id", "state"),
        # The sweep, as cheaply as possible.
        Index("ix_obligations_due", "next_reminder_at"),
        # The place sweep: when the phone reports a crossing, which of this
        # person's tasks care. Leads with the place because that is what the
        # crossing names.
        Index("ix_obligations_place_state", "place_id", "state"),
        # Reading a message or recording twice must not produce a second
        # obligation for the same person and the same task. The same guard
        # `message_intents` already uses, applied to the thing that actually
        # duplicates — a retried job, a replayed queue, a second worker.
        Index(
            "ux_obligations_source_owner_task",
            "source_kind",
            "source_id",
            "owner_id",
            "task_key",
            unique=True,
        ),
        # The live-row partial indexes, declared here because they exist.
        #
        # They were created in `b93f7a2c15d8` and never added to the metadata,
        # so `alembic check` correctly reported an index in the database that
        # the models do not know about — and the only fix it can propose for
        # that is to drop it. Dropping either one takes the index off the two
        # unbounded sweeps in the product.
        #
        # `postgresql_where` cannot be compared by autogenerate, so the
        # predicate is not something `alembic check` will police. The name and
        # the columns are, which is what stops it proposing a drop.
        Index(
            "ix_obligations_live_due",
            "next_reminder_at",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class ObligationEvent(Base):
    """Every move an obligation made, and what justified it.

    Append-only, and not optional. When somebody asks "why did Tok-Tok nag me
    about this", the answer has to exist — and when the engine gets something
    wrong this is the only record of what it thought it saw, since a model
    call is not reliably reproducible.
    """

    __tablename__ = "obligation_events"

    id: Mapped[str] = id_column()
    obligation_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("obligations.id", ondelete="CASCADE"), nullable=False
    )
    event: Mapped[str] = mapped_column(String(32), nullable=False)
    from_state: Mapped[str | None] = mapped_column(String(32))
    to_state: Mapped[str] = mapped_column(String(32), nullable=False)
    # 'model', 'person' or 'sweep'. Who decided — the first question asked
    # when a transition looks wrong.
    actor: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="SET NULL")
    )
    source_id: Mapped[str | None] = mapped_column(String(ID_LENGTH))
    evidence: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)

    # No updated_at: an append-only log that can be edited is not one.
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    __table_args__ = (Index("ix_obligation_events_obligation", "obligation_id", "created_at"),)


# ---------------------------------------------------------------------------
# Location
#
# Nothing in this section is written for a person who has not turned the
# feature on. `LocationSettings` has no row until somebody does, and the
# absence *is* the off state — a default inside a row would be one more thing
# that has to be read correctly before deciding whether to record somebody's
# movements.
#
# The migration `f3a9d1c04e77` carries the longer argument, including why none
# of these columns is encrypted at the application level and what is done
# instead.
# ---------------------------------------------------------------------------
class LocationSettings(Base, TimestampMixin):
    """What one person has turned on, and for how long it is kept.

    Three consents, deliberately separate, because they are three different
    questions: record my movements at all, let named people see that
    recording, and tag what I send with where I was. Bundling any two is how
    a product ends up keeping a history because somebody once shared a pin.

    The operating system's own permission is *not* mirrored here. It is the
    platform's to grant and revoke, it changes without the server hearing,
    and a stale copy of it would be read as permission the app does not have.
    """

    __tablename__ = "location_settings"

    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    history_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    share_history_with_contacts: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # 7, 30 or 90. The shortest is the default: a retention setting whose
    # default is the longest option is a dark pattern.
    retention_days: Mapped[int] = mapped_column(
        Integer, default=7, server_default="7", nullable=False
    )
    tag_content_with_place: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )

    __table_args__ = (
        CheckConstraint("retention_days IN (7, 30, 90)", name="valid_retention_days"),
    )


class Place(Base, TimestampMixin):
    """Somewhere worth naming — home, the office, anywhere else.

    The radius is bounded in the database, and it is the only copy of that
    rule left — the phone sends `DEFAULT_RADIUS_M` and nothing else, because
    a place is the input to a fence, and a fence with a five-metre radius is a
    notification every time a phone on a desk moves between two GPS fixes.
    """

    __tablename__ = "places"

    id: Mapped[str] = id_column()
    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(
        String(16), default="custom", server_default="custom", nullable=False
    )
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    radius_m: Mapped[int] = mapped_column(
        Integer, default=150, server_default="150", nullable=False
    )

    # --- places that came out of something somebody said ---
    #
    # `kind='mentioned'` is a place the product geocoded from a task — "meet
    # Hari at Manikonda" — and confirmed once with the person. It is a real
    # place in every way a fence cares about, and the Places screen does not
    # list it: home and office are places somebody deliberately set up, and a
    # locality from one sentence is a detail of the task that named it.
    #
    #: The normalised words, from `named_places.said_key`. What makes the
    #: confirmation a one-time thing: the next task naming this place finds
    #: this row and asks nothing. Per person, because two people saying
    #: "Manikonda" may mean different ones.
    said_as: Mapped[str | None] = mapped_column(String(120))
    #: How many tasks have named it. At `named_places.PROMOTE_AT` a mentioned
    #: place becomes a `custom` one and appears in the Places screen — twice
    #: is evidence that this is somewhere the person goes, once is a
    #: coincidence.
    mention_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "kind IN ('home', 'office', 'custom', 'mentioned')", name="valid_place_kind"
        ),
        CheckConstraint("radius_m BETWEEN 50 AND 2000", name="sane_radius"),
        CheckConstraint("latitude BETWEEN -90 AND 90", name="sane_latitude"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="sane_longitude"),
        Index(
            "ix_places_said_as",
            "user_id",
            "said_as",
            postgresql_where=text("said_as IS NOT NULL"),
        ),
    )


class GeocodeResult(Base):
    """What a geocoder answered for a name, kept so it is asked once.

    Not keyed on a user, deliberately: a locality resolves to the same
    coordinates for everybody who ever says it, so the second person to
    mention Manikonda costs a database read rather than a request to a
    volunteer-run service. That is the whole of what makes using Nominatim
    defensible — its usage policy refuses bulk use, and without this a shared
    geocoder would be hit once per task per person.

    It is also what makes the confirmation card fast enough to put in front of
    somebody. A geocode is a round trip across the world; a cached one is an
    index lookup.
    """

    __tablename__ = "geocode_results"

    id: Mapped[str] = id_column()
    #: The normalised query plus the bias. "Manikonda" searched near Hyderabad
    #: and near Delhi are different questions with different best answers, so
    #: they are different keys.
    query_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    candidates: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    #: Which driver answered. A cached result from the stub must never be
    #: served to a request that expects the real geocoder — which is exactly
    #: what would happen on a machine that had run the tests.
    driver: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class LocationShare(Base, TimestampMixin):
    """A location put into a conversation, once or continuously.

    One row per message, which is what makes a share addressable by everyone
    who can already see that message: there is no second permission model
    here, and a share is visible to exactly the people the conversation is.

    ``expires_at`` is written once, at the start, and nothing counts down —
    see `sharing.ts`. A live share whose instant has passed is over whether or
    not any process was alive to notice, which is the only arrangement that
    survives Android killing the app.
    """

    __tablename__ = "location_shares"

    id: Mapped[str] = id_column()
    message_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("messages.id", ondelete="CASCADE"), unique=True
    )
    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    end_reason: Mapped[str | None] = mapped_column(String(24))

    __table_args__ = (
        CheckConstraint("kind IN ('pin', 'live')", name="valid_share_kind"),
        CheckConstraint(
            "end_reason IS NULL OR end_reason IN "
            "('stopped', 'expired', 'permission_lost', 'signed_out')",
            name="valid_end_reason",
        ),
        # A pin has no duration; a live share must have one. Stated in the
        # database because an endless "live" share is the one failure this
        # feature must not have.
        CheckConstraint(
            "(kind = 'pin' AND expires_at IS NULL) OR (kind = 'live' AND expires_at IS NOT NULL)",
            name="live_shares_end",
        ),
        Index(
            "ix_location_shares_open",
            "expires_at",
            postgresql_where=text("ended_at IS NULL"),
        ),
    )


class LocationPoint(Base):
    """One coordinate, belonging either to a share or to somebody's history.

    The only table here that grows with time rather than with people, which is
    why it carries the one index that matters — ``(user_id, recorded_at)`` —
    and why both the timeline read and the retention delete are shaped as
    range scans over it.

    ``recorded_at`` is when the fix was taken, not when it arrived. Queued
    fixes turn up late and out of order on a phone that has been in a tunnel,
    and a timeline ordered by arrival shows somebody teleporting.
    """

    __tablename__ = "location_points"

    id: Mapped[str] = id_column()
    user_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Null for a history point. One table rather than two because they are the
    # same shape and the retention sweep should not have to know which kind it
    # is deleting.
    share_id: Mapped[str | None] = mapped_column(
        String(ID_LENGTH), ForeignKey("location_shares.id", ondelete="CASCADE"), index=True
    )
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    recorded_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("latitude BETWEEN -90 AND 90", name="sane_point_latitude"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="sane_point_longitude"),
        Index("ix_location_points_user_time", "user_id", "recorded_at"),
    )


class LocationHistoryGrant(Base):
    """One person allowed to see another's history.

    A row per pair, uniquely, so revoking is a delete and cannot leave a
    second row behind still granting it. Separate from
    ``share_history_with_contacts``, which is the master switch: turning that
    off hides the history from everyone without forgetting who was named.
    """

    __tablename__ = "location_history_grants"

    id: Mapped[str] = id_column()
    owner_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    viewer_id: Mapped[str] = mapped_column(
        String(ID_LENGTH), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("owner_id", "viewer_id", name="one_grant_per_pair"),
        CheckConstraint("owner_id <> viewer_id", name="no_self_grant"),
    )
