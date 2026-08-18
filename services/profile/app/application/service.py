"""Profile use cases.

The read path is the architectural centrepiece of this service: `get_profile`
assembles purchased games (owned by Order), top forum posts (owned by Forum) and
online status, and does it with THREE local queries and ONE Redis lookup -- zero
synchronous calls to any other microservice.

If you ever find yourself adding an httpx call to this module, stop: that is the
runtime coupling the architecture explicitly rejects (Phase 1 Report 3.2 / 5.1).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.model import (
    TOP_POSTS_LIMIT,
    DomainError,
    RankedPost,
    normalize_display_name,
    select_top_posts,
    validate_avatar_url,
    validate_bio,
)
from app.infrastructure import presence
from app.infrastructure.models import (
    AchievementRow,
    GameTitleRow,
    ProfileRow,
    PurchasedGameRow,
    TopPostRow,
    UserLevelRow,
)

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_or_create_profile(db: Session, user_id: str, username: str) -> ProfileRow:
    """Lazy creation.

    `user.registered` normally creates the row, but a user who registered before this
    service was deployed -- or whose event was lost -- must still be able to edit
    their profile. The JWT already carries an authenticated user_id and username, so
    we can heal the gap without asking Identity anything.
    """
    row = db.get(ProfileRow, user_id)
    if row is None:
        row = ProfileRow(
            user_id=user_id,
            username=username,
            display_name=username,
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(row)
        db.flush()
        log.info("lazily created profile for user=%s", user_id)
    return row


def update_profile(
    db: Session,
    user_id: str,
    username: str,
    display_name: str | None,
    avatar_url: str | None,
    bio: str | None,
) -> ProfileRow:
    """US-05: a user edits their own name and picture."""
    row = get_or_create_profile(db, user_id, username)
    row.display_name = normalize_display_name(display_name, row.username or username)
    row.avatar_url = validate_avatar_url(avatar_url)
    row.bio = validate_bio(bio)
    row.updated_at = _now()
    db.flush()
    return row


def get_profile(db: Session, user_id: str) -> dict:
    """US-05, US-06, US-07, US-08 -- the whole profile page in one response."""
    row = db.get(ProfileRow, user_id)
    if row is None:
        raise DomainError("PROFILE_NOT_FOUND", "No profile for this user", 404)

    return {
        "userId": row.user_id,
        "username": row.username,
        "displayName": row.display_name or row.username,
        "avatarUrl": row.avatar_url,
        "bio": row.bio,
        "online": presence.is_online(row.user_id),
        "purchasedGames": list_purchased_games(db, user_id),
        "topPosts": list_top_posts(db, user_id),
        "achievements": get_achievements(db, user_id),
        "createdAt": row.created_at.isoformat() if row.created_at else None,
    }


def list_purchased_games(db: Session, user_id: str) -> list[dict]:
    """US-06. Titles come from the local game_titles projection, so this stays a
    single local join instead of a fan-out to Catalog."""
    rows = db.execute(
        select(PurchasedGameRow, GameTitleRow.title)
        .outerjoin(GameTitleRow, GameTitleRow.game_id == PurchasedGameRow.game_id)
        .where(PurchasedGameRow.user_id == user_id)
        .order_by(PurchasedGameRow.purchased_at.desc())
    ).all()

    return [
        {
            "gameId": purchase.game_id,
            "title": title,
            "pricePaidMinor": purchase.price_paid_minor,
            "isGift": purchase.is_gift,
            "purchasedAt": purchase.purchased_at.isoformat()
            if purchase.purchased_at
            else None,
        }
        for purchase, title in rows
    ]


def list_top_posts(db: Session, user_id: str, limit: int = TOP_POSTS_LIMIT) -> list[dict]:
    """US-07: the 5 best posts across ALL forums.

    The projection is already pruned to `limit` rows on write, but the ranking is
    re-applied here through the same domain function so the API can never disagree
    with the projection about ordering.
    """
    rows = db.execute(
        select(TopPostRow).where(TopPostRow.user_id == user_id)
    ).scalars().all()

    ranked = select_top_posts(
        [
            RankedPost(
                post_id=r.post_id,
                game_id=r.game_id,
                title=r.title or "",
                reaction_count=r.reaction_count,
                comment_count=r.comment_count,
            )
            for r in rows
        ],
        limit=limit,
    )

    return [
        {
            "postId": p.post_id,
            "gameId": p.game_id,
            "title": p.title,
            "reactionCount": p.reaction_count,
            "commentCount": p.comment_count,
            "score": p.score,
        }
        for p in ranked
    ]


# --- presence (US-08) ----------------------------------------------------------

def record_heartbeat(user_id: str) -> dict:
    recorded = presence.heartbeat(user_id)
    return {"ok": recorded, "ttlSeconds": presence.PRESENCE_TTL_SECONDS}


def get_presence(user_id: str) -> dict:
    return {"userId": user_id, "online": presence.is_online(user_id)}


def get_bulk_presence(user_ids: list[str]) -> dict[str, bool]:
    return presence.bulk_online(user_ids)


def get_achievements(db: Session, user_id: str, recent: int = 5) -> dict:
    """Bonus feature, read from this service's own projection -- no call to the
    Achievements service, exactly like purchases and top posts."""
    level_row = db.get(UserLevelRow, user_id)
    rows = db.execute(
        select(AchievementRow)
        .where(AchievementRow.user_id == user_id)
        .order_by(AchievementRow.unlocked_at.desc())
    ).scalars().all()

    return {
        "level": level_row.level if level_row else 1,
        "totalXp": level_row.total_xp if level_row else 0,
        "unlockedCount": len(rows),
        "recent": [
            {
                "code": r.code,
                "title": r.title,
                "icon": r.icon,
                "xp": r.xp,
                "unlockedAt": r.unlocked_at.isoformat() if r.unlocked_at else None,
            }
            for r in rows[:recent]
        ],
    }
