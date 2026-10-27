"""What happens after the product acts, and the one case where it asks.

This module used to hold a confidence gate between acting and asking. The
gate is gone: every commitment heard in a recording or a chat becomes a task
immediately, including the ones that name a place and the ones about money.
What is left here is the other half of that bargain — and one line that was
drawn again afterwards, deliberately, in a different place.

## The line that came back: somebody else's list

Nothing is created live for another person. A task heard about *you* is
yours the moment it is heard; a task heard about somebody else is born in
`suggested`, which schedules nothing, and reaches them as

    From Sharath's recording: send the deck   [Accept] [Not mine]

and chases nobody until they accept it. See `ObligationService.create`, where
the rule is one line — a row has an assigner or it does not.

This is not the old gate reappearing. The old gate asked *you* about *your
own* tasks on the strength of a confidence score, and the thing wrong with it
was that it asked constantly about work you had already said out loud. This
asks one person one question that only they can answer, and never asks you
anything. The asymmetry is the design: a recording is evidence of what you
said, and it is not evidence of anybody else's agreement.

## Why the gate went

The gate was a confidence score and two refusals, and it produced a product
that asked. Four action items out of one meeting was four cards, and a card
is a form — which is the thing this is supposed to replace. "Act when
confident, ask when not" sounds balanced and in practice meant asking,
because a model scoring its own reading sits below any bar you would trust.

So the decision moved. Nothing is proposed, everything is created, and the
cost of being wrong is paid by making it visible and reversible rather than
by asking first:

**It says so.** Every auto-created row carries "Added: … · tap to change or
undo". A task created out of a mis-heard sentence that announces itself is a
small annoyance; the same task created silently is the thing that goes off at
three in the morning about medication nobody takes.

**It can be undone in one tap**, for as long as undo is an honest word — see
`can_undo`, which is unchanged and is now the main safeguard rather than a
backstop.

**It can be told it was wrong.** "Not a task" is on the row, not on a card
that appears once and is gone.

## What was given up, stated plainly

Two refusals went with the gate and both were there for a reason.

*Nothing medical was created without being asked*, because medical was the
one importance that ignored quiet hours — so a false positive was a 3 AM
alarm about somebody else's tablets. Medical items are now created like
anything else, and the compensation is that **nothing ignores quiet hours any
more**: see `obligations.ignores_quiet_hours`. A medical reminder that is
wrong now waits until morning to be wrong, which is the trade that makes
auto-creating it survivable.

*Nothing was created live for another person*, because an obligation that
nags somebody is a claim they agreed to something and a recording is not
their agreement. That refusal went with the gate and was put back on its own
— see the section at the top. It is the one refusal worth keeping, because it
is the only one where being wrong costs somebody other than the person who
chose to use this.
"""

from __future__ import annotations

#: States an auto-created task can be in at birth.
#:
#: `suggested` is among them, which is why this is not named for being live:
#: a task heard about somebody else is born there, and the person whose
#: recording created it has to be able to undo that. Take it out and the only
#: way to unsay "Rahul will send the deck" is to ask Rahul to decline it.
#:
#: `waiting_for_response` is not among them. Nothing auto-created is born
#: there any more — an assignment nobody has agreed to is `suggested`, and
#: `waiting_for_response` is left to mean what it says: a person deliberately
#: assigned this, and the answer is outstanding.
BORN_IN = frozenset({"accepted", "promised", "suggested"})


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
    return auto_created and state in BORN_IN and reminder_count <= 0


def can_undo_money(*, auto_created: bool, state: str, payments: int) -> bool:
    """Whether "undo" is still the honest word for removing a ledger entry.

    The same shape as `can_undo` and one condition different, because what
    counts as the entry "doing something" is different. A task has acted once
    it has interrupted somebody; a debt has acted once money has moved against
    it. Somebody who has recorded a part payment has engaged with the row, and
    removing it under the word "undo" would throw their payment away too.

    Anything settled or already voided is likewise out: in both cases the
    person has made the decision this would be reversing.
    """
    return auto_created and state == "open" and payments <= 0
