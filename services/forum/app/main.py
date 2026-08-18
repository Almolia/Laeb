"""Forum service API entrypoint (US-29 .. US-33).

Per-game discussion boards with media-bearing posts, comments, emoji feedback and
full-text search. Backed by MongoDB, which suits the nested reaction/comment shape
and gives US-33 search through a text index without a separate search cluster
(ADR-03).
"""

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from shared_kernel.app import create_app
from shared_kernel.health import register_readiness_check
from shared_kernel.logging import correlation_id

from app.adapters.routes import router as forum_router
from app.domain.model import DomainError
from app.infrastructure import mongo

log = logging.getLogger(__name__)

app = create_app("forum")
app.include_router(forum_router)

ops = APIRouter(prefix="/api/v1/forum", tags=["ops"])


@ops.get("/health")
def api_health():
    return {"status": "ok"}


@ops.get("/ping")
def ping():
    return {"pong": True}


app.include_router(ops)


@app.exception_handler(DomainError)
async def _domain_error_handler(_: Request, exc: DomainError):
    """Map domain violations onto the shared error envelope from docs/contracts.md."""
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
    log.info("forum service ready")


@app.on_event("shutdown")
def on_shutdown() -> None:
    mongo.close()
