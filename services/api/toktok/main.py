"""ASGI entrypoint.

REST and Socket.IO are one application. ``api_app`` is the FastAPI instance —
the OpenAPI generator imports that. ``app`` is what uvicorn serves: the
Socket.IO wrapper with FastAPI behind it, so both protocols share a process,
a port and an auth path.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import socketio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from toktok import embedded_worker
from toktok.api import timing
from toktok.api.errors import register_exception_handlers
from toktok.api.v1 import api_v1
from toktok.build_info import VERSION
from toktok.config import Settings, get_settings
from toktok.db.session import dispose_engine, init_engine
from toktok.jobs import close_queue
from toktok.logging import configure_logging, get_logger
from toktok.modules.health.router import router as health_router
from toktok.realtime.server import SOCKETIO_PATH, close_presence_redis, create_sio

log = get_logger(__name__)


DESCRIPTION = """
Tok-Tok API — an AI voice-routed chat platform.

This document is generated from the Pydantic models and is the single source
of truth for every client. The TypeScript client in `packages/api-client` is
generated from it; do not hand-write a request type against this API.
"""


def create_app(
    settings: Settings | None = None,
    sio: socketio.AsyncServer | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # The engine half of the request timings. The middleware half went
        # on at construction: Starlette refuses new middleware once the app
        # has started, and this runs after it has.
        timing.watch_engine(init_engine(settings).sync_engine)
        app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
        app.state.sio = sio if sio is not None else create_sio(settings)
        # Read by `client_fingerprint` in api/rate_limit.py. Held on the app
        # rather than reached for through `get_settings()` there, because a
        # dependency that runs on every unauthenticated request should not
        # also be the thing that decides what the configuration is.
        app.state.trust_proxy_headers = settings.trust_proxy_headers

        # Optionally host the queue here too. Started after the engine and
        # Redis exist, because its jobs use both.
        worker = None
        if settings.run_worker_in_api:
            worker = embedded_worker.start(settings)

        log.info(
            "api.startup",
            env=settings.env,
            version=VERSION,
            embedded_worker=settings.run_worker_in_api,
            # Logged because getting it wrong is silent either way, and this
            # line is the only place the answer is ever stated out loud.
            trust_proxy_headers=settings.trust_proxy_headers,
        )
        if settings.email_delivery_disabled:
            # A warning, on every boot, for as long as it is true. The failure
            # this guards against is silence: `POST /v1/auth/password/forgot`
            # answers 202 whether or not anything was sent, so an operator who
            # forgets this is on sees a working endpoint and users who never
            # receive a link. The one line that says otherwise is this one.
            log.warning(
                "mail.delivery_disabled",
                detail=(
                    "Email delivery is OFF. Password-reset messages are written "
                    "to this log as 'mail.not_sent' instead of being sent, so the "
                    "reset link — which is the credential — is readable by anyone "
                    "with log access and by nobody else. Temporary: set "
                    "TOKTOK_MAIL_DRIVER=smtp with a relay and remove "
                    "TOKTOK_EMAIL_DELIVERY_DISABLED before real use."
                ),
            )
        try:
            yield
        finally:
            if worker is not None:
                await embedded_worker.stop(*worker)
            await app.state.redis.aclose()
            await close_presence_redis()
            # The queue's shared pool, before the engine: both are held for the
            # life of the process and both should be let go of deliberately.
            await close_queue()
            await dispose_engine()
            log.info("api.shutdown")

    app = FastAPI(
        title="Tok-Tok API",
        description=DESCRIPTION,
        version=VERSION,
        lifespan=lifespan,
        docs_url="/docs" if not settings.is_production else None,
        redoc_url=None,
        openapi_url="/openapi.json",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        # Local development also accepts any localhost port, because Next.js
        # moves ports when 3000 is busy. Production gets the strict list only.
        allow_origin_regex=settings.cors_origin_regex,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Before anything is served, and before the lifespan runs: middleware
    # cannot be added to a started application.
    timing.install(app)

    register_exception_handlers(app)

    # Probes sit outside /v1: they describe the process, not the product.
    app.include_router(health_router)
    app.include_router(api_v1)

    return app


sio = create_sio(get_settings())
api_app = create_app(sio=sio)

# Socket.IO wraps FastAPI and forwards the lifespan scope to it, so FastAPI's
# startup and shutdown still run.
app = socketio.ASGIApp(sio, other_asgi_app=api_app, socketio_path=SOCKETIO_PATH)
