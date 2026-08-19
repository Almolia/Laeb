"""Pure domain tests for the Forum service. No Docker, no MongoDB, no broker."""

import pytest

from app.domain.model import (
    MAX_MEDIA_PER_POST,
    Actor,
    DomainError,
    apply_reaction,
    assert_can_modify,
    clamp_pagination,
    count_reactions,
    normalize_search_term,
    remove_reaction,
    user_reaction,
    validate_body,
    validate_comment_body,
    validate_emoji,
    validate_media_urls,
    validate_title,
)


# --- US-30: posts --------------------------------------------------------------

def test_title_is_trimmed():
    assert validate_title("  Great game  ") == "Great game"


def test_title_bounds():
    with pytest.raises(DomainError):
        validate_title("ab")
    with pytest.raises(DomainError):
        validate_title("x" * 301)


def test_body_required():
    with pytest.raises(DomainError):
        validate_body("   ")


def test_media_urls_must_be_http():
    assert validate_media_urls(["https://cdn/a.png"]) == ["https://cdn/a.png"]
    with pytest.raises(DomainError):
        validate_media_urls(["javascript:alert(1)"])
    with pytest.raises(DomainError):
        validate_media_urls(["data:text/html;base64,AAAA"])


def test_media_urls_are_capped():
    with pytest.raises(DomainError):
        validate_media_urls([f"https://cdn/{i}.png" for i in range(MAX_MEDIA_PER_POST + 1)])


def test_blank_media_entries_are_dropped():
    assert validate_media_urls(["", "  ", "https://cdn/a.png"]) == ["https://cdn/a.png"]


def test_no_media_is_fine():
    assert validate_media_urls(None) == []


# --- US-31: comments -----------------------------------------------------------

def test_comment_body_required_and_bounded():
    assert validate_comment_body("  nice  ") == "nice"
    with pytest.raises(DomainError):
        validate_comment_body("")
    with pytest.raises(DomainError):
        validate_comment_body("x" * 5001)


# --- US-32: emoji feedback -----------------------------------------------------

def test_emoji_accepts_real_emoji():
    assert validate_emoji("🔥") == "🔥"
    assert validate_emoji("👍") == "👍"


def test_emoji_rejects_text():
    with pytest.raises(DomainError):
        validate_emoji("LGTM")
    with pytest.raises(DomainError):
        validate_emoji("")
    with pytest.raises(DomainError):
        validate_emoji("this is an essay not an emoji")


def test_one_reaction_per_user_replaces_the_previous():
    """US-32: a user reacting twice must not count twice."""
    reactions = apply_reaction({}, "u1", "👍")
    reactions = apply_reaction(reactions, "u1", "🔥")
    assert count_reactions(reactions) == 1
    assert user_reaction(reactions, "u1") == "🔥"


def test_different_users_stack():
    reactions = apply_reaction({}, "u1", "👍")
    reactions = apply_reaction(reactions, "u2", "👍")
    assert count_reactions(reactions) == 2


def test_removing_a_reaction_drops_the_empty_bucket():
    reactions = apply_reaction({}, "u1", "👍")
    reactions = remove_reaction(reactions, "u1")
    assert reactions == {}
    assert count_reactions(reactions) == 0


def test_removing_a_reaction_the_user_never_made_is_a_no_op():
    reactions = apply_reaction({}, "u1", "👍")
    assert remove_reaction(reactions, "someone-else") == {"👍": ["u1"]}


def test_count_of_empty_reactions():
    assert count_reactions(None) == 0
    assert count_reactions({}) == 0


# --- US-33: search -------------------------------------------------------------

def test_blank_search_term_becomes_none():
    assert normalize_search_term(None) is None
    assert normalize_search_term("   ") is None


def test_search_term_is_trimmed():
    assert normalize_search_term("  rogue  ") == "rogue"


def test_search_term_is_bounded():
    with pytest.raises(DomainError):
        normalize_search_term("x" * 201)


def test_pagination_is_clamped():
    assert clamp_pagination(None, None) == (20, 0)
    assert clamp_pagination(5000, -3) == (100, 0)
    assert clamp_pagination(0, 10) == (1, 10)


# --- authorisation -------------------------------------------------------------

def test_author_can_modify_own_content():
    assert_can_modify(Actor("u1"), "u1")


def test_stranger_cannot_modify():
    with pytest.raises(DomainError):
        assert_can_modify(Actor("u2"), "u1")


def test_admin_can_moderate_anything():
    assert_can_modify(Actor("mod", ("ADMIN",)), "u1")
