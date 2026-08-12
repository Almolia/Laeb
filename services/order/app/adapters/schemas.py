from pydantic import BaseModel, Field
from typing import Optional
from uuid import UUID
from datetime import datetime

class CreateOrderRequest(BaseModel):
    gameId: UUID

class CreateGiftRequest(BaseModel):
    gameId: UUID
    recipientId: UUID
    message: Optional[str] = Field(None, max_length=500)

class OrderResponse(BaseModel):
    id: UUID
    gameId: UUID
    buyerId: UUID
    recipientId: UUID
    totalMinor: int
    isGift: bool
    status: str
    createdAt: datetime
    refundableUntil: Optional[datetime] = None

class RefundResponse(BaseModel):
    refundedAmountMinor: int

class EntitlementCheckResponse(BaseModel):
    owned: bool