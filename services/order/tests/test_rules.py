"""Pure domain tests for the Order service. No Docker, no database.

Covers the two rules the project definition states numerically, so a regression in
either shows up here rather than in a live demo.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.domain.rules import REFUND_WINDOW_HOURS, gift_total, is_refundable, refund_deadline


# --- US-17: the gift-message surcharge is 0.2%, not 200% -----------------------

def test_no_message_means_no_surcharge():
    assert gift_total(500_000, False) == (0, 500_000)


def test_message_adds_two_per_mille():
    """0.2% of 500,000 is 1,000 — the Phase 1 report originally said 200%."""
    surcharge, total = gift_total(500_000, True)
    assert surcharge == 1_000
    assert total == 501_000


@pytest.mark.parametrize("price,surcharge", [
    (100_000, 200),
    (1_000, 2),
    (100, 0),        # rounds to nothing at small values
    (0, 0),
])
def test_surcharge_scales_with_price(price, surcharge):
    assert gift_total(price, True)[0] == surcharge


def test_total_is_always_price_plus_surcharge():
    for price in (0, 1, 999, 450_000, 12_345_678):
        s, t = gift_total(price, True)
        assert t == price + s


def test_surcharge_is_never_larger_than_the_game():
    """A sanity bound that would have caught the 200% misreading immediately."""
    for price in (1_000, 450_000, 9_999_999):
        s, _ = gift_total(price, True)
        assert s < price


# --- US-18: the 12-hour refund window ------------------------------------------

def test_window_is_twelve_hours():
    assert REFUND_WINDOW_HOURS == 12


def test_deadline_is_twelve_hours_after_purchase():
    t = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert refund_deadline(t) == t + timedelta(hours=12)


def test_refundable_inside_the_window():
    t = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert is_refundable(t, t)
    assert is_refundable(t, t + timedelta(hours=11, minutes=59))


def test_exactly_on_the_boundary_is_still_refundable():
    t = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert is_refundable(t, t + timedelta(hours=12))


def test_not_refundable_after_the_window():
    t = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert not is_refundable(t, t + timedelta(hours=12, seconds=1))
    assert not is_refundable(t, t + timedelta(days=3))
