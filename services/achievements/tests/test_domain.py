"""Pure domain tests for the Achievements service. No Docker, no database, no broker."""

import pytest

from app.domain.model import (
    BY_CODE,
    DEFINITIONS,
    GAMES_OWNED,
    GIFTS_SENT,
    MAX_POST_REACTIONS,
    POSTS_AUTHORED,
    TOTAL_SPENT_MINOR,
    TRADES_COMPLETED,
    XP_PER_LEVEL,
    DomainError,
    clamp_counter,
    counter_deltas,
    evaluate,
    level_for_xp,
    xp_to_next_level,
)


def codes(defs):
    return {d.code for d in defs}


# --- levelling ------------------------------------------------------------------

def test_level_starts_at_one():
    assert level_for_xp(0) == 1


def test_level_increases_every_threshold():
    assert level_for_xp(XP_PER_LEVEL - 1) == 1
    assert level_for_xp(XP_PER_LEVEL) == 2
    assert level_for_xp(XP_PER_LEVEL * 3 + 10) == 4


def test_negative_xp_rejected():
    with pytest.raises(DomainError):
        level_for_xp(-1)


def test_xp_to_next_level():
    assert xp_to_next_level(0) == XP_PER_LEVEL
    assert xp_to_next_level(XP_PER_LEVEL - 1) == 1


# --- definitions ----------------------------------------------------------------

def test_definition_codes_are_unique():
    assert len(BY_CODE) == len(DEFINITIONS)


def test_every_definition_awards_positive_xp():
    assert all(d.xp > 0 for d in DEFINITIONS)


def test_progress_is_capped_at_the_threshold():
    first = BY_CODE["FIRST_PURCHASE"]
    assert first.progress({GAMES_OWNED: 99}) == (1, 1)
    assert first.progress({}) == (0, 1)


# --- evaluation -----------------------------------------------------------------

def test_first_purchase_unlocks():
    assert "FIRST_PURCHASE" in codes(evaluate({GAMES_OWNED: 1}, set()))


def test_nothing_unlocks_on_empty_stats():
    assert evaluate({}, set()) == []


def test_tiers_unlock_together_when_jumped():
    earned = codes(evaluate({GAMES_OWNED: 5}, set()))
    assert {"FIRST_PURCHASE", "COLLECTOR_5"} <= earned
    assert "LIBRARIAN_20" not in earned


def test_already_unlocked_is_not_returned_again():
    """Re-evaluating after every event must not award the same XP twice."""
    assert evaluate({GAMES_OWNED: 1}, {"FIRST_PURCHASE"}) == []


def test_achievements_are_never_revoked():
    """A refund can push games_owned back below the threshold; the badge stays."""
    held = {"FIRST_PURCHASE"}
    assert evaluate({GAMES_OWNED: 0}, held) == []


def test_big_spender_threshold():
    assert "BIG_SPENDER" not in codes(evaluate({TOTAL_SPENT_MINOR: 999_999}, set()))
    assert "BIG_SPENDER" in codes(evaluate({TOTAL_SPENT_MINOR: 1_000_000}, set()))


def test_forum_achievements_use_derived_counters():
    earned = codes(evaluate({POSTS_AUTHORED: 10, MAX_POST_REACTIONS: 10}, set()))
    assert {"COMMUNITY_VOICE", "POPULAR_POST"} <= earned


# --- event mapping --------------------------------------------------------------

def test_purchase_moves_owner_and_spender():
    deltas = counter_deltas("order.game_purchased", {
        "buyerId": "b", "recipientId": "b", "gameId": "g", "pricePaidMinor": 5000})
    assert any(d.counter == GAMES_OWNED and d.user_id == "b" and d.delta == 1 for d in deltas)
    assert any(d.counter == TOTAL_SPENT_MINOR and d.delta == 5000 for d in deltas)


def test_gift_credits_the_library_to_the_recipient_and_spend_to_the_buyer():
    """US-16: the receiver gains the game, the sender spent the money."""
    deltas = counter_deltas("order.game_purchased", {
        "buyerId": "sender", "recipientId": "receiver", "pricePaidMinor": 300})
    owned = [d for d in deltas if d.counter == GAMES_OWNED]
    spent = [d for d in deltas if d.counter == TOTAL_SPENT_MINOR]
    assert owned[0].user_id == "receiver"
    assert spent[0].user_id == "sender"


def test_gift_sent_credits_the_sender():
    deltas = counter_deltas("order.gift_sent", {"senderId": "s", "recipientId": "r"})
    assert deltas == [d for d in deltas if d.user_id == "s" and d.counter == GIFTS_SENT]


def test_refund_decrements_the_library():
    deltas = counter_deltas("order.refund_issued", {"userId": "u", "gameId": "g"})
    assert deltas[0].counter == GAMES_OWNED and deltas[0].delta == -1


def test_trade_credits_both_parties():
    deltas = counter_deltas("trade.settled", {"buyerId": "b", "sellerId": "s"})
    assert {d.user_id for d in deltas} == {"b", "s"}
    assert all(d.counter == TRADES_COMPLETED for d in deltas)


def test_item_grant_uses_the_quantity():
    deltas = counter_deltas("item.granted", {"userId": "u", "quantity": 7})
    assert deltas[0].delta == 7


def test_unknown_event_yields_nothing():
    assert counter_deltas("some.future.event", {"x": 1}) == []
    assert counter_deltas("order.game_purchased", {}) == []


# --- counter hygiene ------------------------------------------------------------

def test_counters_never_go_negative():
    """A refund on an empty library must not require two purchases to earn the badge."""
    assert clamp_counter(-3) == 0
    assert clamp_counter(4) == 4
