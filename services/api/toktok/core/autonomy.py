"""When to act, and when to ask.

An assistant that asks about everything is a form to fill in. One that acts on
everything is a thing people turn off. This module holds the line between the
two, in one place, because the decision is a product judgement and not an
implementation detail of whichever code path happens to be making it.

## The shape of the rule

**Act when confident, ask when not** — and then, having acted, say so and
make it reversible in one tap. That last half is what makes the first half
safe: the cost of acting wrongly is not "a wrong task exists", it is "a wrong
task exists and nobody knows". A task created out of a mis-heard sentence
that announces itself and can be undone is a small annoyance; the same task
created silently is the thing that goes off at three in the morning about
medication nobody takes.

## Two refusals that confidence cannot override

A model's confidence is about what the words were, not about what acting on
them would cost, so two cases are decided before the number is looked at.

**Nothing medical is created without being asked.** It is the one importance
that ignores quiet hours — by design, because it is what wakes somebody about
medication — and a false positive is therefore the loudest failure the system
has. Confidence 0.99 on a sentence about somebody *else's* tablets is still a
3 AM alarm.

**Nothing is created live for another person.** An obligation that nags
somebody is a claim that they agreed to something, and a recording of a
meeting is not their agreement; they were not even the one who pressed
record. The person whose recording it is sees a suggestion and decides. This
is the rule the confirmation gate was built for and it does not move.

And one case that is not a refusal so much as an admission:

**A task tied to a place still has to be asked about**, because the thing
that makes it work is a decision this code cannot make. "Bring a Thums Up
when I leave home" needs a saved place and an edge to watch, and the
extraction produces neither — only the words somebody used. Created without
asking, it would be a task that quietly never fires, which is worse than a
card asking one question. The confidence is in what was said; the gap is in
what nobody has chosen yet.

## Why the bar is higher than the bar for writing it down

`modules/obligations/schemas.py::passes` answers a different question — is
this worth recording at all — and it sits lower on purpose. A row nobody is
sure about can exist as a suggestion and cost a person one tap to dismiss.
The same row acting on its own costs them a notification they did not ask
for, about work they may not have.
"""

from __future__ import annotations

#: How sure the reading has to be before a task is created without asking.
#:
#: One number rather than a table per kind. The kinds that would want
#: different bars are told apart by the refusals above — the dangerous case
#: is not "an acceptance versus a promise", it is "mine versus somebody
#: else's" and "ordinary versus medical" — and a second table of thresholds
#: would be two things to keep in step for a distinction that is already
#: made.
#:
#: 0.9 and not 0.8: a model asked to score its own reading clusters high, and
#: the gap between "the transcript says this" and "the transcript could be
#: read as this" lives in that last tenth.
ACT_WITHOUT_ASKING = 0.9

#: The importance that is never created without being asked. See above.
ALWAYS_ASK_IMPORTANCE = frozenset({"medical"})


def acts_without_asking(
    *,
    confidence: float,
    importance: str = "normal",
    for_owner: bool = True,
    names_a_place: bool = False,
) -> bool:
    """Whether this should be created as a live task rather than a suggestion.

    `for_owner` is whether the task belongs to the person whose source this
    was read from — their own recording, their own message. False means
    somebody else owes it, and then the answer is always no.

    `names_a_place` is whether the words mentioned somewhere. Those become
    suggestions however confident the reading, because the place still has to
    be matched to one the person has saved and nothing here can do that — see
    above.

    Returns False for anything it is unsure about, including a confidence it
    cannot make sense of. The failure mode of a wrong False is one tap; the
    failure mode of a wrong True is a notification nobody asked for.
    """
    if not for_owner:
        return False
    if importance in ALWAYS_ASK_IMPORTANCE:
        return False
    if names_a_place:
        return False
    try:
        return float(confidence) >= ACT_WITHOUT_ASKING
    except (TypeError, ValueError):
        return False


#: States an auto-created task can be in at birth.
#:
#: `waiting_for_response` is deliberately absent: that is the state an
#: assignment to somebody else starts in, and nothing is ever created live
#: for somebody else.
BORN_LIVE = frozenset({"accepted", "promised"})


def can_undo(*, auto_created: bool, state: str, reminder_count: int) -> bool:
    """Whether "undo" is still the honest word for reversing this.

    Three conditions, and the third is the interesting one.

    It has to have been created without anybody being asked — otherwise there
    is nothing to undo; the person made it, and "cancel" is the word.

    It has to still be in the state it was born in. Once somebody has
    completed, snoozed or cancelled it, they have engaged with it, and
    reversing their own decision under the word "undo" would be wrong about
    whose action is being undone.

    And it must never have reminded anybody. This is what stops "undo" from
    outliving its meaning: a task that has already interrupted somebody is a
    task they have seen and dealt with, and offering to undo it a week later
    reads as a bug. After that it is an ordinary task and the ordinary verbs
    apply — complete it, cancel it, delete it.

    Deliberately not a time window. A window would mean the answer changed
    while a person was looking at the screen, and "the button was there a
    second ago" is a worse experience than a button that stays until the task
    actually does something.
    """
    return auto_created and state in BORN_LIVE and reminder_count <= 0
