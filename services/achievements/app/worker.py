"""Achievements worker: the whole business of this service.

Consumes the widest possible slice of the event stream, folds each event into
counters, and awards whatever those counters have earned. Runs the outbox publisher
alongside, because unlocking a badge publishes `achievement.unlocked`.
"""

import logging
import threading
import time

from shared_kernel.config import settings
from shared_kernel.db import Base, engine, session_factory
from shared_kernel.events import EventEnvelope, consume
from shared_kernel.inbox import claim
from shared_kernel.logging import setup_logging
from shared_kernel.outbox import run_publisher

from app.application import service as svc
from app.infrastructure import models  # noqa: F401

setup_logging("achievements-worker", settings.log_level)
log = logging.getLogger(__name__)

QUEUE = "q.achievements"
ROUTING_KEYS = [
    "order.game_purchased",
    "order.gift_sent",
    "order.refund_issued",
    "trade.settled",
    "item.granted",
    "wallet.topped_up",
    "game.published",
    "forum.post_stats_changed",
    "forum.post_deleted",
]


def handle(env: EventEnvelope) -> None:
    with session_factory()() as db:
        # claim() and the counter update share one transaction, so a redelivered
        # event can never double-count and therefore never double-award XP.
        if not claim(db, env.eventId):
            log.info("skipping already-processed event=%s %s", env.eventId, env.eventName)
            return
        unlocked = svc.handle_event(db, env.eventName, env.payload or {})
        db.commit()
        if unlocked:
            log.info("event=%s unlocked=%s", env.eventName, unlocked)


def _consume_loop() -> None:
    while True:
        try:
            consume(queue=QUEUE, routing_keys=ROUTING_KEYS, handler=handle)
        except Exception:
            log.exception("achievements consumer crashed; reconnecting in 5s")
            time.sleep(5)


def _wait_for_database(attempts: int = 30, delay: float = 2.0) -> None:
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
    log.info("achievements worker starting; queue=%s keys=%s", QUEUE, ROUTING_KEYS)
    threading.Thread(target=_consume_loop, name="achievements-consumer", daemon=True).start()
    run_publisher()
