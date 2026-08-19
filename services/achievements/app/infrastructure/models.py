"""SQLAlchemy models for the Achievements service (Postgres database `achievements`).

Every table here is a projection of the event stream. This service owns no
authoritative data and nothing calls it to write -- it exists purely downstream.
"""

from datetime import datetime, timezone

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from shared_kernel.db import Base
from shared_kernel.inbox import ProcessedEvent  # noqa: F401
from shared_kernel.outbox import OutboxMessage  # noqa: F401


def _now() -> datetime:
    return datetime.now(timezone.utc)


class UserCounterRow(Base):
    """Incrementing counters (games owned, gifts sent, ...).

    Safe to `+=` because the worker guards every event with inbox.claim(), so an
    event is applied exactly once.
    """

    __tablename__ = "user_counters"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    counter: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=text("now()")
    )


class UserPostRow(Base):
    """Forum posts by author, with their current reaction count.

    Deliberately NOT a counter: `forum.post_stats_changed` fires repeatedly for the
    same post, so incrementing would over-count. Storing one row per post makes
    "posts authored" and "best post" exact and idempotent under redelivery.
    """

    __tablename__ = "user_posts"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    post_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    reaction_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=text("now()")
    )


class UserAchievementRow(Base):
    __tablename__ = "user_achievements"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    xp: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unlocked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=text("now()")
    )


class UserXpRow(Base):
    __tablename__ = "user_xp"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    total_xp: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    level: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=text("now()")
    )

    __table_args__ = (Index("ix_user_xp_leaderboard", total_xp.desc()),)
