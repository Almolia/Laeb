"""Achievements service API entrypoint (bonus feature, Phase 1 Report section 6.3).

Gamified badges and XP, derived entirely from the existing event stream. This service
is a PURE CONSUMER: nothing calls it to write, and it calls nothing. Adding it
required no modification to any other service -- NFR-08 as working software.
"""

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from shared_kernel.app import create_app
from shared_kernel.db import Base, engine
from shared_kernel.logging import correlation_id

from app.adapters.routes import router as achievements_router
from app.domain.model import DomainError
from app.infrastructure import models  # noqa: F401

log = logging.getLogger(__name__)

app = create_app("achievements")
app.include_router(achievements_router)

ops = APIRouter(prefix="/api/v1/achievements", tags=["ops"])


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
    Base.metadata.create_all(bind=engine())
    log.info("achievements service ready")
