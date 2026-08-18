"""Notification domain layer.

Pure Python: no FastAPI, no MongoDB, no broker. The whole service reduces to one
decision -- given a domain event, who should be told and what should it say -- and
that decision lives here, so it is fully testable without any infrastructure.

Notification is a PURE CONSUMER: no other service calls it and it calls no one. That
is the point. It was added to the event stream without a single change to any
existing service, which is NFR-08 (modifiability) demonstrated rather than asserted.
"""

from __future__ import annotations

from dataclasses import dataclass

MESSAGE_MAX_LENGTH = 2000

# Sentinel recipient for platform-wide announcements; the worker fans these out.
BROADCAST = "*"


class DomainError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class Notification:
    """One notification destined for one user."""

    user_id: str
    type: str
    title: str
    body: str
    data: dict


def _minor_to_display(amount_minor: int | None) -> str:
    """Money crosses the wire as integer minor units; render it only at the edge."""
    if amount_minor is None:
        return "an unknown amount"
    return f"{amount_minor / 100:,.2f}"


def build(event_name: str, payload: dict) -> list[Notification]:
    """Translate a domain event into zero or more notifications.

    Returning a list (not a single object) matters: a purchase legitimately notifies
    two different people -- the buyer and the developer who earned the revenue share.

    Unknown events return [] rather than raising. A pure consumer must never become a
    reason that another team cannot add an event.
    """
    p = payload or {}

    if event_name == "user.role_granted":
        role = p.get("role", "a new role")
        return [Notification(
            user_id=p["userId"], type="ROLE_GRANTED",
            title="Your account was upgraded",
            body=f"You now have the {role} role.",
            data={"role": role},
        )]

    if event_name == "game.published":
        return [Notification(
            user_id=p["developerId"], type="GAME_PUBLISHED",
            title="Your game is live",
            body=f"\"{p.get('title', 'Your game')}\" is now on sale.",
            data={"gameId": p.get("gameId")},
        )]

    if event_name == "order.game_purchased":
        out: list[Notification] = []
        recipient = p.get("recipientId") or p.get("buyerId")
        title = p.get("title") or "a game"
        if recipient:
            out.append(Notification(
                user_id=recipient, type="GAME_ACQUIRED",
                title="A game was added to your library",
                body=f"{title} is now yours to play.",
                data={"gameId": p.get("gameId"), "orderId": p.get("orderId")},
            ))
        developer = p.get("developerId")
        # Do not tell a developer they sold a game to themselves.
        if developer and developer != recipient:
            out.append(Notification(
                user_id=developer, type="GAME_SOLD",
                title="You made a sale",
                body=f"Someone bought {title}. Your 70% share is in your wallet.",
                data={"gameId": p.get("gameId"), "orderId": p.get("orderId")},
            ))
        return out

    if event_name == "order.gift_sent":
        # US-17: the sender paid a 0.2% surcharge specifically so this message would
        # be delivered. Dropping it would silently void something they were charged for.
        message = (p.get("message") or "").strip()
        body = "Someone sent you a game as a gift."
        if message:
            body += f" They wrote: \"{message[:MESSAGE_MAX_LENGTH]}\""
        return [Notification(
            user_id=p["recipientId"], type="GIFT_RECEIVED",
            title="You received a gift",
            body=body,
            data={"gameId": p.get("gameId"), "senderId": p.get("senderId"),
                  "message": message or None},
        )]

    if event_name == "order.refund_issued":
        return [Notification(
            user_id=p["userId"], type="REFUND_PROCESSED",
            title="Your refund is complete",
            body=f"{_minor_to_display(p.get('amountMinor'))} is back in your wallet.",
            data={"orderId": p.get("orderId"), "gameId": p.get("gameId")},
        )]

    if event_name == "wallet.topped_up":
        return [Notification(
            user_id=p["userId"], type="WALLET_TOPPED_UP",
            title="Wallet topped up",
            body=f"{_minor_to_display(p.get('amountMinor'))} was added to your wallet.",
            data={"source": p.get("source")},
        )]

    if event_name == "item.granted":
        return [Notification(
            user_id=p["userId"], type="ITEM_GRANTED",
            title="You received an item",
            body=f"{p.get('quantity', 1)} item(s) were added to your inventory.",
            data={"itemId": p.get("itemId"), "gameId": p.get("gameId"),
                  "quantity": p.get("quantity")},
        )]

    if event_name == "trade.settled":
        price = _minor_to_display(p.get("priceMinor"))
        qty = p.get("quantity", 1)
        return [
            Notification(
                user_id=p["buyerId"], type="TRADE_COMPLETED",
                title="Your trade completed",
                body=f"You bought {qty} item(s) at {price} each.",
                data={"tradeId": p.get("tradeId"), "itemId": p.get("itemId")},
            ),
            Notification(
                user_id=p["sellerId"], type="TRADE_COMPLETED",
                title="Your trade completed",
                body=f"You sold {qty} item(s) at {price} each.",
                data={"tradeId": p.get("tradeId"), "itemId": p.get("itemId")},
            ),
        ]

    if event_name == "festival.started":
        # Broadcast: no single recipient, so the worker fans this out to everyone it
        # knows about. Represented with a sentinel user id rather than a special case.
        return [Notification(
            user_id=BROADCAST, type="FESTIVAL_STARTED",
            title="A festival has begun",
            body=f"{len(p.get('entries', []))} game(s) are discounted right now.",
            data={"festivalId": p.get("festivalId"), "entries": p.get("entries", [])},
        )]

    return []


def is_broadcast(notification: Notification) -> bool:
    return notification.user_id == BROADCAST
