"""Turning a spoken name into a person.

This is the hardest thing Tok-Tok does, and the thing most likely to lose a
user's trust, so it lives here as pure functions: no database, no network, no
framework. Everything it needs arrives as arguments, which means its accuracy
can be measured on a fixed set of cases rather than guessed at.

The problem is not string matching. Someone speaking Telugu says a name that
was typed in Latin; someone speaking Hinglish says "Abhi" for "Abhilash";
two people in the same address book are called Priya. Five signals, each
catching a different failure:

  exact      the name as typed, after normalising
  phonetic   what it sounds like, compared across scripts
  fuzzy      trigram overlap, for slips and partial names
  embedding  semantic nearness, once real embeddings exist (P6)
  prior      who this person actually talks to

The scores combine, but the **decision** is not just "is the best score high".
It is also "is the best score clearly ahead of the second". Two candidates at
0.9 apiece is the most dangerous case in the whole product: maximum confidence
and maximum ambiguity at the same time. Separation is checked explicitly.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal

import jellyfish
from unidecode import unidecode

TargetType = Literal["user", "group"]
Decision = Literal["confident", "ambiguous", "unresolved"]

# ---------------------------------------------------------------------------
# Evidence ceilings and thresholds
# ---------------------------------------------------------------------------
# Each signal is independent evidence that two names denote the same person,
# so the strongest one carries rather than being averaged with the weak ones.
# A weighted sum dilutes: someone saying "Mira" for "Meera" is a *perfect*
# phonetic match, and averaging it with a poor spelling overlap buries it.
#
# Each ceiling is how much that kind of evidence is worth when it is total.
CEILING: dict[str, float] = {
    # The name as typed. The only signal that cannot be wrong.
    "exact": 1.00,
    # Same word once romanised — different characters, same name.
    # Discounted because transliteration is lossy.
    "cross_script": 0.95,
    # Every part of the shorter name sounds like a part of the longer one,
    # and the spellings are close. "Abhilash Reddy" for "Abhilash".
    "phonetic_corroborated": 0.90,
    # Sounds the same but looks quite different. Probably right, worth asking.
    "phonetic_alone": 0.74,
    # Spelling overlap only.
    "fuzzy": 0.85,
    "embedding": 0.80,
}

# Above this spelling overlap, a phonetic match counts as corroborated.
CORROBORATION_FUZZY = 0.30

# The prior multiplies rather than adds. Talking to someone often must never
# turn a bad name match into a good one — it may only separate two matches
# that are already equally good.
PRIOR_INFLUENCE = 0.15

# Below this, we have not recognised the name at all and must ask.
MIN_CONFIDENCE = 0.55

# At or above this, and clearly ahead, a message may send on its own with an
# undo window. Deliberately high: the cost of asking is a tap, and the cost of
# being wrong is a private message delivered to the wrong person.
AUTO_SEND_CONFIDENCE = 0.82

# How far ahead the winner must be. Without this, two people called Priya both
# score 0.95 and the higher one wins by a rounding error.
MIN_SEPARATION = 0.12

# Honorifics and vocative particles that attach to names in the languages this
# product is for. "Abhilash garu" and "Uday ji" are the same people.
HONORIFICS = frozenset(
    {
        "garu",
        "ji",
        "sir",
        "madam",
        "ma'am",
        "anna",
        "akka",
        "bhai",
        "bhaiya",
        "didi",
        "sahab",
        "saheb",
        "mr",
        "mrs",
        "ms",
        "dr",
        "shri",
        "smt",
    }
)

# Words that name a collection rather than the collection itself. Somebody
# saying "the developer group" and an admin who titled it "developer" mean
# the same room, and neither spelling is more correct than the other.
#
# Stripped from both sides, exactly as honorifics are, so the comparison is
# symmetric: "Engineering Team" and "engineering" match, and so do "dev
# group" and "Dev Group". Left in, a title has to be repeated word for word
# to be found, which is not how anyone speaks about a group they are in.
COLLECTIVES = frozenset(
    {
        "group",
        "groups",
        "team",
        "teams",
        "channel",
        "squad",
        "folks",
        "everyone",
        "everybody",
        "all",
        "people",
        "guys",
    }
)

# Articles, for the same reason. "The marketing group" and "Marketing" are
# one room, and an article carries no part of the name.
ARTICLES = frozenset({"the", "a", "an"})

# Both are stripped by the same pass, and under the same condition: never
# down to nothing.
_NAME_NOISE = COLLECTIVES | ARTICLES

_WHITESPACE = re.compile(r"\s+")
_PUNCTUATION = re.compile(r"[^\w\s]", flags=re.UNICODE)


# ---------------------------------------------------------------------------
# Text shaping
# ---------------------------------------------------------------------------
def normalise(text: str) -> str:
    """Casefold, strip punctuation and honorifics, collapse whitespace.

    NFKC first so that visually identical characters compare equal — Indic
    scripts have several ways to encode the same syllable.
    """
    folded = unicodedata.normalize("NFKC", text).casefold().strip()
    folded = _PUNCTUATION.sub(" ", folded)
    words = [w for w in _WHITESPACE.split(folded) if w and w not in HONORIFICS]

    # Collectives and articles come off only when something is left behind.
    # A group someone actually titled "Team" keeps its name; "the team" said
    # on its own names nothing in particular and is allowed to reduce to
    # nothing, which the callers already treat as "no name was said".
    without = [w for w in words if w not in _NAME_NOISE]
    return " ".join(without if without else words)


def verbatim(text: str) -> str:
    """Casefolded and whitespace-collapsed, and *nothing else*.

    The counterpart to `normalise`, for the one comparison normalising would
    ruin. `normalise` strips honorifics — "anna", "garu", "ji" — which is
    right when comparing two ordinary names, because they are terms of
    address rather than parts of a name.

    It is exactly wrong when the honorific *is* the distinguishing word.
    Somebody with two Haris in their contacts writes "Hari anna" against one
    of them precisely because that is what they call him; normalised, that
    alias becomes "hari" and matches both, so the one thing capable of
    answering the question becomes another way of asking it.

    So an alias somebody typed is compared as typed. Punctuation is left in
    too: there is no honorific list to apply and no reason to guess.
    """
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def latinise(text: str) -> str:
    """A Latin approximation, so scripts can be compared at all.

    ``unidecode`` turns ఉదయ్ into "udy" and अभिलाष into "abhilaass". Neither is
    a correct romanisation, but both are *consistent*, which is all a
    comparison needs.
    """
    return normalise(unidecode(normalise(text)))


def phonetic_key(text: str) -> str:
    """Metaphone over the whole Latin form, as one string.

    Scoring uses :func:`token_containment` instead, which compares word by
    word. This stays because it is the clearest way to see *why* two names
    match when investigating a misroute.

    Applied after transliteration on purpose: metaphone knows nothing about
    Telugu, but it knows plenty about the Latin approximation of Telugu.
    """
    latin = latinise(text)
    if not latin:
        return ""
    return "".join(jellyfish.metaphone(part) for part in latin.split())


def trigrams(text: str) -> set[str]:
    """Padded character trigrams, matching what pg_trgm does in the database."""
    padded = f"  {text} "
    return {padded[i : i + 3] for i in range(len(padded) - 2)}


def trigram_similarity(left: str, right: str) -> float:
    """Jaccard over trigram sets — the same measure pg_trgm reports."""
    if not left or not right:
        return 0.0
    a, b = trigrams(left), trigrams(right)
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def phonetic_tokens(text: str, romanised: str | None = None) -> tuple[str, ...]:
    """One metaphone code per word of the Latin form.

    ``romanised`` replaces this function's own romanisation when the caller
    has a better one. It matters more than it sounds: metaphone knows nothing
    about Telugu, so it works on whatever Latin approximation it is handed,
    and ``unidecode``'s approximation of Telugu is poor enough to lose the
    match entirely. ``అభిలాష్`` romanises to ``abh l ss`` — three fragments,
    vowels dropped, the ష rendered "ss" where Devanagari's ष gives "sh" — so
    its metaphone is ABHLS against ABHLX for "Abhilash", and a name that is
    obviously the same name to any person scores nothing.
    """
    latin = latinise(romanised) if romanised else latinise(text)
    return tuple(jellyfish.metaphone(part) for part in latin.split() if part)


def token_containment(spoken: str, surface: str, romanised: str | None = None) -> float:
    """How completely the shorter name is contained in the longer, by sound.

    People refer to each other by a *part* of a name — a first name, a
    surname, a name without the family name their contact card carries. So
    "Sharma" should match "Priya Sharma", and "Abhilash Reddy" should match
    "Abhilash", at full strength in both directions.

    Comparing whole strings cannot do this: the extra word drags the score
    down exactly when the match is obvious to a person.
    """
    left, right = phonetic_tokens(spoken, romanised), phonetic_tokens(surface)
    if not left or not right:
        return 0.0

    shorter, longer = (left, right) if len(left) <= len(right) else (right, left)
    available = list(longer)

    matched = 0
    for token in shorter:
        # Each token of the longer name may only be claimed once, or a
        # repeated word would match twice.
        for index, other in enumerate(available):
            if token and token == other:
                matched += 1
                del available[index]
                break

    return matched / len(shorter)


def cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    norm_left = sum(a * a for a in left) ** 0.5
    norm_right = sum(b * b for b in right) ** 0.5
    if norm_left == 0 or norm_right == 0:
        return 0.0
    # Clamp: cosine is in [-1, 1] and a negative similarity is just "unrelated".
    similarity: float = dot / (norm_left * norm_right)
    return max(0.0, min(1.0, similarity))


# ---------------------------------------------------------------------------
# Candidates
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Candidate:
    """Someone or something a message could be routed to."""

    target_id: str
    target_type: TargetType
    #: What a row or a notification calls them. The first name, for a person.
    display_name: str
    #: Both halves, for the one moment the second half is the entire point.
    #:
    #: A picker that has to ask "which Priya?" and answers itself with
    #: "Priya" and "Priya" has asked a question it refuses to help with. The
    #: full name is what distinguishes them, so it is what the picker shows
    #: and what the "too close to call" sentence names.
    #:
    #: Defaulted to empty rather than required, because a group has no such
    #: thing and neither does a caller that has not been taught about it.
    #: Read through `label`, never directly.
    full_name: str = ""
    # Every spelling this target answers to, including the display name.
    name_variants: tuple[str, ...] = ()
    # How much this speaker talks to them, already normalised to 0..1 by the
    # caller — the resolver does not know the population it is ranking within.
    prior: float = 0.0
    embedding: tuple[float, ...] | None = None
    # True when this came from the organisation directory rather than the
    # speaker's own contacts or groups. It changes nothing about scoring —
    # a colleague's name matches exactly as well either way — and everything
    # about whether the result may send without being shown to anyone.
    from_directory: bool = False

    @property
    def label(self) -> str:
        """The longest true name for this target, for showing to a person.

        The full name when there is one, and the display name otherwise.
        Used wherever two candidates sit side by side and have to be told
        apart by eye — the picker, and the sentence explaining why the
        product is asking.
        """
        return self.full_name.strip() or self.display_name

    def surfaces(self) -> tuple[str, ...]:
        """Everything worth comparing a spoken name against."""
        seen: list[str] = []
        for value in (self.display_name, self.full_name, *self.name_variants):
            cleaned = (value or "").strip()
            if cleaned and cleaned not in seen:
                seen.append(cleaned)
        return tuple(seen)


@dataclass(frozen=True, slots=True)
class ScoredCandidate:
    candidate: Candidate
    confidence: float
    # Kept per candidate so a misroute can be explained afterwards rather than
    # guessed at. This is what goes into the audit record.
    signals: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Resolution:
    spoken: str
    ranked: tuple[ScoredCandidate, ...]
    decision: Decision
    reason: str

    @property
    def best(self) -> ScoredCandidate | None:
        return self.ranked[0] if self.ranked else None

    @property
    def requires_confirmation(self) -> bool:
        return self.decision != "confident"


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
def score_candidate(
    spoken: str,
    candidate: Candidate,
    spoken_embedding: tuple[float, ...] | None = None,
    *,
    romanised: str | None = None,
) -> ScoredCandidate:
    """Score one candidate against a spoken name.

    Every surface the candidate answers to is scored independently and the
    best one wins: someone whose display name is "Priya Sharma" but who also
    answers to "Priya" must match "Priya" at full strength, not at the average
    of their two names.

    ``romanised`` is a Latin spelling of the same name from a better source
    than this module's own transliteration — the extraction model's, which
    hears ``అభిలాష్`` and writes "Abhilash". It replaces the romanisation and
    nothing else: ``exact`` still compares what was actually said, because a
    model's spelling of a name is not the name as typed and must not be
    treated as the one signal that cannot be wrong. Everything downstream of
    romanisation already carries the right discount — ``cross_script`` is
    capped below ``exact`` precisely because transliteration is lossy.

    Measured against the real model on real transcripts, scoring the contact
    each one was meant to reach:

        అభిలాష్  -> Abhilash   0.170 -> 1.000
        श्रीधर   -> Sridhar    0.053 -> 1.000
        ఉదయ్     -> Uday       0.740 -> 1.000

    All three were under ``MIN_CONFIDENCE`` before, which is to say the app
    said "no match found" to a name it was holding in its own contact list.
    """
    spoken_norm = normalise(spoken)
    # The model's spelling when there is one. `or` rather than a presence
    # check: an empty string is a model that declined, not an instruction to
    # compare against nothing.
    spoken_latin = latinise(romanised or spoken)

    best_signals: dict[str, float] = {
        "exact": 0.0,
        "phonetic": 0.0,
        "fuzzy": 0.0,
        "embedding": 0.0,
    }
    best_base = 0.0

    for surface in candidate.surfaces():
        surface_norm = normalise(surface)
        surface_latin = latinise(surface)

        exact = 1.0 if spoken_norm and spoken_norm == surface_norm else 0.0
        cross_script = 1.0 if not exact and spoken_latin and spoken_latin == surface_latin else 0.0
        phonetic = token_containment(spoken, surface, romanised)
        fuzzy = trigram_similarity(spoken_latin, surface_latin)

        # Strongest available evidence, each capped by how much that kind of
        # evidence is worth.
        evidence = [
            CEILING["exact"] * exact,
            CEILING["cross_script"] * cross_script,
            CEILING["fuzzy"] * fuzzy,
        ]
        if phonetic > 0:
            ceiling = (
                CEILING["phonetic_corroborated"]
                if fuzzy >= CORROBORATION_FUZZY
                else CEILING["phonetic_alone"]
            )
            evidence.append(ceiling * phonetic)

        base = max(evidence)
        if base > best_base:
            best_base = base
            best_signals = {
                "exact": max(exact, cross_script * 0.95),
                "phonetic": phonetic,
                "fuzzy": fuzzy,
                "embedding": 0.0,
            }

    if spoken_embedding and candidate.embedding:
        similarity = cosine(spoken_embedding, candidate.embedding)
        best_signals["embedding"] = similarity
        best_base = max(best_base, CEILING["embedding"] * similarity)

    prior = max(0.0, min(1.0, candidate.prior))
    confidence = min(1.0, best_base * (1.0 + PRIOR_INFLUENCE * prior))

    return ScoredCandidate(
        candidate=candidate,
        confidence=round(confidence, 4),
        signals={
            **{k: round(v, 4) for k, v in best_signals.items()},
            "prior": round(prior, 4),
        },
    )


def resolve(
    spoken: str,
    candidates: list[Candidate],
    *,
    romanised: str | None = None,
    spoken_embedding: tuple[float, ...] | None = None,
    min_confidence: float = MIN_CONFIDENCE,
    auto_send_confidence: float = AUTO_SEND_CONFIDENCE,
    min_separation: float = MIN_SEPARATION,
) -> Resolution:
    """Rank candidates and decide whether we are sure enough to act.

    Returns ``confident`` only when the winner is both strong *and* clearly
    ahead. Everything else is a question for the user, which costs them a tap
    — far less than a message delivered to the wrong person.
    """
    if not spoken.strip():
        return Resolution(
            spoken=spoken, ranked=(), decision="unresolved", reason="nothing was said"
        )
    if not candidates:
        return Resolution(
            spoken=spoken, ranked=(), decision="unresolved", reason="no one to match against"
        )

    scored = sorted(
        (score_candidate(spoken, c, spoken_embedding, romanised=romanised) for c in candidates),
        key=lambda s: s.confidence,
        reverse=True,
    )
    ranked = tuple(scored[:5])
    best = ranked[0]

    if best.confidence < min_confidence:
        return Resolution(
            spoken=spoken,
            ranked=ranked,
            decision="unresolved",
            reason=f"closest match scored {best.confidence:.2f}, below {min_confidence:.2f}",
        )

    # Said word for word, and only one person answers to it.
    #
    # Checked before everything, because this is the case where somebody has
    # already answered the question the resolver is about to ask. "Hari anna"
    # is not a near-miss on two Haris — it is one of them, named with the
    # word that tells them apart.
    #
    # It has to be verbatim. The normalised comparison below strips "anna" as
    # a term of address, correctly for ordinary names and fatally here: both
    # candidates then match "hari" exactly, two exacts means ambiguous, and
    # the alias achieves nothing. See `verbatim`.
    #
    # Still exactly one, and still only a `user`. Two people who both answer
    # to the words that were said is the genuinely ambiguous case, and a
    # group keeps its confirmation however it was named.
    said_exactly = verbatim(spoken)
    answers_to = [
        one
        for one in scored
        if any(verbatim(surface) == said_exactly for surface in one.candidate.surfaces())
    ]
    if len(answers_to) == 1 and answers_to[0].candidate.target_type == "user":
        return Resolution(
            spoken=spoken,
            # The winner first, whatever it scored. A verbatim alias can
            # score below a namesake on the fuzzy signals — that is the
            # whole situation — and `best` has to be the person named.
            ranked=(answers_to[0], *(one for one in ranked if one is not answers_to[0])),
            decision="confident",
            reason=f'"{spoken.strip()}" is what one person is called, and only one',
        )

    # One exact match beats a crowd of sound-alikes.
    #
    # The case this is for: two Haris saved as "Hari Prasad" and "Hari
    # Kumar", and somebody says "Hari Prasad". That is an exact hit on one
    # surface and nothing at all on the other — but the loser still scores
    # 0.90, because "Hari" is wholly contained in "Hari Prasad" by sound and
    # a contained token corroborated by any fuzzy overlap reaches the
    # `phonetic_corroborated` ceiling. Separation comes out at 0.10, under
    # the 0.12 bar, and the clearest signal this resolver has is overruled by
    # the vaguest.
    #
    # Which is the wrong way round. Somebody who says a full name has done
    # the disambiguating themselves; refusing it and asking them to pick
    # between "Hari" and "Hari" is the product failing to listen. It is also
    # the whole reason a last name is collected — see `core/person_names.py`.
    #
    # Deliberately requires *exactly one* exact match. Two people whose
    # surfaces both contain the words that were said is the genuinely
    # ambiguous case and still falls through to the separation check below:
    # "Hari" against two Haris stays a question, which is the promise this
    # change must not break.
    #
    # Scoped to a `user` as well, so the group rule further down keeps its
    # last word: an exact group name is still confirmed before anything is
    # sent to everybody in it.
    exact = [one for one in scored if one.signals.get("exact", 0.0) >= 1.0]
    if len(exact) == 1 and exact[0] is best and best.candidate.target_type == "user":
        return Resolution(
            spoken=spoken,
            ranked=ranked,
            decision="confident",
            # Says the *spoken* words, not the display name. With two Haris
            # saved, "exactly matches Hari, and nobody else" is a sentence
            # that reads as a contradiction — the display name is the first
            # name, and the first name is precisely what did not decide it.
            reason=f'"{spoken.strip()}" is an exact match, and only for one person',
        )

    runner_up = ranked[1].confidence if len(ranked) > 1 else 0.0
    separation = best.confidence - runner_up
    if separation < min_separation:
        return Resolution(
            spoken=spoken,
            ranked=ranked,
            decision="ambiguous",
            # The dangerous case: high confidence in two different people at
            # once. Naming both in the reason makes the UI's question obvious.
            # Full names, not display names. "Priya and Priya are too close
            # to call" is a sentence that explains nothing and reads as a
            # bug; the whole content of the question is which Priya.
            reason=(
                f"{best.candidate.label} and {ranked[1].candidate.label} "
                f"are too close to call ({separation:.2f} apart)"
            ),
        )

    if best.confidence < auto_send_confidence:
        return Resolution(
            spoken=spoken,
            ranked=ranked,
            decision="ambiguous",
            reason=(
                f"scored {best.confidence:.2f}, below the "
                f"{auto_send_confidence:.2f} needed to send unprompted"
            ),
        )

    # A group is never sent to unprompted, however certain the name match is.
    # The blast radius is the whole point: one wrong word reaches everyone.
    if best.candidate.target_type == "group":
        return Resolution(
            spoken=spoken,
            ranked=ranked,
            decision="ambiguous",
            reason="groups are always confirmed before sending",
        )

    return Resolution(
        spoken=spoken,
        ranked=ranked,
        decision="confident",
        reason=f"clear match at {best.confidence:.2f}",
    )


def resolve_all(
    spoken_names: list[str],
    candidates: list[Candidate],
    *,
    romanised: list[str] | None = None,
    min_confidence: float = MIN_CONFIDENCE,
) -> list[Resolution]:
    """Resolve several names, never returning the same target twice.

    "Send this to Abhilash and Abhi" must reach one person once. Once a target
    is taken it is removed from the pool, so the second name resolves to
    whoever is next best rather than the same person again.

    ``romanised`` is the same names in Latin script, in the same order, from
    the extraction model. Positional, so a list of the wrong length is not
    quietly used against the wrong name — the whole list is ignored and every
    name falls back to this module's own transliteration, which is the
    behaviour that existed before the field did.
    """
    aligned = romanised if romanised and len(romanised) == len(spoken_names) else None

    remaining = list(candidates)
    resolutions: list[Resolution] = []

    for index, name in enumerate(spoken_names):
        resolution = resolve(
            name,
            remaining,
            romanised=aligned[index] if aligned else None,
            min_confidence=min_confidence,
        )
        resolutions.append(resolution)
        if resolution.decision == "confident" and resolution.best is not None:
            taken = resolution.best.candidate.target_id
            remaining = [c for c in remaining if c.target_id != taken]

    return resolutions
