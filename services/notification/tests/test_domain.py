"""Pure domain tests for the Notification service. No Docker, no MongoDB, no broker."""

from app.domain.model import BROADCAST, build, is_broadcast


def by_user(notifications):
    return {n.user_id: n for n in notifications}


# --- routing: who gets told -----------------------------------------------------

def test_role_grant_notifies_the_user():
    n = build("user.role_granted", {"userId": "u1", "role": "DEVELOPER", "grantedBy": "a"})
    assert len(n) == 1 and n[0].user_id == "u1" and "DEVELOPER" in n[0].body


def test_publish_notifies_the_developer():
    n = build("game.published", {"gameId": "g1", "developerId": "d1", "title": "Space Rogue"})
    assert len(n) == 1 and n[0].user_id == "d1" and "Space Rogue" in n[0].body


def test_purchase_notifies_both_buyer_and_developer():
    n = build("order.game_purchased", {
        "orderId": "o1", "gameId": "g1", "buyerId": "b1", "recipientId": "b1",
        "developerId": "d1", "pricePaidMinor": 450000, "isGift": False})
    assert {x.user_id for x in n} == {"b1", "d1"}
    assert by_user(n)["d1"].type == "GAME_SOLD"
    assert by_user(n)["b1"].type == "GAME_ACQUIRED"


def test_gift_purchase_notifies_the_recipient_not_the_buyer():
    """US-16: the library entry belongs to the recipient, so does the notification."""
    n = build("order.game_purchased", {
        "orderId": "o1", "gameId": "g1", "buyerId": "sender", "recipientId": "receiver",
        "developerId": "d1", "pricePaidMinor": 100, "isGift": True})
    assert "receiver" in {x.user_id for x in n}
    assert by_user(n)["receiver"].type == "GAME_ACQUIRED"


def test_developer_buying_their_own_game_is_notified_once():
    n = build("order.game_purchased", {
        "orderId": "o1", "gameId": "g1", "buyerId": "d1", "recipientId": "d1",
        "developerId": "d1", "pricePaidMinor": 1, "isGift": False})
    assert len(n) == 1


def test_trade_notifies_both_sides():
    n = build("trade.settled", {"tradeId": "t1", "itemId": "i1", "buyerId": "b",
                                "sellerId": "s", "priceMinor": 5000, "quantity": 2})
    assert {x.user_id for x in n} == {"b", "s"}
    assert "bought" in by_user(n)["b"].body
    assert "sold" in by_user(n)["s"].body


# --- US-17: the paid-for gift message -------------------------------------------

def test_gift_message_is_delivered_to_the_recipient():
    """The sender paid a 0.2% surcharge for this message; it must arrive."""
    n = build("order.gift_sent", {"orderId": "o1", "gameId": "g1", "senderId": "s",
                                  "recipientId": "r", "message": "Happy birthday!"})
    assert len(n) == 1
    assert n[0].user_id == "r"
    assert "Happy birthday!" in n[0].body
    assert n[0].data["message"] == "Happy birthday!"


def test_gift_without_a_message_still_notifies():
    n = build("order.gift_sent", {"orderId": "o1", "gameId": "g1", "senderId": "s",
                                  "recipientId": "r", "message": None})
    assert len(n) == 1 and n[0].data["message"] is None


def test_gift_message_is_truncated_not_dropped():
    n = build("order.gift_sent", {"orderId": "o", "gameId": "g", "senderId": "s",
                                  "recipientId": "r", "message": "x" * 5000})
    assert len(n[0].body) < 5000


# --- money rendering ------------------------------------------------------------

def test_refund_renders_minor_units_as_currency():
    n = build("order.refund_issued", {"orderId": "o1", "gameId": "g1",
                                      "userId": "u1", "amountMinor": 450000})
    assert "4,500.00" in n[0].body


def test_topup_renders_amount():
    n = build("wallet.topped_up", {"userId": "u1", "amountMinor": 100000, "source": "PSP"})
    assert "1,000.00" in n[0].body


def test_missing_amount_does_not_crash():
    n = build("order.refund_issued", {"orderId": "o", "gameId": "g", "userId": "u"})
    assert len(n) == 1


# --- items and festivals ---------------------------------------------------------

def test_item_grant_notifies_the_receiver():
    n = build("item.granted", {"itemId": "i1", "gameId": "g1", "userId": "u1", "quantity": 3})
    assert n[0].user_id == "u1" and "3" in n[0].body


def test_festival_is_a_broadcast():
    n = build("festival.started", {"festivalId": "f1", "entries": [
        {"gameId": "g1", "discountPercent": 30}, {"gameId": "g2", "discountPercent": 50}]})
    assert len(n) == 1 and is_broadcast(n[0])
    assert n[0].user_id == BROADCAST
    assert "2" in n[0].body


# --- resilience -----------------------------------------------------------------

def test_unknown_event_produces_nothing_and_does_not_raise():
    """A pure consumer must never be the reason another team cannot add an event."""
    assert build("some.future.event", {"anything": True}) == []


def test_empty_payload_is_survivable():
    assert build("unknown", {}) == []
    assert build("unknown", None) == []
