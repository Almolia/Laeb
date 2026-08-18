from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.orm import Session

from shared_kernel.db import get_session
from shared_kernel.auth import get_current_user, CurrentUser
from shared_kernel.idempotency import replay, record

from app.application.sagas import execute_purchase_saga
from app.adapters.schemas import CreateOrderRequest, OrderResponse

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

    response_data = {
        "id": str(order.id),
        "gameId": str(order.game_id),
        "buyerId": str(order.buyer_id),
        "recipientId": str(order.recipient_id),
        "totalMinor": order.total_minor,
        "isGift": order.is_gift,
        "status": order.status,
        "createdAt": order.created_at.isoformat()
    }

    # Record response for future identical keys
    # mode="json" keeps UUIDs as strings; the plain dump left UUID objects in
    # the body and the idempotency hash then failed with 'not JSON serializable'.
    record(db, idempotency_key, payload.model_dump(mode="json"), response_data)
    db.commit()

    return response_data