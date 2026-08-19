"""Achievements use cases: fold events into counters, then award what they earn."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from shared_kernel.outbox import enqueue

from app.domain.model import (
    BY_CODE,
    DEFINITIONS,
    MAX_POST_REACTIONS,
    POSTS_AUTHORED,
    CounterDelta,
    clamp_counter,
    counter_deltas,
    evaluate,
    level_for_xp,
    xp_to_next_level,
)
from app.infrastructure.models import (
    UserAchievementRow,
    UserCounterRow,
    UserPostRow,
    UserXpRow,
)

log = logging.getLogger(__name__)
PRODUCER = "achievements"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def apply_delta(db: Session, delta: CounterDelta) -> None:
    row = db.get(UserCounterRow, (delta.user_id, delta.counter))
    if row is None:
        db.add(UserCounterRow(
            user_id=delta.user_id, counter=delta.counter,
            value=clamp_counter(delta.delta), updated_at=_now(),
        ))
    else:
        row.value = clamp_counter(row.value + delta.delta)
        row.updated_at = _now()
    db.flush()


def record_post(db: Session, user_id: str, post_id: str, reaction_count: int) -> None:
    """Upsert, not increment -- post stats change many times for the same post."""
    db.execute(
        insert(UserPostRow)
        .values(user_id=user_id, post_id=post_id,
                reaction_count=reaction_count, updated_at=_now())
        .on_conflict_do_update(
            index_elements=[UserPostRow.user_id, UserPostRow.post_id],
            set_={"reaction_count": reaction_count, "updated_at": _now()},
        )
    )


def forget_post(db: Session, user_id: str, post_id: str) -> None:
    row = db.get(UserPostRow, (user_id, post_id))
    if row is not None:
        db.delete(row)
        db.flush()


def stats_for(db: Session, user_id: str) -> dict[str, int]:
    """Counters plus the two values derived from the posts table."""
    stats = {
        row.counter: row.value
        for row in db.execute(
            select(UserCounterRow).where(UserCounterRow.user_id == user_id)
        ).scalars()
    }
    posts, best = db.execute(
        select(func.count(UserPostRow.post_id), func.coalesce(func.max(UserPostRow.reaction_count), 0))
        .where(UserPostRow.user_id == user_id)
    ).one()
    stats[POSTS_AUTHORED] = int(posts or 0)
    stats[MAX_POST_REACTIONS] = int(best or 0)
    return stats


def award_new_achievements(db: Session, user_id: str) -> list[str]:
    """Re-evaluate a user and unlock anything newly earned. Idempotent by design:
    evaluate() never returns a badge already held, so XP cannot be granted twice."""
    held = {
        row.code
        for row in db.execute(
            select(UserAchievementRow).where(UserAchievementRow.user_id == user_id)
        ).scalars()
    }
    newly = evaluate(stats_for(db, user_id), held)
    if not newly:
        return []

    xp_row = db.get(UserXpRow, user_id)
    if xp_row is None:
        xp_row = UserXpRow(user_id=user_id, total_xp=0, level=1)
        db.add(xp_row)
        db.flush()

    unlocked: list[str] = []
    for definition in newly:
        db.add(UserAchievementRow(
            user_id=user_id, code=definition.code, xp=definition.xp, unlocked_at=_now(),
        ))
        xp_row.total_xp += definition.xp
        unlocked.append(definition.code)

    xp_row.level = level_for_xp(xp_row.total_xp)
    xp_row.updated_at = _now()
    db.flush()

    for definition in newly:
        # Published through the transactional outbox in the same transaction as the
        # unlock, so the Profile projection can never disagree with this database.
        enqueue(db, "achievement.unlocked", {
            "userId": user_id,
            "code": definition.code,
            "title": definition.title,
            "icon": definition.icon,
            "xp": definition.xp,
            "totalXp": xp_row.total_xp,
            "level": xp_row.level,
        }, producer=PRODUCER)

    log.info("unlocked %s for user=%s", unlocked, user_id)
    return unlocked


def handle_event(db: Session, event_name: str, payload: dict) -> list[str]:
    """Fold one domain event in, then award whatever it earned."""
    touched: set[str] = set()

    for delta in counter_deltas(event_name, payload):
        apply_delta(db, delta)
        touched.add(delta.user_id)

    if event_name == "forum.post_stats_changed":
        author = payload.get("authorId")
        if author:
            record_post(db, author, payload["postId"],
                        int(payload.get("reactionCount") or 0))
            touched.add(author)

    elif event_name == "forum.post_deleted":
        author = payload.get("authorId")
        if author:
            forget_post(db, author, payload["postId"])
            touched.add(author)

    unlocked: list[str] = []
    for user_id in touched:
        unlocked.extend(award_new_achievements(db, user_id))
    return unlocked


# --- read side -----------------------------------------------------------------

def get_user_achievements(db: Session, user_id: str) -> dict:
    held = {
        row.code: row
        for row in db.execute(
            select(UserAchievementRow).where(UserAchievementRow.user_id == user_id)
        ).scalars()
    }
    stats = stats_for(db, user_id)
    xp_row = db.get(UserXpRow, user_id)
    total_xp = xp_row.total_xp if xp_row else 0

    unlocked, locked = [], []
    for definition in DEFINITIONS:
        current, target = definition.progress(stats)
        entry = {
            "code": definition.code,
            "title": definition.title,
            "description": definition.description,
            "icon": definition.icon,
            "xp": definition.xp,
            "progress": current,
            "target": target,
        }
        if definition.code in held:
            entry["unlockedAt"] = held[definition.code].unlocked_at.isoformat()
            unlocked.append(entry)
        else:
            locked.append(entry)

    return {
        "userId": user_id,
        "level": level_for_xp(total_xp),
        "totalXp": total_xp,
        "xpToNextLevel": xp_to_next_level(total_xp),
        "unlockedCount": len(unlocked),
        "totalCount": len(DEFINITIONS),
        "unlocked": sorted(unlocked, key=lambda e: e["unlockedAt"], reverse=True),
        "locked": locked,
    }


def definitions() -> list[dict]:
    return [
        {"code": d.code, "title": d.title, "description": d.description,
         "icon": d.icon, "xp": d.xp, "counter": d.counter, "threshold": d.threshold}
        for d in DEFINITIONS
    ]


def leaderboard(db: Session, limit: int = 10) -> list[dict]:
    limit = max(1, min(int(limit), 100))
    rows = db.execute(
        select(UserXpRow).order_by(UserXpRow.total_xp.desc(), UserXpRow.user_id).limit(limit)
    ).scalars().all()
    return [
        {"rank": i, "userId": r.user_id, "totalXp": r.total_xp, "level": r.level}
        for i, r in enumerate(rows, start=1)
    ]
