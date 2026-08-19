"""Notification service API entrypoint.

A PURE CONSUMER: no other service calls it and it calls no other service. It was
added to the platform by subscribing to existing events, with zero changes anywhere
else -- which is NFR-08 (modifiability) demonstrated rather than claimed.

Email delivery is out of scope for Phase 2; see README.
"""

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from shared_kernel.app import create_app
from shared_kernel.health import register_readiness_check
from shared_kernel.logging import correlation_id

from app.adapters.routes import router as notification_router
from app.domain.model import DomainError
from app.infrastructure import mongo

log = logging.getLogger(__name__)

app = create_app("notification")
app.include_router(notification_router)

ops = APIRouter(prefix="/api/v1/notification", tags=["ops"])


@ops.get("/health")
def api_health():
    return {"status": "ok"}


@ops.get("/ping")
def ping():
    return {"pong": True}


app.include_router(ops)


@app.exception_handler(DomainError)
async def _domain_error_handler(_: Request, exc: DomainError):
    return JSONResponse(
        status_code=exc.status,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "correlationId": correlation_id.get(),
            }
        },
    )


@app.on_event("startup")
def on_startup() -> None:
    mongo.ensure_indexes()
    register_readiness_check(mongo.ping)
    log.info("notification service ready")


@app.on_event("shutdown")
def on_shutdown() -> None:
    mongo.close()
