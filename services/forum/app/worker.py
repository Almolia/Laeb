"""Forum worker: outbox publisher + `game.published` consumer.

Two jobs, one process:
  * publish pending `forum.post_stats_changed` / `forum.post_deleted` entries that
    were enqueued atomically with the post update (see application/outbox.py)
  * consume `game.published` so every published game gets a forum page (US-29)
"""

import logging
import threading
import time
from datetime import datetime, timezone

from shared_kernel.config import settings
from shared_kernel.events import EventEnvelope, consume
from shared_kernel.logging import setup_logging

from app.application import outbox
from app.application import service as svc
from app.infrastructure import mongo

setup_logging("forum-worker", settings.log_level)
log = logging.getLogger(__name__)

QUEUE = "q.forum"
ROUTING_KEYS = ["game.published"]


def _already_processed(database, event_id: str) -> bool:
    """Has this event already been applied? (inbox dedup, NFR-06)"""
    return database.processed_events.find_one({"_id": event_id}) is not None


def _mark_processed(database, event_id: str) -> None:
    """Record the event as applied.

    Deliberately called AFTER the side effect, not before. Standalone MongoDB has no
    cross-collection transactions, so the two writes cannot be atomic; the ordering
    therefore decides which way a crash between them fails. Marking first would give
    at-most-once -- a crash would permanently lose the board creation. Marking last
    gives at-least-once, and since every handler here is an idempotent upsert, a
    replay is harmless. Losing an effect is unrecoverable; repeating one is not.
    """
    from pymongo.errors import DuplicateKeyError

    try:
        database.processed_events.insert_one(
            {"_id": event_id, "processedAt": datetime.now(timezone.utc)}
        )
    except DuplicateKeyError:
        pass


def handle(env: EventEnvelope) -> None:
    database = mongo.db()
    payload = env.payload or {}

    if _already_processed(database, env.eventId):
        log.info("skipping already-processed event=%s %s", env.eventId, env.eventName)
        return

    if env.eventName == "game.published":
        svc.ensure_board(
            database,
            game_id=payload["gameId"],
            title=payload.get("title") or payload["gameId"],
            developer_id=payload.get("developerId"),
        )
        log.info("created forum board for game=%s", payload.get("gameId"))

    _mark_processed(database, env.eventId)


def _consume_loop() -> None:
    while True:
        try:
            consume(queue=QUEUE, routing_keys=ROUTING_KEYS, handler=handle)
        except Exception:
            log.exception("forum consumer crashed; reconnecting in 5s")
            time.sleep(5)


def _wait_for_mongo(attempts: int = 30, delay: float = 2.0) -> None:
    for attempt in range(1, attempts + 1):
        try:
            mongo.ping()
            mongo.ensure_indexes()
            return
        except Exception:
            log.warning("mongo not ready (attempt %d/%d)", attempt, attempts)
            time.sleep(delay)
    raise RuntimeError("mongo never became available")


if __name__ == "__main__":
    _wait_for_mongo()
    log.info("forum worker starting; queue=%s keys=%s", QUEUE, ROUTING_KEYS)
    threading.Thread(target=_consume_loop, name="forum-consumer", daemon=True).start()
    outbox.run_publisher(mongo.db())
