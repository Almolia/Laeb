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
    # basePrice and surcharge were missing, so response_model stripped them and a
    # client could not see the 0.2% gift-message fee it had just been charged (US-17).
    basePriceMinor: int
    surchargeMinor: int = 0
    totalMinor: int
    isGift: bool
    giftMessage: Optional[str] = None
    status: str
    createdAt: datetime
    refundableUntil: Optional[datetime] = None