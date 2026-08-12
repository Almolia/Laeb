import os
import uuid
from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy.orm import Session
from app.infrastructure.models import Order, Entitlement, RefundRequest
from app.infrastructure.http import get_effective_price, purchase_split, reverse_transaction
from app.domain.rules import gift_total, is_refundable

from shared_kernel.outbox import enqueue
from shared_kernel.logging import correlation_id


def execute_purchase_saga(
        db: Session,
        buyer_id: str,
        game_id: str,
        recipient_id: str,
        is_gift: bool = False,
        message: str = None
) -> Order:
    current_correlation_id = correlation_id.get()

    # 1. Validate Entitlement
    existing = db.query(Entitlement).filter_by(user_id=recipient_id, game_id=game_id).first()
    if existing:
        raise HTTPException(status_code=409, detail="ALREADY_OWNED")

    # 2. Get Price from Catalog
    try:
        catalog_data = get_effective_price(str(game_id), current_correlation_id)
        base_price = catalog_data['priceMinor']
        developer_id = catalog_data['developerId']
    except Exception:
        raise HTTPException(status_code=404, detail="GAME_NOT_FOUND_OR_UNPUBLISHED")

    surcharge, total_price = gift_total(base_price, bool(message)) if is_gift else (0, base_price)

    # 3. Create Pending Order
    order = Order(
        buyer_id=buyer_id, recipient_id=recipient_id, game_id=game_id, developer_id=developer_id,
        base_price_minor=base_price, surcharge_minor=surcharge, total_minor=total_price,
        is_gift=is_gift, gift_message=message, status="PENDING"
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    # 4. Debit Wallet via 70/30 split endpoint
    try:
        wallet_resp = purchase_split({
            "buyerId": str(buyer_id), "developerId": str(developer_id),
            "amountMinor": base_price, "surchargeMinor": surcharge
        }, current_correlation_id, idempotency_key=str(order.id))
        tx_group_id = wallet_resp['txGroupId']
    except Exception:
        order.status = "FAILED"
        order.failure_reason = "INSUFFICIENT_FUNDS"
        db.commit()
        raise HTTPException(status_code=409, detail="INSUFFICIENT_FUNDS")

    # 5. Local Tx + Outbox (with Saga Compensation hook)
    try:
        if os.getenv("DEMO_FAIL_ENTITLEMENT") == "true":
            raise Exception("Demo Forced Failure")

        order.wallet_tx_group_id = tx_group_id
        db.add(Entitlement(user_id=recipient_id, game_id=game_id, order_id=order.id))
        order.status = "COMPLETED"
        order.completed_at = datetime.now(timezone.utc)

        # Enqueue domain event inside the same transaction
        enqueue(db, "order.game_purchased", {
            "orderId": str(order.id), "gameId": str(game_id), "buyerId": str(buyer_id),
            "recipientId": str(recipient_id), "developerId": str(developer_id),
            "pricePaidMinor": total_price, "isGift": is_gift
        }, producer="order")

        if is_gift:
            enqueue(db, "order.gift_sent", {
                "orderId": str(order.id), "gameId": str(game_id), "senderId": str(buyer_id),
                "recipientId": str(recipient_id), "message": message
            }, producer="order")

        db.commit()
        return order

    except Exception:
        # SAGA COMPENSATION: Roll back local DB changes and command wallet to reverse money
        db.rollback()
        reverse_transaction(
            str(tx_group_id),
            reason="ENTITLEMENT_FAILED",
            correlation_id=current_correlation_id,
            idempotency_key=f"{order.id}-compensate"
        )
        order.status = "FAILED"
        order.failure_reason = "ENTITLEMENT_FAILED"
        db.add(order)
        db.commit()
        raise HTTPException(status_code=500, detail="PURCHASE_FAILED_COMPENSATED")


def execute_refund_saga(db: Session, order_id: uuid.UUID, user_id: str, correlation_id: str) -> int:
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order or str(order.buyer_id) != user_id:
        raise HTTPException(status_code=403, detail="NOT_ORDER_OWNER")
    if order.status != "COMPLETED":
        raise HTTPException(status_code=409, detail="ORDER_NOT_COMPLETED")
    if not is_refundable(order.completed_at):
        raise HTTPException(status_code=409, detail="REFUND_WINDOW_EXPIRED")

    # Reverse money in Wallet
    reverse_transaction(str(order.wallet_tx_group_id), reason="REFUND", correlation_id=correlation_id,
                        idempotency_key=f"{order.id}-refund")

    # Local updates
    entitlement = db.query(Entitlement).filter_by(order_id=order.id).first()
    if entitlement:
        entitlement.revoked_at = datetime.now(timezone.utc)

    order.status = "REFUNDED"
    db.add(RefundRequest(order_id=order.id, requested_by=user_id, status="APPROVED", reason="USER_REQUEST"))

    enqueue(db, "order.refund_issued", {
        "orderId": str(order.id), "gameId": str(order.game_id), "userId": str(user_id),
        "amountMinor": order.base_price_minor
    }, producer="order")

    db.commit()
    return order.base_price_minor