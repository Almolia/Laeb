import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Boolean, BigInteger, Text, DateTime, ForeignKey, Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from shared_kernel.db import Base
from shared_kernel.idempotency import IdempotencyKey  # noqa: F401
from shared_kernel.inbox import ProcessedEvent  # noqa: F401
from shared_kernel.outbox import OutboxMessage  # noqa: F401


def utc_now():
    return datetime.now(timezone.utc)


class Order(Base):
    __tablename__ = 'orders'

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    buyer_id = Column(UUID(as_uuid=True), nullable=False)
    recipient_id = Column(UUID(as_uuid=True), nullable=False)
    game_id = Column(UUID(as_uuid=True), nullable=False)
    developer_id = Column(UUID(as_uuid=True), nullable=False)

    base_price_minor = Column(BigInteger, nullable=False)
    surcharge_minor = Column(BigInteger, nullable=False, default=0)
    total_minor = Column(BigInteger, nullable=False)

    is_gift = Column(Boolean, nullable=False, default=False)
    gift_message = Column(Text, nullable=True)

    status = Column(String(20), nullable=False)  # PENDING, COMPLETED, FAILED, REFUNDED
    wallet_tx_group_id = Column(UUID(as_uuid=True), nullable=True)
    failure_reason = Column(String(100), nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index('ix_orders_buyer', 'buyer_id', 'created_at', postgresql_ops={'created_at': 'DESC'}),)


class Entitlement(Base):
    __tablename__ = 'entitlements'

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    game_id = Column(UUID(as_uuid=True), nullable=False)
    order_id = Column(UUID(as_uuid=True), ForeignKey('orders.id'), nullable=False)

    granted_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    revoked_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (UniqueConstraint('user_id', 'game_id', name='uq_user_game_entitlement'),)


class RefundRequest(Base):
    __tablename__ = 'refund_requests'

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id = Column(UUID(as_uuid=True), ForeignKey('orders.id'), nullable=False)
    requested_by = Column(UUID(as_uuid=True), nullable=False)
    status = Column(String(20), nullable=False)
    reason = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)