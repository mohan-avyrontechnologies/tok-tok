"""Which of two people with the same name was meant, and when to just ask.

`core/resolver.py` scores names against candidates and says `confident`,
`ambiguous` or `unresolved`. This is the layer above it: the order in which
*context* gets consulted, and what the product does with an answer it cannot
reach.

## Why context comes first, and only when it is decisive

Two Haris in an address book produce `ambiguous` every time, for ever,
because the names really are identical. Scoring harder cannot fix that — the
information is not in the name. It is in everything around the name, and
there are four places worth looking:

**A pick they already made.** "When I say Hari, I mean this Hari." Checked
first and trusted absolutely. It is the only signal here that is a *stated
answer* rather than an inference, and the whole point of asking is to stop
asking.

**A name only one person answers to.** A full name, or an alias the owner
wrote down: "Hari anna", "Hari from office". This is the person doing the
disambiguating themselves, and refusing it would be the product declining to
hear what it just asked for. Handled inside `resolver.resolve`, which now
lets a single exact match win outright.

**The person in this conversation.** In a chat the candidate pool *is* the
other members, so this is structural rather than a rule — but it is the
strongest contextual signal there is, and it is why a name said in a direct
chat barely ever needs asking about.

**Who they actually talk to.** `Contact.interaction_score`, handed to the
resolver as a prior. Deliberately weak — `PRIOR_INFLUENCE` is 0.15 — because
"you message this Hari more" is evidence about the general case and the
sentence in front of us is a specific one. It can tip a close call; it cannot
carry one. That is what "prefer context when decisive" has to mean, or the
product is back to guessing with extra steps.

## And then it asks

When none of that settles it, nothing is assigned. Not to the better-scoring
Hari, not to the one messaged most — the task stays with whoever was
speaking, labelled "for Hari — which one? tap to pick", chasing nobody.

The two alternatives are both worse, and both have shipped. Guessing puts
somebody else's task on a person's list, which is the most expensive thing
this product can do because the cost lands on someone who never chose to use
it. Dropping the row means a commitment said out loud leaves no trace, which
is the product failing at its one job over a detail it could simply have
asked about.
"""

from __future__ import annotations

from dataclasses import dataclass

from toktok.core import resolver

#: How plausible a candidate has to be before it is worth putting in front of
#: somebody.
#:
#: Far below `resolver.MIN_CONFIDENCE`, which is the bar for *acting* without
#: being asked, and deliberately so: the two answer different questions.
#: Offering a weak match costs a person one glance at a name they can reject;
#: acting on one puts a task on the wrong list. So the floor for a shortlist
#: is low and the floor for a decision stays where it is.
#:
#: It is not zero. `resolver.resolve` ranks and returns the top five
#: whatever they score, so a name matching nobody at all still comes back
#: with five people attached — and a picker offering five strangers for
#: "Bartholomew" is a worse answer than saying nobody here is called that.
OFFER_AT = 0.25


@dataclass(frozen=True, slots=True)
class Meant:
    """Who was meant, or why that is still a question.

    `user_id` is set only when the product is willing to act without asking.
    Everything else is a shortlist and a sentence, which is what the row
    needs in order to ask.
    """

    #: Whose name was said, as said. Kept so a row can read "for Hari".
    said: str
    #: The one person meant, when that is settled.
    user_id: str | None
    #: Why, in words a person could be shown. Always set.
    reason: str
    #: Who it might be, best first, when it is not settled. Filtered to the
    #: plausible — see `OFFER_AT` — so it is empty when nobody matched at
    #: all, which is a different question ("who is Hari?") and a different
    #: answer on the row.
    shortlist: tuple[resolver.ScoredCandidate, ...] = ()

    @property
    def settled(self) -> bool:
        return self.user_id is not None

    @property
    def nobody_matched(self) -> bool:
        """Told apart from "two people matched" deliberately.

        They look the same on the row — both unsettled — and they need
        different copy and different affordances. "Which Hari?" offers two
        names to tap. "Nobody here is called Hari" offers a search, or the
        suggestion that this is somebody who has not joined yet.
        """
        return self.user_id is None and not self.shortlist


def settle(
    said: str,
    candidates: list[resolver.Candidate],
    *,
    remembered: str | None = None,
) -> Meant:
    """Who `said` refers to, consulting what is known before asking.

    `remembered` is a previous pick for this same name, if there is one, and
    it short-circuits everything. It is checked here rather than merged into
    the scoring as a very large prior, and that is the important choice: a
    prior competes with the name, so a remembered answer could still be
    overruled by a better-spelled namesake — which would mean the product
    asked, was told, and then did something else. An answer is not evidence
    to be weighed; it is an instruction.

    The one thing that can override it is a name only somebody else answers
    to. "Hari Prasad" when the remembered Hari is Hari Kumar is not a
    contradiction of the earlier answer — it is a different question, asked
    with enough words to answer itself.
    """
    spoken = (said or "").strip()
    if not spoken:
        return Meant(said=said, user_id=None, reason="no name was said")
    if not candidates:
        return Meant(said=spoken, user_id=None, reason=f"nobody here is called {spoken}")

    found = resolver.resolve(spoken, candidates, auto_send_confidence=resolver.MIN_CONFIDENCE)
    plausible = tuple(one for one in found.ranked if one.confidence >= OFFER_AT)

    if remembered is not None:
        # An exact match on somebody else still wins. See the docstring: a
        # full name is a new question rather than a reversal of the old
        # answer.
        exact = [one for one in plausible if one.signals.get("exact", 0.0) >= 1.0]
        if len(exact) == 1 and exact[0].candidate.target_id != remembered:
            return Meant(
                said=spoken,
                user_id=exact[0].candidate.target_id,
                reason=f'"{spoken}" names somebody else exactly',
                shortlist=plausible,
            )
        if any(one.candidate.target_id == remembered for one in plausible):
            return Meant(
                said=spoken,
                user_id=remembered,
                reason=f'you picked this person for "{spoken}" before',
                shortlist=plausible,
            )
        # The remembered person is not a plausible match for this name any
        # more — renamed, or the pick was for a different spelling. Fall
        # through and resolve it fresh rather than forcing an answer that no
        # longer fits the words.

    if found.decision == "confident" and found.best is not None:
        return Meant(
            said=spoken,
            user_id=found.best.candidate.target_id,
            reason=found.reason,
            shortlist=plausible,
        )

    return Meant(said=spoken, user_id=None, reason=found.reason, shortlist=plausible)


def said_key(said: str) -> str:
    """The form a remembered pick is filed under.

    `resolver.normalise`, so "hari", "Hari" and "Hari " are one question
    rather than three — and so the honorifics it strips do not split one
    answer across "Hari" and "Hari garu".

    Returns "" for anything with no letters, which callers treat as "not a
    name worth remembering".
    """
    key = resolver.normalise(said or "")
    return key if any(ch.isalpha() for ch in key) else ""
