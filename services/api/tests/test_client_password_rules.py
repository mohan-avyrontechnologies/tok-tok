"""The clients' copy of the password rule, checked against this one.

`packages/contracts/src/credentials.ts` states the same two numbers as
`Password` in `modules/auth/schemas.py`, because a browser should be able to
say "too short" without a round trip. Two statements of one rule drift, and
this is the thing that notices.

The direction of the drift decides how bad it is, which is why both bounds
are checked rather than only the minimum:

- a client **stricter** than the server refuses a password the server would
  have accepted, and the person is given no way to find out why;
- a client **looser** than the server lets the form submit and turns a
  sentence somebody could act on into a 422 mentioning ``body.password``.

Read out of the TypeScript rather than restated here, so this file cannot
itself become a third copy that agrees with neither.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from toktok.modules.auth.schemas import RegisterRequest

CREDENTIALS_TS = (
    Path(__file__).resolve().parents[3] / "packages" / "contracts" / "src" / "credentials.ts"
)


def _constant(name: str) -> int:
    """Read `export const <name> = <number>;` out of the shared module."""
    source = CREDENTIALS_TS.read_text(encoding="utf-8")
    match = re.search(rf"export const {name}\s*=\s*(\d+)\s*;", source)
    assert match is not None, f"{name} is not exported from {CREDENTIALS_TS.name}"
    return int(match.group(1))


@pytest.fixture(scope="module")
def password_schema() -> dict[str, object]:
    """What the server actually enforces, taken from the model itself.

    Through the JSON schema rather than the annotation metadata: it is the
    same thing the OpenAPI document carries, so it stays correct if
    `Password` is ever expressed a different way.
    """
    rule = RegisterRequest.model_json_schema()["properties"]["password"]
    # Narrowed rather than returned straight: `model_json_schema` is typed as
    # returning `dict[str, Any]`, so every value out of it is `Any` and the
    # declared return type was being honoured by assertion rather than by
    # anything checkable.
    assert isinstance(rule, dict)
    return rule


class TestTheClientsKnowTheRule:
    def test_the_shared_module_exists(self) -> None:
        # A rename would otherwise make every assertion below vacuous.
        assert CREDENTIALS_TS.is_file(), f"expected {CREDENTIALS_TS}"

    def test_minimum_length_matches(self, password_schema: dict[str, object]) -> None:
        assert _constant("PASSWORD_MIN_LENGTH") == password_schema["minLength"]

    def test_maximum_length_matches(self, password_schema: dict[str, object]) -> None:
        assert _constant("PASSWORD_MAX_LENGTH") == password_schema["maxLength"]

    def test_the_server_still_states_both_bounds(self, password_schema: dict[str, object]) -> None:
        """Dropping a bound here would leave the clients enforcing a ghost.

        If `maxLength` ever disappears from the model, the two tests above
        stop comparing anything — a missing key is not a mismatch — and the
        clients would go on refusing 129 characters for no reason anybody
        could find.
        """
        assert "minLength" in password_schema
        assert "maxLength" in password_schema


class TestCompositionRulesStayOut:
    """The clients deliberately check length and nothing else.

    `Password` carries no pattern, by a decision recorded in its own comment:
    composition rules mostly teach people to write Password1!. If one were
    added here, every client would start accepting passwords the server
    refuses — so this fails rather than letting that happen quietly.
    """

    def test_no_pattern_on_the_server(self, password_schema: dict[str, object]) -> None:
        assert "pattern" not in password_schema

    def test_no_pattern_in_the_shared_module(self) -> None:
        source = CREDENTIALS_TS.read_text(encoding="utf-8")
        # The rules are expressed as length comparisons. A regular expression
        # literal in this file would mean somebody added a composition rule
        # to the clients that the server does not have.
        body = "\n".join(
            line for line in source.splitlines() if not line.strip().startswith(("*", "/*", "//"))
        )
        assert "RegExp" not in body
        assert not re.search(r"\.test\(|\.match\(", body)
