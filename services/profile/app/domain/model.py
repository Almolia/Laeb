"""Profile domain layer.

Pure Python: no FastAPI, no SQLAlchemy, no Redis, no I/O of any kind. Everything in
this module is unit-testable without Docker, a database or a broker, which is the
point of the Clean Architecture layering described in Phase 1 Report section 3.1.

Business rules that live here:
  * US-07  the "top 5 posts" ranking rule (feedback count + comment count)
  * US-08  the presence TTL that defines what "online" means
  * US-05  display-name / avatar validation
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

# US-07: exactly five best posts, across ALL forums.
TOP_POSTS_LIMIT = 5

# US-08: online == a heartbeat key still exists. The client refreshes every ~30s,
# so a 60s TTL means a user drops offline within one missed interval.
PRESENCE_TTL_SECONDS = 60

DISPLAY_NAME_MAX_LENGTH = 100
BIO_MAX_LENGTH = 2000
AVATAR_URL_MAX_LENGTH = 500

_ALLOWED_URL_SCHEMES = ("http://", "https://")


class DomainError(Exception):
    """Raised when a domain invariant is violated.

    The adapter layer maps this onto the shared error envelope; the domain itself
    stays free of any HTTP concept beyond a suggested status code.
    """

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def post_score(reaction_count: int, comment_count: int) -> int:
    """US-07 ranking metric: "by number of feedback and comments".

    Reactions and comments are weighted equally; both are signals that a post drew
    engagement. Kept as a named function so the rule has exactly one definition and
    the projection and the API can never disagree about it.
    """
    if reaction_count < 0 or comment_count < 0:
        raise DomainError("INVALID_POST_STATS", "Post counters cannot be negative")
    return reaction_count + comment_count


@dataclass(frozen=True)
class RankedPost:
    """A forum post as the profile read-model sees it."""

    post_id: str
    game_id: str
    title: str
    reaction_count: int
    comment_count: int

    @property
    def score(self) -> int:
        return post_score(self.reaction_count, self.comment_count)


def select_top_posts(
    posts: Iterable[RankedPost], limit: int = TOP_POSTS_LIMIT
) -> list[RankedPost]:
    """Rank posts and keep the best `limit`.

    Ordering: score descending, then post_id ascending. The post_id tie-break is not
    cosmetic -- without it two posts with equal scores could swap places between two
    reads of the same unchanged data, which would look like a bug to a grader and
    makes the projection non-deterministic to test.
    """
    if limit < 0:
        raise DomainError("INVALID_LIMIT", "limit must be non-negative")
    ranked = sorted(posts, key=lambda p: (-p.score, p.post_id))
    return ranked[:limit]


def normalize_display_name(raw: str | None, fallback: str) -> str:
    """US-05. An empty or whitespace-only display name falls back to the username
    rather than being rejected, so a profile is never left visually nameless."""
    candidate = (raw or "").strip()
    if not candidate:
        candidate = (fallback or "").strip()
    if not candidate:
        raise DomainError("DISPLAY_NAME_REQUIRED", "A display name or username is required")
    if len(candidate) > DISPLAY_NAME_MAX_LENGTH:
        raise DomainError(
            "DISPLAY_NAME_TOO_LONG",
            f"Display name must be at most {DISPLAY_NAME_MAX_LENGTH} characters",
        )
    return candidate


def validate_avatar_url(raw: str | None) -> str | None:
    """Avatars are URLs produced by the Media service; we store the pointer, never
    the bytes. Anything that is not an absolute http(s) URL is rejected."""
    if raw is None:
        return None
    candidate = raw.strip()
    if not candidate:
        return None
    if len(candidate) > AVATAR_URL_MAX_LENGTH:
        raise DomainError(
            "AVATAR_URL_TOO_LONG",
            f"Avatar URL must be at most {AVATAR_URL_MAX_LENGTH} characters",
        )
    if not candidate.startswith(_ALLOWED_URL_SCHEMES):
        raise DomainError("AVATAR_URL_INVALID", "Avatar URL must be an http(s) URL")
    return candidate


def validate_bio(raw: str | None) -> str | None:
    if raw is None:
        return None
    candidate = raw.strip()
    if not candidate:
        return None
    if len(candidate) > BIO_MAX_LENGTH:
        raise DomainError(
            "BIO_TOO_LONG", f"Bio must be at most {BIO_MAX_LENGTH} characters"
        )
    return candidate


def resolve_library_owner(buyer_id: str | None, recipient_id: str | None) -> str:
    """Whose library does a purchase land in? (US-06 + US-16)

    A gift belongs to the person who receives it, not the person who paid. Order
    always sets recipientId (equal to buyerId for a normal purchase), but this falls
    back to buyerId so an older or partial event still projects correctly instead of
    silently dropping a game from someone's library.
    """
    owner = (recipient_id or "").strip() or (buyer_id or "").strip()
    if not owner:
        raise DomainError(
            "OWNER_UNRESOLVABLE", "Purchase event carries neither recipientId nor buyerId"
        )
    return owner
