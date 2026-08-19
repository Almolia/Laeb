"""Pure domain tests for the Review service. No Docker, no MongoDB."""

import pytest

from app.domain.rules import (
    apply_reaction,
    count_reactions,
    remove_reaction,
    user_reaction,
    validate_emoji,
    validate_review_content,
)


# --- US-19: a review needs BOTH a verdict and an explanation --------------------

def test_valid_review_passes():
    validate_review_content("LIKE", "A genuinely excellent roguelike.")


def test_verdict_is_mandatory_and_constrained():
    for bad in ["MAYBE", "like", "", None]:
        with pytest.raises(ValueError):
            validate_review_content(bad, "A perfectly long explanation here.")


def test_text_is_mandatory():
    with pytest.raises(ValueError):
        validate_review_content("LIKE", "")
    with pytest.raises(ValueError):
        validate_review_content("LIKE", "   ")


def test_text_must_be_an_actual_explanation():
    """The requirement says the critic must explain their opinion."""
    with pytest.raises(ValueError):
        validate_review_content("DISLIKE", "bad")


# --- US-22: emoji reactions ----------------------------------------------------

def test_emoji_accepted():
    assert validate_emoji("🔥") == "🔥"


def test_text_rejected_as_emoji():
    for bad in ["LGTM", "", "this is not an emoji at all"]:
        with pytest.raises(ValueError):
            validate_emoji(bad)


def test_one_reaction_per_user_replaces():
    r = apply_reaction({}, "u1", "👍")
    r = apply_reaction(r, "u1", "🔥")
    assert count_reactions(r) == 1
    assert user_reaction(r, "u1") == "🔥"


def test_replacement_works_for_emoji_outside_any_fixed_list():
    """The previous implementation cleared only 👍/🔥/👎 when replacing, so any other
    emoji stacked instead of replacing."""
    r = apply_reaction({}, "u1", "🎉")
    r = apply_reaction(r, "u1", "🚀")
    assert count_reactions(r) == 1
    assert user_reaction(r, "u1") == "🚀"


def test_different_users_stack():
    r = apply_reaction({}, "u1", "👍")
    r = apply_reaction(r, "u2", "👍")
    assert count_reactions(r) == 2


def test_removing_drops_empty_buckets():
    r = apply_reaction({}, "u1", "👍")
    assert remove_reaction(r, "u1") == {}


def test_removing_a_reaction_never_made_is_a_no_op():
    r = apply_reaction({}, "u1", "👍")
    assert remove_reaction(r, "u2") == {"👍": ["u1"]}


def test_counts_on_empty():
    assert count_reactions(None) == 0
    assert user_reaction(None, "u1") is None
