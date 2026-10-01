"""The gate that decides which messages a model ever sees.

Pure regular expressions, so these run in the default suite. They matter
more than their simplicity suggests, because the gate sits on three things
at once: the bill, the latency of the push path, and whether a typed message
leaves this server at all.

The two directions cost differently, and the tests are written around that:

- **Letting something through that is nothing** costs one model call. Cheap,
  and recoverable — the model says "neither" and that is the end of it.
- **Blocking something real** loses a promise for ever, silently. Nobody
  reports it, because nobody knows the reminder was supposed to exist.

So the interrogative rules are deliberately generous and the promise rules
are deliberately narrow, and the tests below assert both biases rather than
treating every miss as equally bad.
"""

from __future__ import annotations

import pytest

from toktok.core.commitments import triage


class TestQuestionsAreCaughtGenerously:
    @pytest.mark.parametrize(
        "body",
        [
            "Abhi, have you completed the login logic?",
            "Can you review the PR by tomorrow?",
            "when is the deployment happening",
            "did you finish the login logic",
            "any update on the deployment",
            "what is the status of the build",
            "thoughts on the new design",
        ],
    )
    def test_a_question_reaches_the_model(self, body: str) -> None:
        """Including the ones with no question mark. People drop it
        constantly in chat, and the sentence is a question regardless."""
        assert "reply_required" in triage(body).kinds


class TestPromisesNeedADeadline:
    @pytest.mark.parametrize(
        "body",
        [
            "I'll complete the application by tomorrow 11 AM",
            "let me push the fix by 6pm today",
            "I'll send the report on Friday",
            "I'll be there in 20 minutes",
            "I will share the deck this evening",
        ],
    )
    def test_a_dated_commitment_reaches_the_model(self, body: str) -> None:
        assert "promise" in triage(body).kinds

    @pytest.mark.parametrize(
        "body",
        [
            "I'll get to it",
            "I'll have a look",
            "I will sort that out",
        ],
    )
    def test_a_commitment_with_no_time_is_not_a_promise(self, body: str) -> None:
        """There is no moment to remind anybody at, so there is nothing this
        system could do with it — and finding that out costs nothing."""
        assert "promise" not in triage(body).kinds

    @pytest.mark.parametrize(
        "body",
        [
            "I'll send it tomorrow if he agrees",
            "I might finish it by Friday",
            "I'll probably have it done tonight",
        ],
    )
    def test_a_hedge_is_not_a_promise(self, body: str) -> None:
        """Reminding somebody that they said "probably" is how an assistant
        becomes an irritation."""
        assert "promise" not in triage(body).kinds


class TestOrdinaryChatIsNotRead:
    @pytest.mark.parametrize(
        "body",
        [
            "ok",
            "thanks!",
            "👍",
            "The build is ready",
            "Standup moved to ten.",
            "sounds good",
            "",
            None,
        ],
    )
    def test_nothing_reaches_the_model(self, body: str | None) -> None:
        """The overwhelming majority of chat, and the whole point of the
        gate. Every one of these that got through would be a model call, a
        bill, and a typed message leaving the server for no reason."""
        assert not triage(body)

    def test_a_short_message_is_never_read(self) -> None:
        # "ok?" is a question by the letter of the rules and is not worth a
        # model call by any other measure.
        assert not triage("ok?")


class TestBothAtOnce:
    def test_a_message_can_be_several_things_at_once(self) -> None:
        """Real chat does this constantly, and treating the kinds as
        exclusive would silently drop one of them.

        Three, in one sentence: the speaker commits to the draft, asks for a
        reply, and puts the review on the other person. The third is the one
        the engine could not express before — "can you review it" creates work
        for somebody else, and until there was an owner and an assigner to
        write it against there was nowhere to put that.
        """
        found = triage("I'll send the draft by 5pm — can you review it tonight?").kinds

        assert found == {"reply_required", "promise", "assignment"}
