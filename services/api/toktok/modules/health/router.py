"""Liveness and readiness.

``/health`` answers "is the process up" and must never touch a dependency.
``/ready`` answers "can this instance serve traffic" and checks every backing
service, which is what a load balancer and a deploy gate should watch.
"""

from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy import text

from toktok.api.deps import DbSession, RedisDep, SettingsDep
from toktok.logging import get_logger
from toktok.providers.registry import get_storage_provider
from toktok.providers.s3 import S3StorageProvider

log = get_logger(__name__)

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    environment: str


class ReadyCheck(BaseModel):
    name: str
    ok: bool
    detail: str | None = None


class ReadyResponse(BaseModel):
    ready: bool
    checks: list[ReadyCheck]


@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
async def health(settings: SettingsDep) -> HealthResponse:
    return HealthResponse(
        status="ok", service="toktok-api", version="0.1.0", environment=settings.env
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

    checks = await asyncio.gather(check_postgres(), check_redis(), check_storage())
    all_ok = all(check.ok for check in checks)
    if not all_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        log.warning(
            "readiness.failed",
            failing=[c.name for c in checks if not c.ok],
        )
    return ReadyResponse(ready=all_ok, checks=list(checks))
