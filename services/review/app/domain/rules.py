def validate_review_content(verdict: str, text: str):
    if verdict not in ["LIKE", "DISLIKE"]:
        raise ValueError("Verdict must be LIKE or DISLIKE")
    if not text or len(text.strip()) < 10:
        raise ValueError("Explanatory text is mandatory and must be at least 10 characters")

# --- US-22: emoji reactions on reviews ------------------------------------------

EMOJI_MAX_LENGTH = 8


def validate_emoji(raw: str | None) -> str:
    """Reactions are emoji, not free text.

    Bounded length plus a rejection of ASCII alphanumerics keeps essays out of the
    reaction field while accepting multi-codepoint emoji (skin tones, sequences).
    """
    candidate = (raw or "").strip()
    if not candidate:
        raise ValueError("An emoji is required")
    if len(candidate) > EMOJI_MAX_LENGTH:
        raise ValueError("Reaction must be a single emoji")
    if candidate.isascii() and any(c.isalnum() for c in candidate):
        raise ValueError("Reaction must be an emoji, not text")
    return candidate


def remove_reaction(reactions: dict | None, user_id: str) -> dict:
    """Drop this user's reaction from every bucket, discarding buckets left empty.

    The previous implementation hard-coded three emoji when clearing, so reacting
    with any fourth emoji stacked instead of replacing.
    """
    result: dict[str, list[str]] = {}
    for emoji, users in (reactions or {}).items():
        remaining = [u for u in users if u != user_id]
        if remaining:
            result[emoji] = remaining
    return result


def apply_reaction(reactions: dict | None, user_id: str, emoji: str) -> dict:
    """US-22. One reaction per user per review: reacting again REPLACES the previous
    emoji so a single user cannot inflate a review's score."""
    emoji = validate_emoji(emoji)
    result = remove_reaction(reactions, user_id)
    result.setdefault(emoji, []).append(user_id)
    return result


def count_reactions(reactions: dict | None) -> int:
    return sum(len(users) for users in (reactions or {}).values())


def user_reaction(reactions: dict | None, user_id: str | None) -> str | None:
    if not user_id:
        return None
    for emoji, users in (reactions or {}).items():
        if user_id in users:
            return emoji
    return None
