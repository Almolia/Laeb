"""CQRS projection handlers: domain events in, read models out.

These functions are the ONLY writers of purchased_games, top_posts and game_titles.
None of them commits -- the worker owns the transaction boundary so that the inbox
`claim()` (deduplication) and the projection write land in the same transaction. That
is what makes redelivery safe: either both happen or neither does.

Consumed events (queue `q.profile`):
    user.registered           -> create the profile shell
    game.published            -> game title lookup
    order.game_purchased      -> purchased-games projection      (US-06)
    order.refund_issued       -> remove from purchased games     (US-18/US-36)
    forum.post_stats_changed  -> top-5 posts projection          (US-07)
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.domain.model import TOP_POSTS_LIMIT, post_score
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


def _parse_ts(raw: str | None) -> datetime:
    """Events carry ISO-8601 timestamps. Fall back to now() rather than failing the
    whole projection over a formatting problem."""
    if not raw:
        return _now()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return _now()
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# --- user.registered -----------------------------------------------------------

def ensure_profile(
    db: Session, user_id: str, username: str, occurred_at: str | None = None
) -> None:
    """Idempotent: a redelivered user.registered must not clobber a profile the user
    has since edited, so the username is refreshed but display_name/avatar/bio are
    left untouched."""
    stmt = (
        insert(ProfileRow)
        .values(
            user_id=user_id,
            username=username,
            display_name=username,
            created_at=_parse_ts(occurred_at),
            updated_at=_now(),
        )
        .on_conflict_do_update(
            index_elements=[ProfileRow.user_id],
            set_={"username": username, "updated_at": _now()},
        )
    )
    db.execute(stmt)


# --- game.published ------------------------------------------------------------

def upsert_game_title(
    db: Session, game_id: str, title: str, developer_id: str | None = None
) -> None:
    stmt = (
        insert(GameTitleRow)
        .values(
            game_id=game_id,
            title=title,
            developer_id=developer_id,
            updated_at=_now(),
        )
        .on_conflict_do_update(
            index_elements=[GameTitleRow.game_id],
            set_={"title": title, "developer_id": developer_id, "updated_at": _now()},
        )
    )
    db.execute(stmt)


# --- order.game_purchased (US-06) ----------------------------------------------

def add_purchased_game(
    db: Session,
    user_id: str,
    game_id: str,
    order_id: str | None,
    price_paid_minor: int | None,
    is_gift: bool,
    occurred_at: str | None = None,
) -> None:
    """The owner is the event's recipientId, never the buyerId -- a gift belongs in
    the receiver's library (US-16), not the sender's."""
    stmt = (
        insert(PurchasedGameRow)
        .values(
            user_id=user_id,
            game_id=game_id,
            order_id=order_id,
            price_paid_minor=price_paid_minor,
            is_gift=is_gift,
            purchased_at=_parse_ts(occurred_at),
        )
        .on_conflict_do_update(
            index_elements=[PurchasedGameRow.user_id, PurchasedGameRow.game_id],
            set_={
                "order_id": order_id,
                "price_paid_minor": price_paid_minor,
                "is_gift": is_gift,
            },
        )
    )
    db.execute(stmt)


def remove_purchased_game(db: Session, user_id: str, game_id: str) -> None:
    """US-18/US-36: a refunded game leaves the library."""
    db.execute(
        delete(PurchasedGameRow).where(
            PurchasedGameRow.user_id == user_id,
            PurchasedGameRow.game_id == game_id,
        )
    )


# --- forum.post_stats_changed (US-07) ------------------------------------------

def upsert_top_post(
    db: Session,
    user_id: str,
    post_id: str,
    game_id: str,
    title: str | None,
    reaction_count: int,
    comment_count: int,
) -> None:
    score = post_score(reaction_count, comment_count)
    stmt = (
        insert(TopPostRow)
        .values(
            user_id=user_id,
            post_id=post_id,
            game_id=game_id,
            title=title,
            reaction_count=reaction_count,
            comment_count=comment_count,
            score=score,
            updated_at=_now(),
        )
        .on_conflict_do_update(
            index_elements=[TopPostRow.user_id, TopPostRow.post_id],
            set_={
                "game_id": game_id,
                "title": title,
                "reaction_count": reaction_count,
                "comment_count": comment_count,
                "score": score,
                "updated_at": _now(),
            },
        )
    )
    db.execute(stmt)


def prune_to_top_posts(db: Session, user_id: str, limit: int = TOP_POSTS_LIMIT) -> None:
    """Keep only the user's best `limit` posts.

    Ordering mirrors domain.select_top_posts exactly: score DESC, then post_id ASC.
    Any drift between the two would make the widget non-deterministic.
    """
    keep = (
        select(TopPostRow.post_id)
        .where(TopPostRow.user_id == user_id)
        .order_by(TopPostRow.score.desc(), TopPostRow.post_id.asc())
        .limit(limit)
        .scalar_subquery()
    )
    db.execute(
        delete(TopPostRow).where(
            TopPostRow.user_id == user_id,
            TopPostRow.post_id.notin_(keep),
        )
    )


def remove_top_post(db: Session, user_id: str, post_id: str) -> None:
    """Used when a post is deleted in the Forum service."""
    db.execute(
        delete(TopPostRow).where(
            TopPostRow.user_id == user_id, TopPostRow.post_id == post_id
        )
    )


# --- achievement.unlocked (bonus feature) --------------------------------------

def unlock_achievement(
    db: Session,
    user_id: str,
    code: str,
    title: str | None,
    icon: str | None,
    xp: int,
    total_xp: int,
    level: int,
) -> None:
    """Idempotent: a redelivered unlock upserts rather than duplicating the badge."""
    db.execute(
        insert(AchievementRow)
        .values(user_id=user_id, code=code, title=title, icon=icon,
                xp=xp, unlocked_at=_now())
        .on_conflict_do_update(
            index_elements=[AchievementRow.user_id, AchievementRow.code],
            set_={"title": title, "icon": icon, "xp": xp},
        )
    )
    db.execute(
        insert(UserLevelRow)
        .values(user_id=user_id, total_xp=total_xp, level=level, updated_at=_now())
        .on_conflict_do_update(
            index_elements=[UserLevelRow.user_id],
            set_={"total_xp": total_xp, "level": level, "updated_at": _now()},
        )
    )
