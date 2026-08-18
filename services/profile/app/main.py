"""Profile service API entrypoint.

Serves US-05 (name & picture), US-06 (purchased games), US-07 (top 5 posts across all
forums) and US-08 (online status) from this service's own database, without calling
any other microservice at request time.
"""

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from shared_kernel.app import create_app
from shared_kernel.db import Base, engine
from shared_kernel.health import register_readiness_check
from shared_kernel.logging import correlation_id

from app.adapters.routes import router as profile_router
from app.domain.model import DomainError
from app.infrastructure import models  # noqa: F401  (registers tables on Base)
from app.infrastructure import presence

log = logging.getLogger(__name__)

app = create_app("profile")
app.include_router(profile_router)

# Ops endpoints under the service prefix so scripts/smoke.sh can reach them
# through the gateway.
ops = APIRouter(prefix="/api/v1/profile", tags=["ops"])


@ops.get("/health")
def api_health():
    return {"status": "ok"}


@ops.get("/ping")
def ping():
    return {"pong": True}


app.include_router(ops)


@app.exception_handler(DomainError)
async def _domain_error_handler(_: Request, exc: DomainError):
    """Map domain violations onto the shared error envelope from docs/contracts.md,
    keeping the domain layer free of any HTTP dependency."""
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
    register_readiness_check(presence.ping)
    log.info("profile service ready")
