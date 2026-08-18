"""Profile worker: the CQRS projection builder.

Consumes domain events from queue `q.profile` and materialises the read models that
the API serves. This process is the only writer of purchased_games, top_posts and
game_titles.

Idempotency (NFR-06): every handler starts with shared_kernel.inbox.claim(), and the
claim plus the projection write share one transaction. A redelivered message is
therefore either fully applied once or skipped -- never applied twice.
"""

import logging
import time

from shared_kernel.config import settings
from shared_kernel.db import Base, engine, session_factory
from shared_kernel.events import EventEnvelope, consume
from shared_kernel.inbox import claim
from shared_kernel.logging import setup_logging

from app.application import projections
from app.domain.model import resolve_library_owner
from app.infrastructure import models  # noqa: F401

setup_logging("profile-worker", settings.log_level)
log = logging.getLogger(__name__)

QUEUE = "q.profile"
ROUTING_KEYS = [
    "user.registered",
    "game.published",
    "order.game_purchased",
    "order.refund_issued",
    "forum.post_stats_changed",
    "forum.post_deleted",
    "achievement.unlocked",
]


def handle(env: EventEnvelope) -> None:
    payload = env.payload or {}

    with session_factory()() as db:
        # Deduplicate first; claim() and the projection write commit together.
        if not claim(db, env.eventId):
            log.info("skipping already-processed event=%s %s", env.eventId, env.eventName)
            return

        if env.eventName == "user.registered":
            projections.ensure_profile(
                db,
                user_id=payload["userId"],
                username=payload.get("username") or payload["userId"],
                occurred_at=env.occurredAt,
            )

        elif env.eventName == "game.published":
            projections.upsert_game_title(
                db,
                game_id=payload["gameId"],
                title=payload.get("title") or "",
                developer_id=payload.get("developerId"),
            )

        elif env.eventName == "order.game_purchased":
            # recipientId, NOT buyerId: a gift belongs to the receiver (US-16).
            owner = resolve_library_owner(
                payload.get("buyerId"), payload.get("recipientId")
            )
            projections.add_purchased_game(
                db,
                user_id=owner,
                game_id=payload["gameId"],
                order_id=payload.get("orderId"),
                price_paid_minor=payload.get("pricePaidMinor"),
                is_gift=bool(payload.get("isGift", False)),
                occurred_at=env.occurredAt,
            )

        elif env.eventName == "order.refund_issued":
            projections.remove_purchased_game(
                db, user_id=payload["userId"], game_id=payload["gameId"]
            )

        elif env.eventName == "forum.post_stats_changed":
            author = payload["authorId"]
            projections.upsert_top_post(
                db,
                user_id=author,
                post_id=payload["postId"],
                game_id=payload["gameId"],
                title=payload.get("title"),
                reaction_count=int(payload.get("reactionCount", 0)),
                comment_count=int(payload.get("commentCount", 0)),
            )
            projections.prune_to_top_posts(db, author)

        elif env.eventName == "forum.post_deleted":
            # Without this a deleted post would linger in the author's top-5 widget
            # forever, since nothing else ever revisits that row.
            projections.remove_top_post(
                db, user_id=payload["authorId"], post_id=payload["postId"]
            )

        elif env.eventName == "achievement.unlocked":
            projections.unlock_achievement(
                db,
                user_id=payload["userId"],
                code=payload["code"],
                title=payload.get("title"),
                icon=payload.get("icon"),
                xp=int(payload.get("xp", 0)),
                total_xp=int(payload.get("totalXp", 0)),
                level=int(payload.get("level", 1)),
            )

        db.commit()
        log.info("projected event=%s %s", env.eventName, env.eventId)


def _wait_for_database(attempts: int = 30, delay: float = 2.0) -> None:
    """The API container normally wins the race to create_all(); the worker just
    needs the tables to exist before it starts consuming."""
    for attempt in range(1, attempts + 1):
        try:
            Base.metadata.create_all(bind=engine())
            return
        except Exception:
            log.warning("database not ready (attempt %d/%d)", attempt, attempts)
            time.sleep(delay)
    raise RuntimeError("database never became available")


if __name__ == "__main__":
    _wait_for_database()
    log.info("profile worker starting; queue=%s keys=%s", QUEUE, ROUTING_KEYS)
    while True:
        try:
            consume(queue=QUEUE, routing_keys=ROUTING_KEYS, handler=handle)
        except Exception:
            # Broker restarts and transient network faults must not kill the worker;
            # RabbitMQ redelivers anything unacked and claim() keeps that safe.
            log.exception("consumer loop crashed; reconnecting in 5s")
            time.sleep(5)
