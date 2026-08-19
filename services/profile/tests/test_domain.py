"""Pure domain tests: no Docker, no database, no broker.

Run with:  pytest services/profile/tests -q
"""

import pytest

from app.domain.model import (
    PRESENCE_TTL_SECONDS,
    TOP_POSTS_LIMIT,
    DomainError,
    RankedPost,
    normalize_display_name,
    post_score,
    select_top_posts,
    validate_avatar_url,
    validate_bio,
)


def post(pid: str, reactions: int = 0, comments: int = 0, game: str = "g1") -> RankedPost:
    return RankedPost(
        post_id=pid,
        game_id=game,
        title=f"post {pid}",
        reaction_count=reactions,
        comment_count=comments,
    )


# --- US-07: ranking rule -------------------------------------------------------

def test_score_is_reactions_plus_comments():
    assert post_score(3, 4) == 7
    assert post_score(0, 0) == 0


def test_negative_counters_are_rejected():
    with pytest.raises(DomainError):
        post_score(-1, 0)


def test_top_posts_keeps_only_five():
    posts = [post(f"p{i}", reactions=i) for i in range(10)]
    top = select_top_posts(posts)
    assert len(top) == TOP_POSTS_LIMIT


def test_top_posts_ordered_by_score_descending():
    posts = [post("a", 1, 1), post("b", 10, 0), post("c", 2, 5)]
    assert [p.post_id for p in select_top_posts(posts)] == ["b", "c", "a"]


def test_reactions_and_comments_are_weighted_equally():
    """US-07 counts feedback AND comments; 5 reactions must rank the same as
    5 comments, and the tie is broken deterministically by post_id."""
    top = select_top_posts([post("z", 5, 0), post("a", 0, 5)])
    assert [p.post_id for p in top] == ["a", "z"]


def test_ranking_is_deterministic_across_repeated_calls():
    posts = [post("c", 2, 0), post("a", 2, 0), post("b", 2, 0)]
    first = [p.post_id for p in select_top_posts(posts)]
    second = [p.post_id for p in select_top_posts(list(reversed(posts)))]
    assert first == second == ["a", "b", "c"]


def test_top_posts_spans_multiple_forums():
    """The widget is explicitly "across ALL forums", not per-game."""
    posts = [post("p1", 9, 0, game="game-1"), post("p2", 4, 0, game="game-2")]
    top = select_top_posts(posts)
    assert {p.game_id for p in top} == {"game-1", "game-2"}


def test_fewer_than_five_posts_is_fine():
    assert len(select_top_posts([post("p1"), post("p2")])) == 2


def test_empty_is_empty():
    assert select_top_posts([]) == []


# --- US-05: profile validation -------------------------------------------------

def test_display_name_falls_back_to_username():
    assert normalize_display_name(None, "gamer42") == "gamer42"
    assert normalize_display_name("   ", "gamer42") == "gamer42"


def test_display_name_is_trimmed():
    assert normalize_display_name("  Ali  ", "fallback") == "Ali"


def test_display_name_too_long_is_rejected():
    with pytest.raises(DomainError):
        normalize_display_name("x" * 101, "fallback")


def test_avatar_must_be_http_url():
    assert validate_avatar_url("https://cdn/x.png") == "https://cdn/x.png"
    assert validate_avatar_url("") is None
    assert validate_avatar_url(None) is None
    with pytest.raises(DomainError):
        validate_avatar_url("javascript:alert(1)")


def test_bio_is_trimmed_and_bounded():
    assert validate_bio("  hi  ") == "hi"
    assert validate_bio("   ") is None
    with pytest.raises(DomainError):
        validate_bio("x" * 2001)


# --- US-08: presence -----------------------------------------------------------

def test_presence_ttl_is_longer_than_the_client_heartbeat_interval():
    """Client sends a heartbeat every ~30s; the TTL must survive one missed beat
    but still expire quickly enough to look live."""
    assert 30 < PRESENCE_TTL_SECONDS <= 120


# --- US-06 / US-16: whose library does a purchase land in? ---------------------

def test_normal_purchase_lands_in_the_buyers_library():
    from app.domain.model import resolve_library_owner

    assert resolve_library_owner("buyer-1", "buyer-1") == "buyer-1"


def test_gift_lands_in_the_recipients_library_not_the_senders():
    """US-16: the sender pays, the receiver owns."""
    from app.domain.model import resolve_library_owner

    assert resolve_library_owner("sender-1", "receiver-9") == "receiver-9"


def test_missing_recipient_falls_back_to_buyer():
    from app.domain.model import resolve_library_owner

    assert resolve_library_owner("buyer-1", None) == "buyer-1"
    assert resolve_library_owner("buyer-1", "   ") == "buyer-1"


def test_unresolvable_owner_is_rejected():
    from app.domain.model import DomainError, resolve_library_owner

    with pytest.raises(DomainError):
        resolve_library_owner(None, None)
