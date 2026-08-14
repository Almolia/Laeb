from datetime import datetime, timedelta, timezone
from shared_kernel.money import gift_message_surcharge

REFUND_WINDOW_HOURS = 12

def gift_total(price_minor: int, has_message: bool) -> tuple[int, int]:
    """Returns a tuple of (surcharge_amount, total_amount)."""
    surcharge = gift_message_surcharge(price_minor) if has_message else 0
    return surcharge, price_minor + surcharge

def refund_deadline(purchased_at: datetime) -> datetime:
    return purchased_at + timedelta(hours=REFUND_WINDOW_HOURS)

def is_refundable(purchased_at: datetime, current_time: datetime | None = None) -> bool:
    if current_time is None:
        current_time = datetime.now(timezone.utc)
    return current_time <= refund_deadline(purchased_at)