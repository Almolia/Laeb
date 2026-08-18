import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy.orm import Session

from shared_kernel.db import get_session
from shared_kernel.auth import get_current_user, CurrentUser
from shared_kernel.idempotency import replay, record
from shared_kernel.logging import correlation_id

from app.application.sagas import execute_purchase_saga, execute_refund_saga
from app.domain.rules import REFUND_WINDOW_HOURS
from app.infrastructure.models import Entitlement, Order
from app.adapters.schemas import CreateGiftRequest, CreateOrderRequest, OrderResponse


def _order_payload(order) -> dict:
    """One shape for every order response, including when the refund window closes
    so a client can show a countdown rather than guessing (US-18)."""
    refundable_until = None
    if order.status == "COMPLETED" and order.completed_at:
        refundable_until = (
            order.completed_at + timedelta(hours=REFUND_WINDOW_HOURS)
        ).isoformat()
    return {
        "id": str(order.id),
        "gameId": str(order.game_id),
        "buyerId": str(order.buyer_id),
        "recipientId": str(order.recipient_id),
        "basePriceMinor": order.base_price_minor,
        "surchargeMinor": order.surcharge_minor,
        "totalMinor": order.total_minor,
        "isGift": order.is_gift,
        "giftMessage": order.gift_message,
        "status": order.status,
        "createdAt": order.created_at.isoformat() if order.created_at else None,
        "refundableUntil": refundable_until,
    }

router = APIRouter(prefix="/api/v1/order", tags=["Order"])


@router.post("/orders", response_model=OrderResponse)
def create_order(
        payload: CreateOrderRequest,
        request: Request,
        idempotency_key: str = Header(..., alias="Idempotency-Key"),
        db: Session = Depends(get_session)
):
    user: CurrentUser = get_current_user(request)

    # Replay check for idempotency
    cached_response = replay(db, idempotency_key, payload.model_dump(mode="json"))
    if cached_response:
        return cached_response

    order = execute_purchase_saga(
        db=db,
        buyer_id=user.user_id,
        game_id=str(payload.gameId),
        recipient_id=user.user_id,
        is_gift=False
    )

    response_data = _order_payload(order)

    # Record response for future identical keys
    # mode="json" keeps UUIDs as strings; the plain dump left UUID objects in
    # the body and the idempotency hash then failed with 'not JSON serializable'.
    record(db, idempotency_key, payload.model_dump(mode="json"), response_data)
    db.commit()

    return response_data

# --- US-16 / US-17: gifting -----------------------------------------------------

@router.post("/orders/gift", response_model=OrderResponse, status_code=201)
def create_gift(
    payload: CreateGiftRequest,
    request: Request,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    db: Session = Depends(get_session),
):
    """US-16 gift a game to another user; US-17 optionally attach a message for a
    0.2% surcharge on the game price.

    The saga already supported gifting; there was simply no endpoint to reach it.
    """
    user: CurrentUser = get_current_user(request)

    if str(payload.recipientId) == user.user_id:
        raise HTTPException(status_code=400, detail="CANNOT_GIFT_TO_SELF")

    cached = replay(db, idempotency_key, payload.model_dump(mode="json"))
    if cached:
        return cached

    order = execute_purchase_saga(
        db=db,
        buyer_id=user.user_id,
        game_id=str(payload.gameId),
        recipient_id=str(payload.recipientId),
        is_gift=True,
        message=payload.message,
    )

    response_data = _order_payload(order)
    record(db, idempotency_key, payload.model_dump(mode="json"), response_data)
    db.commit()
    return response_data


# --- US-18: refunds -------------------------------------------------------------

@router.post("/orders/{order_id}/refund")
def refund_order(order_id: str, request: Request, db: Session = Depends(get_session)):
    """US-18. Valid only within 12 hours of purchase; the amount returns to the
    buyer's wallet and the ledger entries are reversed (US-36)."""
    user: CurrentUser = get_current_user(request)
    amount = execute_refund_saga(
        db=db,
        order_id=uuid.UUID(order_id),
        user_id=user.user_id,
        correlation_id=correlation_id.get(),
    )
    return {"orderId": order_id, "refundedAmountMinor": amount, "status": "REFUNDED"}


# --- purchase history and library ----------------------------------------------

@router.get("/orders/me")
def my_orders(
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_session),
):
    user: CurrentUser = get_current_user(request)
    q = (
        db.query(Order)
        .filter(Order.buyer_id == user.user_id)
        .order_by(Order.created_at.desc())
    )
    return {
        "items": [_order_payload(o) for o in q.offset(offset).limit(limit).all()],
        "total": q.count(),
    }


@router.get("/orders/{order_id}")
def get_order(order_id: str, request: Request, db: Session = Depends(get_session)):
    user: CurrentUser = get_current_user(request)
    order = db.query(Order).filter(Order.id == uuid.UUID(order_id)).first()
    if order is None:
        raise HTTPException(status_code=404, detail="ORDER_NOT_FOUND")
    if str(order.buyer_id) != user.user_id and "ADMIN" not in user.roles:
        raise HTTPException(status_code=403, detail="NOT_ORDER_OWNER")
    return _order_payload(order)


@router.get("/library/me")
def my_library(request: Request, db: Session = Depends(get_session)):
    """The games this user may actually play: entitlements that were never revoked."""
    user: CurrentUser = get_current_user(request)
    rows = (
        db.query(Entitlement)
        .filter(Entitlement.user_id == user.user_id, Entitlement.revoked_at.is_(None))
        .order_by(Entitlement.granted_at.desc())
        .all()
    )
    return {
        "items": [
            {
                "gameId": str(e.game_id),
                "orderId": str(e.order_id),
                "grantedAt": e.granted_at.isoformat() if e.granted_at else None,
            }
            for e in rows
        ],
        "total": len(rows),
    }


@router.get("/internal/entitlements/check")
def check_entitlement(
    userId: str = Query(...),
    gameId: str = Query(...),
    db: Session = Depends(get_session),
):
    """Used by other services that need an ownership answer without a projection."""
    owned = (
        db.query(Entitlement)
        .filter(
            Entitlement.user_id == uuid.UUID(userId),
            Entitlement.game_id == uuid.UUID(gameId),
            Entitlement.revoked_at.is_(None),
        )
        .first()
        is not None
    )
    return {"userId": userId, "gameId": gameId, "owned": owned}
