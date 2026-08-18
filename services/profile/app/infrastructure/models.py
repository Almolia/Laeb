"""SQLAlchemy models for the Profile service (Postgres database `profile`).

Two of these tables are CQRS read models (projections). They are written ONLY by the
event handlers in app/application/projections.py and are never written by an HTTP
request. That separation is the whole reason this service can render a profile page
without making a single synchronous call to Order, Catalog or Forum
(Phase 1 Report sections 3.2 and 5.1).
"""

from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from shared_kernel.db import Base
from shared_kernel.inbox import ProcessedEvent  # noqa: F401  (creates processed_events)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ProfileRow(Base):
    """Write model: the user's own editable profile (US-05)."""

    __tablename__ = "profiles"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(50), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    bio: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=text("now()")
    )


class PurchasedGameRow(Base):
    """PROJECTION (US-06) built from `order.game_purchased` / `order.refund_issued`.

    Keyed by (user_id, game_id) so a redelivered event upserts instead of duplicating.
    """

    __tablename__ = "purchased_games"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    game_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    order_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    price_paid_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_gift: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    purchased_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=text("now()")
    )


class TopPostRow(Base):
    """PROJECTION (US-07) built from `forum.post_stats_changed`.

    Pruned to the best TOP_POSTS_LIMIT rows per user on every update, so the table
    stays tiny and the read is a single indexed scan.
    """

    __tablename__ = "top_posts"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    post_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    game_id: Mapped[str] = mapped_column(String(36), nullable=False)
    title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    reaction_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    comment_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    score: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=text("now()")
    )

    __table_args__ = (
        Index("ix_top_posts_user_score", "user_id", score.desc()),
    )


class GameTitleRow(Base):
    """PROJECTION: a local game-id -> title lookup, fed by `game.published`.

    Why this exists: `order.game_purchased` carries gameId but NOT the game title
    (verified against the Order service implementation on main). Without a local
    lookup the profile page would have to call Catalog synchronously on every read,
    which is exactly the coupling the architecture rejects. Keeping a tiny local copy
    of published-game titles preserves the "reads touch only my own database" rule.

    A purchase whose title has not arrived yet simply renders with a null title and
    self-heals on the next `game.published` -- acceptable eventual consistency,
    consistent with Phase 1 Report section 5.3.
    """

    __tablename__ = "game_titles"

    game_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    developer_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=text("now()")
    )


class AchievementRow(Base):
    """PROJECTION fed by `achievement.unlocked` from the Achievements service.

    Keeps the profile page a single-database read even though badges are owned by a
    different service -- the same rule that governs purchased_games and top_posts.
    """

    __tablename__ = "user_achievements"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    title: Mapped[str | None] = mapped_column(String(100), nullable=True)
    icon: Mapped[str | None] = mapped_column(String(16), nullable=True)
    xp: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unlocked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=text("now()")
    )


class UserLevelRow(Base):
    """PROJECTION: current level and XP, last value wins."""

    __tablename__ = "user_levels"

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
