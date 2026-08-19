"""Media service API entrypoint.

Presigned-URL gateway to object storage (MinIO), used by Forum posts, game assets and
profile avatars. Bytes never pass through this service.
"""

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from shared_kernel.app import create_app
from shared_kernel.health import register_readiness_check
from shared_kernel.logging import correlation_id

from app.adapters.routes import router as media_router
from app.domain.model import DomainError
from app.infrastructure import storage

log = logging.getLogger(__name__)

app = create_app("media")
app.include_router(media_router)

ops = APIRouter(prefix="/api/v1/media", tags=["ops"])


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
    try:
        storage.ensure_bucket()
    except Exception:
        # Do not crash-loop the container if MinIO is briefly unavailable; /ready
        # reports the problem and the bucket is created on the next successful call.
        log.exception("could not ensure bucket at startup; will retry lazily")
    register_readiness_check(storage.ping)
    log.info("media service ready")
