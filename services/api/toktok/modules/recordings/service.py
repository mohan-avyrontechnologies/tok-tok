"""Meetings and calls: audio in, a transcript and what was agreed out.

The shape:

    start        -> a row, and a presigned upload
    the client   -> puts the audio straight into storage
    attach       -> size and type verified from storage, then queued
    the worker   -> transcribe, then summarise, then ready

Two model calls, not one. The first turns audio into a diarised transcript;
the second reads that transcript for the summary, the points and the things
people agreed to do. Splitting them is what lets the transcript survive a
failure of the summary — a meeting with a transcript and no summary is
still worth having, and re-running the cheap half is better than re-sending
an hour of audio.

The audio never passes through this API. It is presigned straight into
object storage, exactly as chat media is, because a forty-megabyte upload
occupying a worker is a worker not serving anybody else.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core import languages, scripts
from toktok.core import speakers as speaker_rules
from toktok.core.errors import NotFoundError, ProviderError, ValidationError
from toktok.core.ids import new_id
from toktok.db.models import ConversationMember, Obligation, Profile, Recording, User
from toktok.logging import get_logger
from toktok.providers.interfaces import LlmProvider, StorageProvider

log = get_logger(__name__)

# What Gemini accepts, intersected with what a phone or a browser produces.
AUDIO_TYPES = {
    "audio/mp4",
    "audio/m4a",
    "audio/mpeg",
    "audio/mp3",
    "audio/wav",
    "audio/x-wav",
    "audio/webm",
    "audio/ogg",
    "audio/flac",
    "audio/aac",
}

# Inline audio caps a Gemini request at about twenty megabytes, and the
# prompt has to fit too. Roughly an hour of compressed speech.
#
# Refused here with a sentence about *length*, rather than passed on to fail
# with a size error from a vendor — somebody who recorded a two-hour meeting
# needs to know the limit is the meeting, not the file.
MAX_BYTES = 18 * 1024 * 1024

# An hour of speech is around nine thousand words. The transcript is the
# whole answer, so the budget is the whole conversation.
TRANSCRIPT_TOKENS = 16_384

_TRANSCRIBE = (
    "Transcribe this recording in full. Tell the speakers apart and label "
    "them 'Speaker 1', 'Speaker 2' and so on, using the same label for the "
    "same voice throughout. Put a timestamp in MM:SS at the start of each "
    "speaker's turn. Transcribe what was actually said, including false "
    "starts and corrections — do not tidy it into what somebody meant. If "
    "a passage is inaudible, write [inaudible] rather than guessing.\n\n"
    # This paragraph exists because a Telugu recording came back in Latin
    # letters — "oka rendu samosa teesukoni raa" — mixed with English. The
    # instruction said nothing about script, and a transliteration is what a
    # model produces when left to choose. It is unreadable to the person who
    # spoke it, and it is the one artefact in the product that is supposed to
    # be a record of what was actually said.
    "Write each language in its own script. Telugu in Telugu script, Hindi "
    "in Devanagari, English in Latin. Never transliterate — do not write "
    "Telugu or Hindi words using Latin letters. A sentence that mixes "
    "languages keeps each part in the script that language is written in. "
    "Do not translate: the transcript is a record of what was said, in the "
    "words and the language it was said in."
)

#: The transcript, translated turn by turn.
#:
#: Separate from `SUMMARY_SCHEMA` and a separate call, because the two have
#: nothing in common but the language they are going into. A summary is four
#: sentences; a transcript is an hour of talking, and asking for both at once
#: means the long one decides the token budget for the short one.
#:
#: Turn by turn rather than as one block, so the speaker labels and
#: timestamps survive. Translating the flattened text would produce a wall of
#: prose with the turns dissolved into it — unreadable next to an audio
#: player, where the point is to follow along.
TRANSCRIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "segments": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Each turn translated, in the same order and the same number. "
                "One entry in, one entry out — these line up with speaker "
                "labels and timestamps that are not being sent to you, and a "
                "list of a different length silently reattributes every turn "
                "after the gap to the wrong person."
            ),
        }
    },
    "required": ["segments"],
}

SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": (
                "What the meeting was about and what came of it, in three or "
                "four sentences. Written for somebody who was not there."
            ),
        },
        "key_points": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The things that would matter a week later, one per entry. "
                "Decisions, blockers, numbers. Not a retelling of the agenda."
            ),
        },
        "action_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "what": {
                        "type": "string",
                        "description": (
                            "The task, as an imperative, keeping the "
                            "circumstances that make it recognisable: 'Meet "
                            "friend near High-Tech City on the way to the "
                            "office', not 'Meet friend'. The place and the "
                            "deadline have fields of their own, but the "
                            "words around them are how somebody tells this "
                            "from two other meetings — and 'on the way to "
                            "the office' is a condition that was agreed to, "
                            "not decoration to be trimmed.\n\n"
                            "Do not add anything that was not said."
                        ),
                    },
                    "who": {
                        "type": ["string", "null"],
                        "description": (
                            "Who took it on, as named in the transcript. Null if unclear."
                        ),
                    },
                    "due": {
                        "type": ["string", "null"],
                        "description": (
                            "When it was said to be due, in the speaker's own "
                            "words. Null if never said."
                        ),
                    },
                    "due_at": {
                        "type": ["string", "null"],
                        "description": (
                            "That same moment as an ISO-8601 instant, or null "
                            "if no time was given. Never infer one from the "
                            "topic — an invented deadline becomes a reminder "
                            "at a time nobody agreed to."
                        ),
                    },
                    "where": {
                        "type": ["string", "null"],
                        "description": (
                            "Where the task happens, if it was said. Two "
                            "kinds count and the second was being missed: a "
                            "described place — 'home', 'the chemist', 'the "
                            "office' — and a named one, which is any "
                            "locality, neighbourhood, landmark or town: "
                            "'Manikonda', 'Gachibowli', 'Hitech City'. A "
                            "name is a place even when the sentence is "
                            "mostly about something else.\n\n"
                            "'near', 'around', 'by', 'at' and 'in' all mark "
                            "the place that follows them: in 'meet friend "
                            "near High-Tech City' the place is High-Tech "
                            "City.\n\n"
                            "Give the place only, without the preposition: "
                            "'Manikonda', not 'at Manikonda' or 'in "
                            "Manikonda'.\n\n"
                            "When two places are named, give the one the "
                            "task happens at — never the destination "
                            "somebody was travelling to. In 'meet the "
                            "colleague on the way to office in Manikonda' "
                            "the meeting happens at Manikonda. In 'meet "
                            "friend near High-Tech City on the way to the "
                            "office' it happens at High-Tech City. The "
                            "office is where the speaker was heading in "
                            "both, and is the answer in neither.\n\n"
                            "Null when nowhere was mentioned. These are the "
                            "speaker's words and not a guess from the topic "
                            "— most tasks have no place, and inventing one "
                            "produces a reminder that fires at the wrong "
                            "door."
                        ),
                    },
                    "importance": {
                        "type": "string",
                        "enum": ["normal", "important", "medical"],
                        "description": (
                            "How much this is allowed to insist. 'normal' for "
                            "almost everything, including anything merely "
                            "urgent-sounding. 'important' only when the "
                            "speaker made the stakes explicit. 'medical' only "
                            "for medication, treatment, or physical safety. "
                            "The last two are reminded five times as often "
                            "and 'medical' overrides the person's quiet "
                            "hours, so a wrong answer here wakes somebody up "
                            "at three in the morning about a deck."
                        ),
                    },
                    "for_me": {
                        "type": "boolean",
                        "description": (
                            "True when this is for the person reading the "
                            "summary — they were asked, or they promised. "
                            "Including when they are named in the third "
                            "person rather than addressed directly."
                        ),
                    },
                    "confidence": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 1,
                        "description": (
                            "How plainly the recording states this, from 0 "
                            "to 1. Use 0.9 or above only when somebody said "
                            "it in so many words and it is clear who it is "
                            "for — 'I will send the deck by Friday'. Use "
                            "0.6 to 0.8 when it was implied, or when the "
                            "wording leaves room for it to have been "
                            "something else. Anything at or above 0.9 is "
                            "added to the person's list without asking "
                            "them, and anything below it is shown as a "
                            "suggestion for them to confirm, so a "
                            "confidence that is too high turns a guess into "
                            "a reminder nobody wanted."
                        ),
                    },
                },
                # Only `what`, and the two that were dropped were dropped for
                # the same reason at different times.
                #
                # `due` was required once. That taught the model a commitment
                # is a thing with a time on it, and an eleven-second recording
                # of somebody being asked to bring tiffin came back with an
                # empty list and the explanation that "no concrete
                # commitments with deadlines were made".
                #
                # `who` was required until a recording of somebody saying "I
                # need to meet the colleague at Manikonda" produced no action
                # item at all — just a line in the summary. Requiring it
                # teaches the same lesson in a different shape: that a
                # commitment is a thing with a *named person* on it. A
                # first-person intention has no name to give, and the model
                # would rather drop the item than invent one. `for_me` is
                # what carries that case now.
                #
                # `confidence` is absent for a third reason: a model that
                # omits it produces a suggestion, which is what every action
                # item was before the field existed, so the absent case
                # degrades to the old behaviour rather than to a guess.
                "required": ["what"],
            },
            "description": (
                "Everything somebody asked for, agreed to, or said they "
                "would do — including when they are talking about "
                "themselves. 'I need to meet the colleague at Manikonda', "
                "'I should call the bank', 'I have to pick up the tickets' "
                "are all action items: the speaker committed themselves out "
                "loud, which is the whole thing this product exists to "
                "remember.\n\n"
                "What is NOT an action item: something nobody took on ('we "
                "could try that'), a thing being considered ('maybe we "
                "should'), and work reported as already finished. The test "
                "is whether a person would be surprised to be reminded of "
                "it, not whether the sentence contained the word 'should'.\n\n"
                "A request with no deadline is still a request, and an "
                "intention with no deadline is still an intention."
            ),
        },
        "money": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "who": {
                        "type": "string",
                        "description": (
                            "The other person, as named in the recording. "
                            "Not the person reading the summary — this is "
                            "always who the money is with."
                        ),
                    },
                    "direction": {
                        "type": "string",
                        "enum": ["owed_to_me", "owed_by_me"],
                        "description": (
                            "'owed_to_me' when the reader is owed the money "
                            "— they lent it, or somebody promised to pay "
                            "them. 'owed_by_me' when the reader owes it. "
                            "Getting this backwards is the worst mistake "
                            "available here: it asks somebody for money they "
                            "are in fact owed. If the recording does not "
                            "make the direction clear, leave the whole entry "
                            "out."
                        ),
                    },
                    "amount": {
                        "type": "string",
                        "description": (
                            "The number only, as digits: '2000', '1500.50'. "
                            "Write out words — 'two thousand' is '2000', "
                            "'two lakh' is '200000'. No symbols and no "
                            "commas."
                        ),
                    },
                    "currency": {
                        "type": "string",
                        "description": (
                            "The ISO code: 'INR' for rupees, 'USD' for "
                            "dollars. Use 'INR' when somebody says rupees, "
                            "or when an Indian conversation names a bare "
                            "number of money without saying the unit."
                        ),
                    },
                    "note": {
                        "type": "string",
                        "description": (
                            "What the money was for, in a few words, in the "
                            "words that were used: 'for the tickets'."
                        ),
                    },
                    "due": {
                        "type": "string",
                        "description": (
                            "When it is to be paid, as said: 'by Friday'. Omit when nobody said."
                        ),
                    },
                    "due_at": {
                        "type": "string",
                        "description": (
                            "The same moment as an ISO 8601 instant, when the recording named one."
                        ),
                    },
                    "confidence": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 1,
                        "description": (
                            "How plainly the recording states this debt, 0 "
                            "to 1. Money is recorded without asking the "
                            "person first, so this number decides whether a "
                            "sentence becomes a row in their ledger. Use "
                            "0.95 or above only when the amount, the "
                            "direction and the person are all unambiguous — "
                            "'I will give you 2000 on Friday'. Use less for "
                            "anything joking, hypothetical, reported "
                            "second-hand, or where the number might have "
                            "been something other than money. A wrong debt "
                            "is worse than a missing one."
                        ),
                    },
                },
                "required": ["who", "direction", "amount"],
            },
            "description": (
                "Money owed in either direction, one entry per debt. Only "
                "what was actually agreed or stated — not prices discussed, "
                "not costs mentioned, not amounts somebody wondered about. "
                "An empty list is the normal answer."
            ),
        },
        "spoken_language": {
            "type": "string",
            "description": (
                "The BCP-47 tag of the language actually spoken in the "
                "recording — 'te-IN' for Telugu, 'hi-IN' for Hindi, 'en-IN' "
                "for English. What you heard, not what the summary is being "
                "written in. When two languages are mixed, name the one most "
                "of the talking was in. Judge the language, not the script: "
                "Telugu written in Latin letters is still Telugu."
            ),
        },
    },
    "required": ["summary", "key_points", "action_items"],
}


#: The action items, translated, and nothing else.
#:
#: Its own schema rather than `SUMMARY_SCHEMA` so that a translation of the
#: items cannot carry a second opinion about the summary with it. Only the
#: three fields that are prose are asked for; `due_at`, `importance` and
#: `for_me` are decisions and are copied from the original, because a model
#: asked to repeat a decision has a chance to change it.
ITEMS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "action_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "what": {"type": "string", "description": "The task, translated."},
                    "who": {
                        "type": ["string", "null"],
                        "description": "The same person. Names are never translated.",
                    },
                    "due": {
                        "type": ["string", "null"],
                        "description": (
                            "The deadline in the speaker's words, translated. "
                            "Null stays null — an unstated deadline must not "
                            "become a translated guess at one."
                        ),
                    },
                },
                "required": ["what"],
            },
            "description": (
                "One entry per entry in, in the same order. These line up "
                "positionally with deadlines and flags that are not sent, so "
                "a list of the wrong length attaches one person's commitment "
                "to another person's name."
            ),
        }
    },
    "required": ["action_items"],
}


def _written_in(tag: str) -> str:
    """ "Hindi, written in the Devanagari script (हिन्दी)" — for a prompt.

    Every one of these prompts used to interpolate the BCP-47 tag itself:
    "Write everything in hi-IN". That is a locale identifier, not an
    instruction, and the results showed it — a Telugu conversation under the
    English chip came back in Hindi, and the Hindi chip came back in
    romanised Latin ("Rahul ko is Friday ko..."), which is not Hindi as
    anybody reads it.

    So the phrase names three things: the language in English, the script it
    is written in, and the language in its own script. The last one is the
    part that seems redundant and is not — a sample of the target script in
    the instruction itself is the difference between Devanagari output and a
    romanisation of it.
    """
    language = languages.get(tag)
    script = _SCRIPT_NAMES.get(language.script, language.script)
    if language.script == scripts.LATIN:
        return f"{language.name}, written in the Latin alphabet"
    return f"{language.name}, written in the {script} script ({language.native_name})"


#: ISO 15924 codes as a person would name them, for the prompt above.
_SCRIPT_NAMES = {
    scripts.DEVANAGARI: "Devanagari",
    scripts.TELUGU: "Telugu",
    scripts.LATIN: "Latin",
}


#: What to do with a person's name when rendering into another script.
#:
#: This reverses a decision that was deliberate and documented. The old
#: instruction was "leave people's names in their original form", on the
#: grounds that transliterating somebody makes them unsearchable and
#: occasionally makes them somebody else.
#:
#: Sound reasoning about *matching* and wrong about *display*. It produced
#: "Give ₹2000 to దినేశ" on an English screen and "శారథ్ · This Friday" under
#: a tracked task — one field, two scripts, and the reader able to read one of
#: them. The searchability worry is already handled somewhere better:
#: `Profile.name_variants` holds the alternate spellings and
#: `core/resolver.py` matches across scripts, so the displayed copy was never
#: the matching key.
_NAMES_AND_DATES = (
    "Render people's names in the script of the target language, so that "
    "somebody reading in that language can read every word on the screen. "
    '"Dinesh" in English, "దినేశ" in Telugu, "दिनेश" in Hindi — the same '
    "person, spelled the way that reader reads. Never leave a name in a "
    "script the reader cannot read.\n\n"
    'Translate dates and times completely: "this Friday" becomes '
    '"ఈ శుక్రవారం" in Telugu and "इस शुक्रवार" in Hindi. A date half in one '
    "language is worse than either language alone.\n\n"
    "Leave amounts, currency symbols and digits as they are: ₹2,000 is "
    "₹2,000 everywhere."
)


def _translate_system(language: str) -> str:
    """Translate a reading that has already been made.

    Deliberately not "summarise again in another language": the summary was
    judged once and a second judgement would quietly disagree with the first,
    so the same meeting would say different things depending on which language
    somebody happened to be reading it in.

    Names are transliterated into the reader's script, which reverses an
    earlier decision — see `_NAMES_AND_DATES` for what that decision was and
    what it cost.
    """
    return (
        "You translate a meeting summary that has already been written.\n\n"
        f"Translate every string into {_written_in(language)}. Keep the same "
        "number of key points and the same number of action items, in the "
        "same order — you are translating a document, not rewriting one.\n\n"
        "Every string you return must be entirely in that script. A field "
        "that mixes two scripts is a field the reader cannot read.\n\n"
        f"{_NAMES_AND_DATES}\n\n"
        "Company names and product names stay in their original form. If a "
        "field is null, it stays null — an unstated deadline must not become "
        "a translated guess at one."
    )


def _summary_system(language: str, *, reader: str | None = None) -> str:
    """What the model is told before it reads a transcript.

    The paragraph about deadlines is there because of a real failure. An
    eleven-second Telugu recording where one person asked another to bring
    tiffin produced a correct summary — "Speaker 1 asked Dinesh to bring
    tiffin when he comes" — and an *empty* action-item list, with the model
    explaining that "no concrete commitments with deadlines were made".

    It had read the instruction as written. "Only things somebody actually
    agreed to do" plus a required `due` field reads as "a commitment is a
    thing with a time on it", and most of what this product exists to catch
    has no time on it at all. "Bring tiffin when you come" is a request
    somebody will be held to; the deadline is the part that is missing, not
    the commitment.
    """
    asked_of_me = (
        f"\n\nThe person reading this is {reader}. When the transcript asks "
        f"{reader} to do something, or {reader} promises something, set "
        "`for_me` on that item — including when they are named rather than "
        "addressed directly. Somebody else's task is still worth listing, "
        "with `for_me` false."
        if reader
        else ""
    )
    return (
        "You read a meeting or conversation transcript and report what "
        "happened.\n\n"
        "Report only what the transcript contains. Do not infer decisions "
        "that were not made, and do not turn a suggestion into an action "
        "item — a list of things nobody agreed to is worse than an empty "
        "list.\n\n"
        "A deadline is NOT required for something to be an action item. A "
        "request somebody accepted, a promise somebody made, a thing one "
        "person asked another to do — all of these are action items whether "
        "or not any time was mentioned. 'Bring tiffin when you come' is an "
        "action item with no deadline. Leave `due` and `due_at` null in that "
        "case; do not drop the item, and do not invent a time.\n\n"
        "Neither is a second person. Somebody recording themselves saying 'I "
        "need to meet the colleague at Manikonda' has committed to "
        "something, and it is an action item with `for_me` true and `who` "
        "left null. Do not require a named person before you will record a "
        "task, and do not invent one.\n\n"
        "Be careful with the word 'should'. 'I should call the bank' is the "
        "speaker committing themselves — an action item. 'We should "
        "restructure the team' is a thought nobody took on — not one. The "
        "difference is whether a specific person would act, not which modal "
        "verb was used."
        f"{asked_of_me}"
        f"\n\nWrite everything in {_written_in(language)}, whatever "
        "language the conversation was held in. This applies to the summary, "
        "the key points and the action items — not to the transcript, which "
        "is handled separately and stays in the language it was spoken in."
        "\n\nEvery field must be entirely in that script, including the "
        "action items. Do not answer in the language of the conversation, "
        "and do not romanise: a reader who chose Hindi wants Devanagari, not "
        "Hindi written in Latin letters.\n\n"
        f"{_NAMES_AND_DATES}"
    )


class RecordingService:
    def __init__(self, db: AsyncSession, storage: StorageProvider, llm: LlmProvider) -> None:
        self.db = db
        self.storage = storage
        self.llm = llm

    # -- starting ---------------------------------------------------------
    async def start(
        self,
        *,
        owner_id: str,
        kind: str,
        title: str | None,
        language: str,
        mime_type: str,
        size_bytes: int,
        counterparty_text: str | None = None,
        contact_user_id: str | None = None,
    ) -> tuple[Recording, Any]:
        """A row and a presigned upload, in one step.

        The row exists before the audio does, deliberately: a recording that
        failed to upload is still something the person made, and showing it
        as `pending` with a reason beats it never having existed.
        """
        if mime_type not in AUDIO_TYPES:
            raise ValidationError(f"{mime_type} is not an audio format this can read.")
        if size_bytes <= 0:
            raise ValidationError("That recording is empty.")
        if size_bytes > MAX_BYTES:
            raise ValidationError(
                "That recording is too long to transcribe in one piece — "
                f"the limit is about an hour ({MAX_BYTES // (1024 * 1024)} MB)."
            )

        # The claimed account link is verified, the text is believed. A
        # `contact_user_id` naming nobody would be an IntegrityError at flush
        # — a 500 for a mistake the client can make honestly, since its idea
        # of who has an account can be stale. Degrading to the text-only link
        # is the same ladder the phone side runs: less information, never a
        # failure. The text is the client's to assert; it is a label on the
        # caller's own recording, not a claim about another account.
        linked_contact = contact_user_id
        if linked_contact is not None:
            exists = await self.db.scalar(select(User.id).where(User.id == linked_contact))
            if exists is None:
                linked_contact = None

        recording = Recording(
            id=new_id(),
            owner_id=owner_id,
            kind=kind,
            title=(title or "").strip() or _default_title(kind),
            mime_type=mime_type,
            size_bytes=size_bytes,
            language=language,
            status="pending",
            counterparty_text=(counterparty_text or "").strip() or None,
            contact_user_id=linked_contact,
        )
        # Keyed by owner and id: a storage key that embeds the owner makes a
        # mis-scoped query visible in the path rather than only in the SQL.
        recording.storage_key = f"recordings/{owner_id}/{recording.id}"
        self.db.add(recording)
        await self.db.flush()

        ticket = await self.storage.presign_upload(
            storage_key=recording.storage_key,
            mime_type=mime_type,
            max_bytes=size_bytes,
        )
        return recording, ticket

    async def attach(
        self, *, owner_id: str, recording_id: str, duration_ms: int | None
    ) -> Recording:
        """Confirm the audio landed, and hand it to the worker.

        Size and type are read back from storage rather than trusted from
        the client, exactly as chat attachments are: what the client claimed
        it was uploading is not evidence of what it uploaded.
        """
        recording = await self.get(owner_id=owner_id, recording_id=recording_id)
        if not recording.storage_key:
            raise ValidationError("That recording has nothing to attach.")

        stored = await self.storage.head_object(storage_key=recording.storage_key)
        if stored is None:
            raise ValidationError("That recording was never uploaded.")
        if stored.size_bytes <= 0 or stored.size_bytes > MAX_BYTES:
            raise ValidationError("That recording is too long to transcribe.")

        recording.size_bytes = stored.size_bytes
        recording.mime_type = stored.mime_type
        recording.duration_ms = duration_ms
        recording.status = "transcribing"
        await self.db.flush()
        return recording

    async def retry(self, *, owner_id: str, recording_id: str) -> Recording:
        """Hand a recording back to the worker.

        One method for what look like two problems, because underneath they
        are the same one: *the audio is in storage and the pipeline has
        stopped caring about it.*

        A `failed` recording got that way because a provider was busy, or a
        key was wrong, or a model name had a typo — none of which is a
        property of the audio. Re-reading costs one request and the bytes are
        already here.

        A `pending` recording is the stranger case and the reason this is not
        simply "retry transcription". Upload and registration are two steps,
        deliberately: the bytes go straight to storage so an hour of audio
        never occupies a worker. Which means something can succeed at the
        first and never reach the second — the app is killed, the network
        drops, the token expires between them — and what is left is a
        recording that physically exists, is playable, and that nothing will
        ever read. Storage is the evidence either way, so this asks storage
        rather than trusting the status column.

        Deliberately allowed from `transcribing` too. A row stuck there is a
        worker that died mid-job, and refusing would make that the one state
        with no way out. The cost of a double run is a duplicated model call,
        which is money; the cost of refusing is a recording nobody can ever
        recover, which is the recording.
        """
        recording = await self.get(owner_id=owner_id, recording_id=recording_id)
        if not recording.storage_key:
            raise ValidationError("That recording has no audio to read.")

        stored = await self.storage.head_object(storage_key=recording.storage_key)
        if stored is None:
            # Nothing to retry. Said plainly rather than queued and failed
            # again a minute later, which is the same answer told slowly.
            raise ValidationError(
                "That recording never finished uploading, so there is nothing to read."
            )
        if stored.size_bytes <= 0 or stored.size_bytes > MAX_BYTES:
            raise ValidationError("That recording is too long to transcribe.")

        # Re-read from storage rather than keeping what the row claims: a
        # `pending` row never had these confirmed in the first place.
        recording.size_bytes = stored.size_bytes
        recording.mime_type = stored.mime_type
        recording.status = "transcribing"
        # The old sentence described a run that is no longer the current one.
        # Leaving it would put a stale failure beside a fresh attempt.
        recording.error = None
        # And the cached translations go, because they are translations of the
        # transcript that is about to be replaced.
        #
        # Without this, re-reading a recording whose transcript came back
        # wrong leaves the old translated transcript on the row — and the
        # clients prefer the translation to the original, so the screen would
        # show the words from the bad reading for ever, with a fresh correct
        # transcript sitting underneath it unseen. Paid for once per re-read,
        # which somebody asked for.
        recording.translations = {}
        recording.spoken_language = None
        await self.db.flush()
        log.info("recordings.retry", recording_id=recording.id, kind=recording.kind)
        return recording

    # -- reading it -------------------------------------------------------
    async def transcribe(self, recording_id: str) -> Recording:
        """Audio to transcript, then transcript to what happened.

        Ordered so a failure of the second half leaves the first intact. A
        meeting with a transcript and no summary is still worth having, and
        re-running the cheap half beats re-sending an hour of audio.
        """
        recording = await self.db.get(Recording, recording_id)
        if recording is None:
            raise NotFoundError("That recording no longer exists.")
        if not recording.storage_key:
            raise ValidationError("That recording has no audio.")

        audio = await self.storage.get_object(storage_key=recording.storage_key)

        try:
            transcript = await self.llm.read_audio(
                audio,
                mime_type=recording.mime_type or "audio/mp4",
                instruction=_TRANSCRIBE,
                max_tokens=TRANSCRIPT_TOKENS,
            )
        except ProviderError as exc:
            # The provider's own sentence, not a generic one. Those messages
            # are written to be read by a person — "Gemini is busy", "no
            # model by that name for this key" — and replacing them with
            # "could not be transcribed" throws away the only thing that
            # says what to do about it. This is the third time in this
            # codebase a swallowed provider error has cost a deploy cycle.
            recording.status = "failed"
            recording.error = str(exc)
            log.warning("recordings.transcribe_refused", reason=str(exc))
            return recording
        except Exception as exc:
            recording.status = "failed"
            recording.error = f"That recording could not be transcribed ({type(exc).__name__})."
            log.warning("recordings.transcribe_failed", error=type(exc).__name__)
            return recording

        recording.transcript = transcript
        recording.segments = _as_segments(transcript)

        # Who is reading, so the model can mark what is theirs. By display
        # name rather than "you": the transcript names people, and a request
        # to "Dinesh" is only recognisable as the reader's if the model knows
        # that is who they are.
        reader = await self.db.scalar(
            select(Profile.display_name).where(Profile.user_id == recording.owner_id)
        )

        try:
            result = await self.llm.extract(
                system=_summary_system(recording.language, reader=reader),
                prompt=transcript,
                schema=SUMMARY_SCHEMA,
                max_tokens=2048,
            )
        except Exception as exc:
            # The transcript stands. Explicitly *not* 'failed': there is
            # something here worth reading, and calling it failed would hide
            # it behind an error message.
            recording.status = "ready"
            reason = str(exc) if isinstance(exc, ProviderError) else type(exc).__name__
            recording.error = f"The transcript is here; the summary failed ({reason})."
            log.warning("recordings.summary_failed", error=reason)
            return recording

        data = result.data
        recording.summary = str(data.get("summary") or "").strip() or None
        recording.key_points = [str(p) for p in (data.get("key_points") or []) if str(p).strip()]
        recording.action_items = [
            item for item in (data.get("action_items") or []) if isinstance(item, dict)
        ]
        # Kept as the model gave them. Nothing here decides whether a debt is
        # real — `ObligationEngine.read_recording` does that through
        # `core/money.py`, and an amount this cannot parse must not be able to
        # fail a transcription that otherwise succeeded.
        recording.money = [item for item in (data.get("money") or []) if isinstance(item, dict)]
        # What was actually spoken, which is not the same question as which
        # language the reading is in.
        #
        # `recording.language` is the chip the person picked before they
        # started talking, and it decides what the summary is *written* in.
        # It is not a claim about the audio, and treating it as one is what
        # produced the bug this field exists for: a Telugu conversation
        # recorded with the English chip came back with an English summary
        # above a transcript of romanised Telugu, and nothing would translate
        # it, because as far as the row was concerned the recording was
        # already in English. Asked separately, the answer is "te-IN" and the
        # transcript can follow the chip like everything else.
        # Left null when the model did not answer, or answered with prose
        # rather than a tag. Null means "nobody knows", and that is the
        # honest value: defaulting to `recording.language` here would write
        # down the exact assumption this field exists to stop making, and the
        # column would never be null for anyone to notice.
        recording.spoken_language = _spoken_language(
            _language_tag(data.get("spoken_language")),
            # The spoken words only, without the diarisation scaffolding.
            #
            # "00:00 Speaker 1:" is fourteen Latin letters per turn that this
            # product wrote itself, and on a short Telugu recording they were
            # enough to drag the transcript below the threshold for "this is
            # Telugu" — 24 Telugu letters against 14 of ours. The check then
            # had no opinion, and a wrong `hi-IN` sailed through the exact
            # guard written to catch it.
            #
            # Our own labels are not evidence about what anybody said.
            " ".join(str(turn.get("text") or "") for turn in recording.segments),
        )
        # And now the part that is checked rather than trusted.
        #
        # `recording.language` is the chip somebody picked; the instruction
        # above asks the model to honour it. Asking is not the same as
        # getting: a Telugu conversation recorded under the English chip came
        # back with a *Hindi* summary, which was then stored as English —
        # because that is what the chip said — and so was never translated by
        # anything, since the row already "was" English. Every screen showed
        # Hindi to somebody reading in English, under every chip.
        #
        # One extra model call, only when the first one disobeyed.
        await self._make_the_reading_readable(recording)

        recording.status = "ready"
        recording.error = None
        log.info(
            "recordings.ready",
            recording_id=recording.id,
            points=len(recording.key_points),
            actions=len(recording.action_items),
            # How many action items named somewhere, and how many are the
            # speaker's own. Both counts rather than the words themselves:
            # these are somebody's private notes and a log is the wrong place
            # for them, but a count is enough to tell three failures apart
            # that otherwise look identical from a bug report — the model did
            # not set `where`, the task was never extracted at all, or it was
            # extracted and the screen did not show it.
            with_place=sum(
                1 for item in recording.action_items if str(item.get("where") or "").strip()
            ),
            for_me=sum(1 for item in recording.action_items if item.get("for_me") is True),
            spoken=recording.spoken_language,
            read_in=recording.language,
        )
        return recording

    async def _make_the_reading_readable(self, recording: Recording) -> None:
        """Put the summary into the language that was asked for.

        Only when it is not already. The check is mechanical — the script the
        text is written in, against the script the chosen language uses — and
        it is deliberately narrow: it fires on an English chip that produced
        Devanagari, or a Hindi chip that produced romanised Latin, and not on
        an English summary that happens to contain one Telugu name.

        Repaired through the existing translation prompt rather than by asking
        for the summary again. A second reading would be a second judgement of
        the same meeting, free to disagree with the first about what was
        decided; a translation can only disagree about words.

        Failure is not fatal and nothing is marked `failed`. A summary in the
        wrong language is worse than one in the right language and much better
        than none, which is what raising here would produce.
        """
        wanted = languages.get(recording.language).script
        fields = [recording.summary or "", *(str(point) for point in recording.key_points or [])]
        fields += [str(item.get("what") or "") for item in recording.action_items or []]
        wrong = [field for field in fields if scripts.is_mixed(field, expected=wanted)]
        if not wrong:
            return

        log.info(
            "recordings.reading_in_the_wrong_script",
            recording_id=recording.id,
            asked_for=recording.language,
            wanted_script=wanted,
            found=scripts.script_of(recording.summary),
            fields=len(wrong),
        )
        try:
            result = await self.llm.extract(
                system=_translate_system(recording.language),
                prompt=json.dumps(
                    {
                        "summary": recording.summary,
                        "key_points": recording.key_points,
                        "action_items": recording.action_items,
                    },
                    ensure_ascii=False,
                ),
                schema=SUMMARY_SCHEMA,
                max_tokens=2048,
            )
        except Exception as exc:
            log.warning(
                "recordings.repair_failed",
                recording_id=recording.id,
                error=type(exc).__name__,
            )
            return

        data = result.data
        summary = str(data.get("summary") or "").strip()
        if not summary:
            return
        recording.summary = summary
        recording.key_points = [
            str(point) for point in (data.get("key_points") or []) if str(point).strip()
        ]
        items = [item for item in (data.get("action_items") or []) if isinstance(item, dict)]
        # The decisions are kept from the original and only the words are
        # replaced — `for_me`, `importance`, `confidence` and `due_at` are
        # judgements about the meeting, and a translation pass must not get a
        # second vote on them. The same rule `_translate_items` follows.
        if len(items) == len(recording.action_items or []):
            recording.action_items = [
                {**original, **{key: new[key] for key in ("what", "who", "due") if key in new}}
                for original, new in zip(recording.action_items, items, strict=True)
            ]
        log.info("recordings.reading_repaired", recording_id=recording.id)

    async def _translate_segments(
        self, recording: Recording, language: str
    ) -> list[dict[str, str]] | None:
        """The transcript's turns, translated, or None if that could not be done.

        Returns None rather than raising, and that is the whole shape of the
        decision: the summary has already been translated by the time this
        runs, and losing it because an hour of talking would not fit through
        a model is a bad trade. A missing transcript translation shows the
        spoken words instead — the previous behaviour, which was never
        unusable, only unreadable to somebody who does not speak the
        language.

        The count check is load-bearing. These entries line up positionally
        with speaker labels and timestamps that are deliberately not sent to
        the model, so a list of the wrong length does not mangle a sentence,
        it reattributes every turn after the gap to the wrong person. A
        meeting where the wrong person appears to have agreed to something is
        worse than one nobody can read.
        """
        turns = list(recording.segments or [])
        if not turns:
            return None

        try:
            result = await self.llm.extract(
                system=_translate_system(language),
                prompt=json.dumps(
                    {"segments": [str(turn.get("text") or "") for turn in turns]},
                    ensure_ascii=False,
                ),
                schema=TRANSCRIPT_SCHEMA,
                # An hour of conversation. Generous, because the failure mode
                # of being too small is a transcript that stops mid-meeting.
                max_tokens=16384,
            )
        except Exception as exc:
            log.warning(
                "recordings.transcript_not_translated",
                recording_id=recording.id,
                language=language,
                error=type(exc).__name__,
            )
            return None

        translated = result.data.get("segments")
        if not isinstance(translated, list) or len(translated) != len(turns):
            log.warning(
                "recordings.transcript_misaligned",
                recording_id=recording.id,
                language=language,
                sent=len(turns),
                received=len(translated) if isinstance(translated, list) else None,
            )
            return None

        # Speaker and timestamp from the original, words from the
        # translation. The model never saw the labels, so it cannot have
        # changed them.
        return [
            {
                "start": str(turn.get("start") or ""),
                "speaker": str(turn.get("speaker") or ""),
                "text": str(text),
            }
            for turn, text in zip(turns, translated, strict=True)
        ]

    async def _translate_items(
        self, recording: Recording, language: str
    ) -> list[dict[str, Any]] | None:
        """The action items, translated, or None if that could not be done.

        Only the words. `due_at`, `importance` and `for_me` are decisions
        rather than prose and are carried over from the original — a model
        asked to repeat them has a chance to change them, and a changed
        `importance` is a reminder that wakes somebody at three in the
        morning.
        """
        items = [item for item in (recording.action_items or []) if isinstance(item, dict)]
        if not items:
            return None

        try:
            result = await self.llm.extract(
                system=_translate_system(language),
                prompt=json.dumps({"action_items": items}, ensure_ascii=False),
                schema=ITEMS_SCHEMA,
                max_tokens=4096,
            )
        except Exception as exc:
            log.warning(
                "recordings.items_not_translated",
                recording_id=recording.id,
                language=language,
                error=type(exc).__name__,
            )
            return None

        translated = result.data.get("action_items")
        if not isinstance(translated, list) or len(translated) != len(items):
            # Positional, like the transcript's turns: a short list would
            # attach one person's commitment to another person's name.
            log.warning(
                "recordings.items_misaligned",
                recording_id=recording.id,
                language=language,
                sent=len(items),
                received=len(translated) if isinstance(translated, list) else None,
            )
            return None

        return [
            {
                **original,
                "what": str(new.get("what") or original.get("what") or ""),
                "who": new.get("who") if isinstance(new, dict) else original.get("who"),
                "due": new.get("due") if isinstance(new, dict) else original.get("due"),
            }
            for original, new in zip(items, translated, strict=True)
            if isinstance(new, dict)
        ]

    async def _translate_tracked(
        self, recording: Recording, language: str
    ) -> dict[str, str] | None:
        """The titles of the tasks this recording created, by obligation id.

        The roster under a recording reads from the obligation rows, not from
        the summary, so nothing in the translation bundle covered it: an
        English reading showed "Being tracked: ఒక థమ్స్ అప్ తీసుకోరావాలి".

        Keyed by id rather than positional, because the roster is a different
        list from the action items — a task can be dismissed, deleted or
        confirmed between the two being read, and a positional map would then
        put one task's words under another's.

        The rows themselves are untouched. The obligation's `task` is what
        somebody said they would do, in the language they said it in, and
        that is the record; this is a rendering of it for one reader.
        """
        rows = list(
            await self.db.scalars(
                select(Obligation).where(
                    Obligation.source_kind == "recording",
                    Obligation.source_id == recording.id,
                    Obligation.deleted_at.is_(None),
                )
            )
        )
        if not rows:
            return None

        try:
            result = await self.llm.extract(
                system=_translate_system(language),
                prompt=json.dumps({"segments": [row.task for row in rows]}, ensure_ascii=False),
                schema=TRANSCRIPT_SCHEMA,
                max_tokens=4096,
            )
        except Exception as exc:
            log.warning(
                "recordings.tasks_not_translated",
                recording_id=recording.id,
                language=language,
                error=type(exc).__name__,
            )
            return None

        translated = result.data.get("segments")
        if not isinstance(translated, list) or len(translated) != len(rows):
            return None
        return {row.id: str(text) for row, text in zip(rows, translated, strict=True)}

    async def translate(self, *, owner_id: str, recording_id: str, language: str) -> Recording:
        """The same recording, read in another language.

        The transcript included, which reverses what this used to do. The
        argument against was that a translated transcript is a different
        document and that is how a quote gets attributed to somebody who
        never said it — true, and not the point. Somebody who cannot read
        Telugu gets nothing at all from a Telugu transcript, so the choice
        was never "the real words or a translation of them", it was "a
        translation or an unreadable page". The real words are still one tap
        away, which is the part that answers the original objection.

        Two calls rather than one, because a summary is four sentences and a
        transcript is an hour of talking. Sharing a request would let the
        long one decide the token budget for the short one, and a truncated
        summary is worse than a slow one.

        Cached on the row, per language, not per viewer: nine people reading
        one meeting in two languages cost two translations. A person flipping
        between languages to compare pays for each language once.
        """
        recording = await self.get(owner_id=owner_id, recording_id=recording_id)
        if recording.status != "ready" or not recording.summary:
            raise ValidationError("That recording has not been read yet.")

        # Cached, per language. A person flipping between two to compare them
        # pays for each once rather than once per glance.
        if language in recording.translations:
            return recording

        # Asked for the language it was spoken in. There is nothing to do and
        # nothing to store: the recording *is* that language.
        #
        # Storing one anyway is not harmless, which is why this is a guard and
        # not an optimisation. A bundle whose `segments` exist tells the
        # clients the transcript on screen is a rendering, so they offer
        # "show what was actually said" — on a Telugu transcript, in Telugu,
        # beside a Telugu heading. Which is what happened: a Telugu
        # conversation recorded under the English chip, read in Telugu, came
        # back through a Telugu-to-Telugu round trip and then announced
        # itself as a translation of itself.
        if _same_language(recording.spoken_language, language):
            log.info(
                "recordings.translation_skipped",
                recording_id=recording.id,
                language=language,
                reason="that is the language it was spoken in",
            )
            return recording

        # Asked for the language the reading is already written in.
        #
        # Usually nothing to do. But the summary being in English says
        # nothing about the transcript: the chip decides what the summary is
        # written in, and somebody can hold a Telugu conversation with the
        # English chip selected — which is exactly what happened. The summary
        # came back in English, the transcript came back as the Telugu that
        # was spoken, and this method returned early because the two
        # languages "matched". The transcript could not be read and nothing
        # on the screen could reach it.
        #
        # So when the spoken language differs, the transcript still needs
        # translating even though the summary does not. One call instead of
        # two, and the summary is copied across rather than translated into
        # the language it is already in — which would be a second judgement
        # of the same meeting, quietly disagreeing with the first.
        # Asked for the language the reading is supposedly already in.
        #
        # "Supposedly" is the correction. This used to copy the summary across
        # unchanged on the strength of `language == recording.language`, which
        # is a comparison between two *requests* and proves nothing about the
        # text. When the extraction answered in Hindi under an English chip,
        # this branch dutifully stored the Hindi as the English translation —
        # so switching chips changed nothing on screen, which is exactly what
        # was reported.
        #
        # Extraction now repairs the reading at the source, so this should be
        # true. It is checked anyway: a row written before that repair existed
        # is still in the database, and this is the one place that can still
        # put it right.
        if language == recording.language and not scripts.is_mixed(
            recording.summary, expected=languages.get(language).script
        ):
            if _same_language(recording.spoken_language, language):
                return recording
            segments = await self._translate_segments(recording, language)
            # The action items as well, and that was the gap.
            #
            # The summary and the key points come back in the chip's language
            # because the model was told to write them that way. The action
            # items do not: `what` is the commitment as it was *said*, which
            # is the right thing to extract — "ఒక థమ్స్ అప్ తీసుకోరావాలి" is
            # what somebody actually asked for — and the wrong thing to leave
            # on a screen somebody is reading in English. So an English
            # summary sat above a Telugu action item, and the Telugu was the
            # one line that mattered.
            items = await self._translate_items(recording, language)
            tasks = await self._translate_tracked(recording, language)
            if segments is None and items is None and tasks is None:
                return recording
            recording.translations = {
                **recording.translations,
                language: {
                    "summary": recording.summary or "",
                    "key_points": list(recording.key_points or []),
                    "action_items": items
                    if items is not None
                    else list(recording.action_items or []),
                    **({"segments": segments} if segments is not None else {}),
                    **({"tasks": tasks} if tasks is not None else {}),
                },
            }
            await self.db.flush()
            log.info(
                "recordings.transcript_translated",
                recording_id=recording.id,
                language=language,
                spoken=recording.spoken_language,
                items=0 if items is None else len(items),
                tasks=0 if tasks is None else len(tasks),
            )
            return recording

        payload = {
            "summary": recording.summary,
            "key_points": recording.key_points,
            "action_items": recording.action_items,
        }
        try:
            result = await self.llm.extract(
                system=_translate_system(language),
                prompt=json.dumps(payload, ensure_ascii=False),
                schema=SUMMARY_SCHEMA,
                max_tokens=2048,
            )
        except ProviderError as exc:
            raise ValidationError(str(exc)) from exc
        except Exception as exc:
            raise ValidationError(f"That could not be translated ({type(exc).__name__}).") from exc

        data = result.data

        # The transcript, in its own call. Failure here is not failure of the
        # whole translation: the summary is the part most people read, and a
        # transcript that could not be translated falls back to the spoken
        # words — which is exactly what used to be shown always.
        segments = await self._translate_segments(recording, language)
        # And the titles of the tasks this recording created, which live in
        # their own rows and so are not in the payload above.
        tasks = await self._translate_tracked(recording, language)

        # Reassigned rather than mutated: SQLAlchemy does not see an in-place
        # change to a JSONB dict, and the write would be silently dropped.
        recording.translations = {
            **recording.translations,
            language: {
                "summary": str(data.get("summary") or "").strip(),
                "key_points": [str(p) for p in (data.get("key_points") or []) if str(p).strip()],
                "action_items": [
                    item for item in (data.get("action_items") or []) if isinstance(item, dict)
                ],
                # Absent when the transcript could not be translated, which
                # the clients read as "show the spoken words".
                **({"segments": segments} if segments is not None else {}),
                **({"tasks": tasks} if tasks is not None else {}),
            },
        }
        await self.db.flush()
        log.info("recordings.translated", recording_id=recording.id, language=language)
        return recording

    # -- the rest ---------------------------------------------------------
    async def get(self, *, owner_id: str, recording_id: str) -> Recording:
        recording = await self.db.get(Recording, recording_id)
        # Not "forbidden": confirming that a recording with this id exists
        # is itself a leak.
        if recording is None or recording.owner_id != owner_id:
            raise NotFoundError("That recording no longer exists.")
        return recording

    async def list_for(self, *, owner_id: str, kind: str | None = None) -> list[Recording]:
        query = select(Recording).where(Recording.owner_id == owner_id)
        if kind:
            query = query.where(Recording.kind == kind)
        rows = await self.db.scalars(query.order_by(Recording.created_at.desc()).limit(200))
        return list(rows)

    async def rename(self, *, owner_id: str, recording_id: str, title: str) -> Recording:
        cleaned = (title or "").strip()
        if not cleaned:
            raise ValidationError("A recording needs a name.")
        recording = await self.get(owner_id=owner_id, recording_id=recording_id)
        recording.title = cleaned[:200]
        await self.db.flush()
        return recording

    async def set_speakers(
        self,
        *,
        owner_id: str,
        recording_id: str,
        speakers: dict[str, tuple[str | None, str | None]],
    ) -> Recording:
        """Record who each voice in the transcript belongs to.

        The person was in the room, which makes this the best evidence the
        product will ever have about a recording — better than diarisation,
        which can only say that two voices differ, and better than the
        extraction's guess at whether a sentence sounded like it was for the
        reader. So it is accepted as given, with two limits.

        **Only labels this transcript actually contains.** A map keyed on
        voices that never spoke would grow with every version of the app that
        got the spelling slightly different, and nothing would ever notice:
        the lookups would simply miss. Refusing an unknown label turns a
        client bug into an error message instead of a feature that silently
        stops working.

        **Only people the owner already shares a conversation with**, or the
        owner themselves. The same rule `ObligationEngine._known_to` applies
        for the same reason — attribution turns these ids into obligations,
        and a map that accepted any id would be a way to put work on a
        stranger's list from a recording they were never part of.

        A name with no `user_id` is fine and is the point of that case:
        plenty of people in a recording are not in the app, and their words
        still deserve their name above them.
        """
        recording = await self.get(owner_id=owner_id, recording_id=recording_id)

        known = set(speaker_rules.labels_in(recording.segments))
        unknown = sorted(
            {
                speaker_rules.canonical_label(raw) or raw.strip()
                for raw in speakers
                if (speaker_rules.canonical_label(raw) or raw.strip()) not in known
            }
        )
        if unknown:
            raise ValidationError(
                f"This recording has no {unknown[0]}. "
                f"The voices in it are: {', '.join(known) or 'none yet'}."
            )

        wanted = {user_id for user_id, _ in speakers.values() if user_id and user_id != owner_id}
        if wanted:
            allowed = set(
                (
                    await self.db.scalars(
                        select(ConversationMember.user_id)
                        .where(
                            ConversationMember.conversation_id.in_(
                                select(ConversationMember.conversation_id).where(
                                    ConversationMember.user_id == owner_id
                                )
                            )
                        )
                        .where(ConversationMember.user_id.in_(wanted))
                    )
                ).all()
            )
            strangers = wanted - allowed
            if strangers:
                raise ValidationError("You can only name people you have a conversation with.")

        # A name to print, filled from the profile when the app sent an id
        # alone. Snapshotted rather than joined on every read: the transcript
        # has to stay readable after the account is deleted, which is the
        # reason both halves are stored at all.
        rows = (
            await self.db.execute(
                select(Profile.user_id, Profile.display_name).where(
                    Profile.user_id.in_({user_id for user_id, _ in speakers.values() if user_id})
                )
            )
        ).all()
        names: dict[str, str | None] = {row[0]: row[1] for row in rows}

        voices: dict[str, speaker_rules.Voice] = {}
        for raw, (user_id, name) in speakers.items():
            label = speaker_rules.canonical_label(raw)
            if label is None:
                continue
            voices[label] = speaker_rules.Voice(
                user_id=user_id,
                name=(name or "").strip() or (names.get(user_id or "") if user_id else None),
            )

        recording.speakers = speaker_rules.write_map(voices)
        await self.db.flush()
        log.info(
            "recordings.speakers_set",
            recording_id=recording_id,
            voices=len(recording.speakers),
            in_transcript=len(known),
        )
        return recording

    async def delete(self, *, owner_id: str, recording_id: str) -> None:
        """Gone, audio included.

        The object goes first: a row deleted while its audio survives is a
        file nobody can reach and nobody can delete, billed forever.
        """
        recording = await self.get(owner_id=owner_id, recording_id=recording_id)
        if recording.storage_key:
            try:
                await self.storage.delete_object(storage_key=recording.storage_key)
            except Exception as exc:
                log.warning("recordings.audio_delete_failed", error=type(exc).__name__)
        await self.db.delete(recording)

    async def playback_url(self, *, owner_id: str, recording_id: str) -> str:
        recording = await self.get(owner_id=owner_id, recording_id=recording_id)
        if not recording.storage_key:
            raise NotFoundError("That recording has no audio.")
        return await self.storage.presign_download(storage_key=recording.storage_key)


def _default_title(kind: str) -> str:
    """What to call it before anybody has. Nobody names a meeting first."""
    what = "Call" if kind == "call" else "Meeting"
    return f"{what} · {dt.datetime.now(dt.UTC).strftime('%d %b, %I:%M %p').lstrip('0')}"


def _same_language(left: str | None, right: str | None) -> bool:
    """Whether two tags name the same language, ignoring the region.

    `te` and `te-IN` are the same language, and a transcript must not be
    translated from Telugu into Telugu because the tags are spelled
    differently. `None` on either side means unknown, which is not a match:
    for a recording read before the spoken language was asked about, "we do
    not know" has to leave the door open rather than assert they agree.
    """
    if not left or not right:
        return False
    return left.split("-")[0].lower() == right.split("-")[0].lower()


def _language_tag(raw: object) -> str | None:
    """A BCP-47-ish tag from a model, or None if it is not one.

    Narrow on purpose. This value decides whether the transcript gets
    translated, so "Telugu" or "the speakers used Telugu mostly" must not be
    stored as if it were a tag — it would never match any chip and the
    transcript would be translated on every open, once per request, for ever.
    """
    if not isinstance(raw, str):
        return None
    tag = raw.strip()
    if not (2 <= len(tag) <= 16):
        return None
    head, _, tail = tag.partition("-")
    if not head.isalpha() or not 2 <= len(head) <= 3:
        return None
    if tail and not tail.replace("-", "").isalnum():
        return None
    return tag


def _spoken_language(claimed: str | None, spoken: str) -> str | None:
    """The language of the audio, with the model's answer checked.

    `spoken` is the transcript's *words*, with the speaker labels and
    timestamps removed — see the call site for why that distinction decided
    whether this function worked at all.

    A model reported Telugu speech as `hi-IN`. The transcript it had just
    written was in Telugu characters, so the claim was refutable without
    asking anything — and the consequence of accepting it was not academic:
    `spoken_language` decides whether the transcript gets translated and what
    "show what was actually said" offers, so a wrong one makes the real words
    unreachable.

    Only *positive* evidence overrules the model. Telugu characters disprove
    "Hindi"; romanised Telugu disproves nothing, because every language here
    can be written in Latin letters and romanised output is most of what the
    recogniser returns. When the characters contradict the claim, the claim is
    dropped rather than replaced: `None` means "nobody knows", which is
    honest, and inventing a language from a script would get Hindi and Marathi
    the wrong way round at the first opportunity.
    """
    if claimed is None:
        return None
    if not languages.is_known(claimed):
        # Kept as given. A tag outside the registry is a language the product
        # does not support rather than a wrong answer, and there is nothing
        # here to check it against.
        return claimed
    if scripts.contradicts(spoken, claimed_script=languages.get(claimed).script):
        log.info(
            "recordings.spoken_language_refuted",
            claimed=claimed,
            transcript_script=scripts.script_of(spoken),
        )
        return None
    return claimed


def _as_segments(transcript: str) -> list[dict[str, str]]:
    """Split a diarised transcript into turns.

    Best-effort and non-fatal: the transcript itself is the record, and
    these only exist so a client can show who said what without parsing
    prose. A line that does not match the shape becomes a segment with no
    speaker rather than being dropped — losing a sentence to a regex is
    worse than an unlabelled one.
    """
    import re

    # `\s*` inside the brackets is not decoration: production returns
    # "[ 00:04 ] Speaker 2: ..." with spaces around the timestamp, and a
    # pattern that demanded the digits immediately after the bracket matched
    # none of it. Every line fell to the unlabelled fallback, so the
    # transcript was right and the speakers had vanished — which looked like
    # the model failing to diarise when it had done so perfectly.
    stamp = r"\[?\s*(\d{1,2}:(?:\d{2}:)?\d{2})\s*\]?"
    speaker = r"(Speaker\s*\d+)"
    pattern = re.compile(rf"^\s*{stamp}\s*{speaker}\s*:\s*(.*)$", re.IGNORECASE)
    alt = re.compile(rf"^\s*{speaker}\s*{stamp}\s*:\s*(.*)$", re.IGNORECASE)

    segments: list[dict[str, str]] = []
    for line in transcript.splitlines():
        if not line.strip():
            continue
        found = pattern.match(line)
        if found:
            segments.append(
                {"start": found.group(1), "speaker": found.group(2), "text": found.group(3).strip()}
            )
            continue
        found = alt.match(line)
        if found:
            segments.append(
                {"start": found.group(2), "speaker": found.group(1), "text": found.group(3).strip()}
            )
            continue
        segments.append({"start": "", "speaker": "", "text": line.strip()})
    return segments
