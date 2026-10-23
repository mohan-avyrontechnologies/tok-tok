"""Which build is actually running.

Written after wanting it three times in one day. Every deploy this week was
verified the same way: push, then poll a *route* that the new code adds and
the old code does not, until the 404 turns into a 401. That works and it only
works for a change that adds a route — the one deploy that was pure behaviour
could not be confirmed at all, so it was shipped on an estimate of how long
Render usually takes.

The honest fix is for the service to say what it is running. One string in the
liveness response, which is already the first thing anybody checks.

## Why the environment, not git

There is no `.git` in the container, and shelling out to git from a web
process would be the wrong answer even if there were. The platform knows the
commit it built and puts it in the environment; this reads it.

`TOKTOK_COMMIT` comes first so that any deployment — a different host, a
docker build, a developer wanting to reproduce something — can state it
explicitly. `RENDER_GIT_COMMIT` is set automatically by Render and is what
makes this work with no configuration at all.

## Why "unknown" rather than a guess

Locally there is no answer and that is fine: nobody needs to be told which
commit is running on their own machine. "unknown" says so. A fallback that
read the working tree would report the commit *checked out*, which during a
deploy is exactly the thing being questioned.
"""

from __future__ import annotations

import os

#: The API's own version. One definition — `/health` used to hard-code the
#: same string separately, which is two places to edit and one to forget.
VERSION = "0.1.0"

#: Environment variables that carry the built commit, in order of preference.
#: The first is ours and explicit; the rest are what hosts set by themselves.
_SOURCES = ("TOKTOK_COMMIT", "RENDER_GIT_COMMIT", "SOURCE_VERSION", "GIT_COMMIT")

UNKNOWN = "unknown"


def commit() -> str:
    """The commit this process was built from, or `unknown`.

    Read on every call rather than captured at import. It costs nothing, and
    a module-level constant would be fixed at the moment of import — which is
    before the platform has necessarily finished populating the environment
    in some start-up orders, and is impossible to exercise from a test
    without reloading the module.
    """
    for name in _SOURCES:
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    return UNKNOWN


def short_commit() -> str:
    """The first seven characters, which is what a person compares.

    Seven because that is what `git log --oneline` prints and therefore what
    somebody has on screen next to the thing they are checking against.
    """
    found = commit()
    return found if found == UNKNOWN else found[:7]
