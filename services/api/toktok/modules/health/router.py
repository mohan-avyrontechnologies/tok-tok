"""Liveness and readiness.

``/health`` answers "is the process up" and must never touch a dependency.
``/ready`` answers "can this instance serve traffic" and checks every backing
service, which is what a load balancer and a deploy gate should watch.
"""

from __future__ import annotations

import asyncio
from typing import Literal

from arq.constants import default_queue_name, health_check_key_suffix
from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy import text

from toktok.api.deps import DbSession, RedisDep, SettingsDep
from toktok.build_info import UNKNOWN, VERSION, commit
from toktok.logging import get_logger
from toktok.providers.registry import get_mail_provider, get_storage_provider
from toktok.providers.s3 import S3StorageProvider

log = get_logger(__name__)

#: Where `arq` reports that a worker is alive.
#:
#: Derived from arq's own constants rather than written out, because the two
#: halves are its to choose: neither this project nor `WorkerSettings` sets a
#: queue name, so both sides use the default, and importing it means a future
#: `queue_name` override cannot leave this check watching a key nobody writes.
WORKER_HEALTH_KEY = f"{default_queue_name}{health_check_key_suffix}"

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    environment: str
    #: The commit this process was built from, or "unknown".
    #:
    #: Here because every deploy this week was verified by polling for a
    #: *route* the new code adds — which works only for changes that add one,
    #: and left a pure-behaviour deploy impossible to confirm. One string in
    #: the liveness response answers "is my change live yet" directly.
    commit: str = UNKNOWN


class ReadyCheck(BaseModel):
    name: str
    ok: bool
    detail: str | None = None


class ReadyResponse(BaseModel):
    ready: bool
    checks: list[ReadyCheck]


@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
async def health(settings: SettingsDep) -> HealthResponse:
    """What this process is, without touching anything it depends on.

    No database and no Redis: a liveness probe that fails when Postgres is
    slow tells the platform to restart a service that is working. `/ready`
    below is the one that asks those questions.

    `version` comes from `build_info` rather than being written out here —
    this endpoint used to hard-code the same string that `main.py` already
    held, which is two places to edit and one to forget.
    """
    return HealthResponse(
        status="ok",
        service="toktok-api",
        version=VERSION,
        environment=settings.env,
        commit=commit(),
    )


@router.get("/ready", response_model=ReadyResponse, summary="Readiness probe")
async def ready(db: DbSession, redis: RedisDep, response: Response) -> ReadyResponse:
    async def check_postgres() -> ReadyCheck:
        try:
            result = await db.execute(
                text("SELECT count(*) FROM pg_extension WHERE extname IN ('vector', 'pg_trgm')")
            )
            found = result.scalar_one()
            if found < 2:
                return ReadyCheck(
                    name="postgres",
                    ok=False,
                    detail="vector and pg_trgm extensions are not both installed",
                )
        except Exception as exc:
            return ReadyCheck(name="postgres", ok=False, detail=str(exc))
        return ReadyCheck(name="postgres", ok=True)

    async def check_redis() -> ReadyCheck:
        try:
            await redis.ping()
        except Exception as exc:
            return ReadyCheck(name="redis", ok=False, detail=str(exc))
        return ReadyCheck(name="redis", ok=True)

    async def check_storage() -> ReadyCheck:
        provider = get_storage_provider()
        if not isinstance(provider, S3StorageProvider):
            return ReadyCheck(name="storage", ok=True, detail=f"driver={provider.name}")
        fault = await provider.bucket_fault()
        if fault is not None:
            # The storage service's own error code — which of the several
            # possible misconfigurations this actually is. Never a secret.
            return ReadyCheck(name="storage", ok=False, detail=fault)
        return ReadyCheck(name="storage", ok=True)

    async def check_mail() -> ReadyCheck:
        """Which mailer is live, and whether it can be built at all.

        Here for the same reason the worker check is: this is a provider whose
        misconfiguration has no symptom from outside.
        `POST /v1/auth/password/forgot` answers 202 whether or not anything
        was sent — deliberately, so it cannot be used to enumerate accounts —
        so a stubbed mailer, a missing API key and a working relay are
        indistinguishable to anybody asking. The whole of the last
        misconfiguration was invisible this way: SMTP against a host that
        blocks outbound SMTP, every locked-out person told a link was coming,
        and nothing anywhere saying otherwise.

        Constructing the provider is the check. It is side-effect free — no
        message is sent, nothing is dialled — and it is what validates that
        the credential the adapter needs is actually present, because every
        mail adapter here refuses to construct without one.

        `driver=` rather than a bare true, following the storage check above:
        the useful question is never "is mail configured" but "which mailer am
        I looking at", and that cannot be answered from any other endpoint.
        """
        try:
            provider = get_mail_provider()
        except Exception as exc:
            # The adapter's own refusal, which names the missing setting.
            return ReadyCheck(name="mail", ok=False, detail=str(exc))
        return ReadyCheck(name="mail", ok=True, detail=f"driver={provider.name}")

    async def check_worker() -> ReadyCheck:
        """Whether anything is actually running the scheduled sweeps.

        The sweeps are the only thing that fires a reminder or sends a push, and
        an API with no worker behind it answers every request perfectly while
        doing none of that. Nothing surfaced that before this check: `/health`
        stays green, `/ready` was green, and the first symptom was somebody
        noticing a reminder that never arrived.

        `arq` writes `<queue>:health-check` every `health_check_interval`
        seconds with a TTL one second longer, so the key's mere existence means
        a worker has reported within the last half minute. That is a liveness
        signal about a process this one cannot see, which is exactly what is
        wanted — including when the worker is this same process, because an
        embedded worker that failed to start leaves the key absent too.
        """
        try:
            alive = await redis.exists(WORKER_HEALTH_KEY)
        except Exception as exc:
            # Redis itself is already reported by `check_redis`; saying it twice
            # would make one outage look like two.
            return ReadyCheck(name="worker", ok=False, detail=str(exc))

        if alive:
            return ReadyCheck(name="worker", ok=True)
        return ReadyCheck(
            name="worker",
            ok=False,
            detail=(
                "no worker heartbeat in the last 30s, so reminders and pushes are not being swept"
            ),
        )

    checks = await asyncio.gather(
        check_postgres(), check_redis(), check_storage(), check_mail(), check_worker()
    )
    all_ok = all(check.ok for check in checks)
    if not all_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        log.warning(
            "readiness.failed",
            failing=[c.name for c in checks if not c.ok],
        )
    return ReadyResponse(ready=all_ok, checks=list(checks))
