from fastapi import APIRouter

from shared_kernel.app import create_app

from shared_kernel.db import init_schema

from app.adapters.router import router as order_router
from app.infrastructure import models  # noqa: F401  (registers tables on Base)

app = create_app("order")
router = APIRouter(prefix="/api/v1/order")


@router.get("/health")
def api_health():
    return {"status": "ok"}


@router.get("/ping")
def ping():
    return {"pong": True}


app.include_router(router)

# The purchase-saga API lives in app/adapters/router.py and was never mounted,
# so POST /api/v1/order/orders returned 404 and the whole order flow was unreachable.
app.include_router(order_router)


@app.on_event("startup")
def on_startup() -> None:
    # The orders database was completely empty: nothing ever created the schema, so
    # the very first idempotency lookup failed with UndefinedTable.
    init_schema()
