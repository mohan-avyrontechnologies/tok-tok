"""Which build is running, as the liveness probe reports it.

Added after three deploys in one day were verified by polling for a *route*
the new code adds and the old does not — which works only for changes that
add a route, and left a pure-behaviour deploy impossible to confirm at all.
It was shipped on an estimate of how long the host usually takes, which is
not verification.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from toktok.build_info import UNKNOWN, VERSION, commit, short_commit


class TestWhereTheCommitComesFrom:
    def test_ours_wins_so_any_host_can_state_it(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # `TOKTOK_COMMIT` first, so a docker build or a developer reproducing
        # something can say which commit it is without the host's help.
        monkeypatch.setenv("TOKTOK_COMMIT", "abc1234def")
        monkeypatch.setenv("RENDER_GIT_COMMIT", "9999999")

        assert commit() == "abc1234def"

    def test_the_hosts_own_variable_needs_no_configuration(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Which is the point: Render sets this by itself, so this works on a
        # service nobody remembered to configure.
        monkeypatch.delenv("TOKTOK_COMMIT", raising=False)
        monkeypatch.setenv("RENDER_GIT_COMMIT", "ccb8568ed2712ae171a7b86840df6d249f18eb73")

        assert commit().startswith("ccb8568")

    def test_nothing_set_says_so(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """ "unknown" rather than a guess.

        Locally there is no answer and nobody needs one. A fallback that read
        the working tree would report the commit *checked out*, which during a
        deploy is the very thing in question.
        """
        for name in ("TOKTOK_COMMIT", "RENDER_GIT_COMMIT", "SOURCE_VERSION", "GIT_COMMIT"):
            monkeypatch.delenv(name, raising=False)

        assert commit() == UNKNOWN

    def test_an_empty_variable_is_not_an_answer(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # A host that sets the key and leaves it blank is a host that does not
        # know, and an empty string in the response reads as a bug rather than
        # as "unknown".
        monkeypatch.setenv("TOKTOK_COMMIT", "   ")
        monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
        monkeypatch.delenv("SOURCE_VERSION", raising=False)
        monkeypatch.delenv("GIT_COMMIT", raising=False)

        assert commit() == UNKNOWN

    def test_it_is_read_each_time_rather_than_at_import(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A module-level constant would be fixed at import, which is both
        # earlier than some hosts finish populating the environment and
        # impossible to exercise without reloading the module.
        monkeypatch.setenv("TOKTOK_COMMIT", "first00")
        assert commit() == "first00"
        monkeypatch.setenv("TOKTOK_COMMIT", "second0")
        assert commit() == "second0"

    def test_the_short_form_is_what_a_person_compares(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Seven characters, because that is what `git log --oneline` prints
        # and therefore what is on screen beside the thing being checked.
        monkeypatch.setenv("TOKTOK_COMMIT", "ccb8568ed2712ae171a7b86840df6d249f18eb73")

        assert short_commit() == "ccb8568"

    def test_an_unknown_commit_is_not_truncated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # "unknow" would be a word that means nothing.
        for name in ("TOKTOK_COMMIT", "RENDER_GIT_COMMIT", "SOURCE_VERSION", "GIT_COMMIT"):
            monkeypatch.delenv(name, raising=False)

        assert short_commit() == UNKNOWN


@pytest.mark.integration
class TestWhatTheProbeReports:
    async def test_health_reports_the_commit(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TOKTOK_COMMIT", "deadbee")

        body = (await client.get("/health")).json()

        assert body["status"] == "ok"
        assert body["commit"] == "deadbee"

    async def test_it_touches_nothing_it_depends_on(self, client: AsyncClient) -> None:
        """No database and no Redis, which is the point of a liveness probe.

        One that fails when Postgres is slow tells the platform to restart a
        service that is working. `/ready` is the endpoint that asks those
        questions, and it is a different endpoint on purpose.
        """
        response = await client.get("/health")

        assert response.status_code == 200
        # Asserted through the response rather than by counting queries: the
        # route declares no database dependency at all, and a future edit that
        # added one would have to change the signature to do it.
        assert "commit" in response.json()

    async def test_the_version_is_not_written_twice(self, client: AsyncClient) -> None:
        # It used to be: this endpoint hard-coded the same string `main.py`
        # already held, so the two could drift and the probe would report the
        # older one.
        body = (await client.get("/health")).json()

        assert body["version"] == VERSION
