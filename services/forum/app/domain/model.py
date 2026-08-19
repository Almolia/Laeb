"""Forum domain layer.

Pure Python: no FastAPI, no MongoDB, no I/O. Everything here is unit-testable without
Docker, matching the Clean Architecture layering in Phase 1 Report section 3.1.

Business rules that live here:
  * US-30  what a valid post is (title, body, attached media)
  * US-31  what a valid comment is
  * US-32  emoji feedback: one reaction per user per post
  * US-33  how a search term is normalised before it reaches the text index
"""

from __future__ import annotations

from dataclasses import dataclass

TITLE_MIN_LENGTH = 3
TITLE_MAX_LENGTH = 300
BODY_MIN_LENGTH = 1
BODY_MAX_LENGTH = 20_000
COMMENT_MIN_LENGTH = 1
COMMENT_MAX_LENGTH = 5_000
MAX_MEDIA_PER_POST = 10
MEDIA_URL_MAX_LENGTH = 500
EMOJI_MAX_LENGTH = 8
SEARCH_TERM_MAX_LENGTH = 200

_ALLOWED_URL_SCHEMES = ("http://", "https://")

# Reactions dict shape: {emoji: [userId, ...]}
Reactions = dict[str, list[str]]


class DomainError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# --- US-30: posts --------------------------------------------------------------

def validate_title(raw: str | None) -> str:
    candidate = (raw or "").strip()
    if len(candidate) < TITLE_MIN_LENGTH:
        raise DomainError(
            "TITLE_TOO_SHORT",
            f"Post title must be at least {TITLE_MIN_LENGTH} characters",
        )
    if len(candidate) > TITLE_MAX_LENGTH:
        raise DomainError(
            "TITLE_TOO_LONG", f"Post title must be at most {TITLE_MAX_LENGTH} characters"
        )
    return candidate


def validate_body(raw: str | None) -> str:
    candidate = (raw or "").strip()
    if len(candidate) < BODY_MIN_LENGTH:
        raise DomainError("BODY_REQUIRED", "Post body cannot be empty")
    if len(candidate) > BODY_MAX_LENGTH:
        raise DomainError(
            "BODY_TOO_LONG", f"Post body must be at most {BODY_MAX_LENGTH} characters"
        )
    return candidate


def validate_media_urls(raw: list[str] | None) -> list[str]:
    """US-30: posts may carry images, video or other media.

    The Forum stores only URLs produced by the Media service -- never bytes. Anything
    that is not an absolute http(s) URL is rejected, which also stops javascript: and
    data: payloads from being stored and later rendered.
    """
    if not raw:
        return []
    if len(raw) > MAX_MEDIA_PER_POST:
        raise DomainError(
            "TOO_MANY_MEDIA", f"At most {MAX_MEDIA_PER_POST} media items per post"
        )
    cleaned: list[str] = []
    for item in raw:
        url = (item or "").strip()
        if not url:
            continue
        if len(url) > MEDIA_URL_MAX_LENGTH:
            raise DomainError("MEDIA_URL_TOO_LONG", "Media URL is too long")
        if not url.startswith(_ALLOWED_URL_SCHEMES):
            raise DomainError("MEDIA_URL_INVALID", "Media URL must be an http(s) URL")
        cleaned.append(url)
    return cleaned


# --- US-31: comments -----------------------------------------------------------

def validate_comment_body(raw: str | None) -> str:
    candidate = (raw or "").strip()
    if len(candidate) < COMMENT_MIN_LENGTH:
        raise DomainError("COMMENT_REQUIRED", "Comment body cannot be empty")
    if len(candidate) > COMMENT_MAX_LENGTH:
        raise DomainError(
            "COMMENT_TOO_LONG",
            f"Comment must be at most {COMMENT_MAX_LENGTH} characters",
        )
    return candidate


# --- US-32: emoji feedback -----------------------------------------------------

def validate_emoji(raw: str | None) -> str:
    """Feedback is emoji, not free text.

    A full Unicode-property check would need an external table; instead we bound the
    length and reject plain ASCII alphanumerics, which keeps "LGTM" or an essay out of
    the reaction field while accepting multi-codepoint emoji such as family or
    skin-tone sequences.
    """
    candidate = (raw or "").strip()
    if not candidate:
        raise DomainError("EMOJI_REQUIRED", "An emoji is required")
    if len(candidate) > EMOJI_MAX_LENGTH:
        raise DomainError("EMOJI_INVALID", "Reaction must be a single emoji")
    if candidate.isascii() and any(c.isalnum() for c in candidate):
        raise DomainError("EMOJI_INVALID", "Reaction must be an emoji, not text")
    return candidate


def remove_reaction(reactions: Reactions | None, user_id: str) -> Reactions:
    """Drop this user's reaction from every bucket, and drop buckets left empty so the
    document does not accumulate dead keys forever."""
    result: Reactions = {}
    for emoji, users in (reactions or {}).items():
        remaining = [u for u in users if u != user_id]
        if remaining:
            result[emoji] = remaining
    return result


def apply_reaction(reactions: Reactions | None, user_id: str, emoji: str) -> Reactions:
    """US-32. One reaction per user per post: reacting again REPLACES the previous
    emoji rather than stacking, so a single user can never inflate a post's score."""
    emoji = validate_emoji(emoji)
    result = remove_reaction(reactions, user_id)
    result.setdefault(emoji, []).append(user_id)
    return result


def count_reactions(reactions: Reactions | None) -> int:
    return sum(len(users) for users in (reactions or {}).values())


def user_reaction(reactions: Reactions | None, user_id: str) -> str | None:
    for emoji, users in (reactions or {}).items():
        if user_id in users:
            return emoji
    return None


# --- US-33: search -------------------------------------------------------------

def normalize_search_term(raw: str | None) -> str | None:
    """Returns None when the caller did not really search, so the adapter can fall
    back to a plain chronological listing instead of running an empty text query."""
    candidate = (raw or "").strip()
    if not candidate:
        return None
    if len(candidate) > SEARCH_TERM_MAX_LENGTH:
        raise DomainError("SEARCH_TERM_TOO_LONG", "Search term is too long")
    return candidate


def clamp_pagination(limit: int | None, offset: int | None) -> tuple[int, int]:
    """Bounds paging so a single request cannot ask for the whole collection."""
    safe_limit = 20 if limit is None else int(limit)
    safe_offset = 0 if offset is None else int(offset)
    safe_limit = max(1, min(safe_limit, 100))
    safe_offset = max(0, safe_offset)
    return safe_limit, safe_offset


# --- authorisation -------------------------------------------------------------

@dataclass(frozen=True)
class Actor:
    user_id: str
    roles: tuple[str, ...] = ()

    @property
    def is_admin(self) -> bool:
        return "ADMIN" in self.roles


def assert_can_modify(actor: Actor, author_id: str) -> None:
    """Only the author edits their own content; ADMIN may moderate anything."""
    if actor.user_id != author_id and not actor.is_admin:
        raise DomainError("NOT_CONTENT_OWNER", "Only the author can modify this", 403)
