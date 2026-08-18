"""Notification worker: the entire business of this service.

Subscribes to the widest set of routing keys in the platform and turns each event
into stored notifications. Adding a new notification type means adding a routing key
here and a branch in the domain -- no other service changes.
"""

import logging
import time
from datetime import datetime, timezone

from pymongo.errors import DuplicateKeyError

from shared_kernel.config import settings
from shared_kernel.events import EventEnvelope, consume
from shared_kernel.logging import setup_logging

from app.application import service as svc
from app.infrastructure import mongo

setup_logging("notification-worker", settings.log_level)
log = logging.getLogger(__name__)

QUEUE = "q.notification"
ROUTING_KEYS = [
    "user.registered",        # builds the audience for broadcasts
    "user.role_granted",
    "game.published",
    "order.game_purchased",
    "order.gift_sent",
    "order.refund_issued",
    "wallet.topped_up",
    "item.granted",
    "trade.settled",
    "festival.started",
]


def _already_processed(database, event_id: str) -> bool:
    return database.processed_events.find_one({"_id": event_id}) is not None


def _mark_processed(database, event_id: str) -> None:
    """Recorded AFTER delivery, for the same reason as the forum worker: standalone
    MongoDB cannot make the two writes atomic, and duplicating a notification is far
    less harmful than silently never sending one."""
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

    if env.eventName == "user.registered":
        svc.remember_user(database, payload["userId"], payload.get("username"))

    delivered = svc.deliver(database, env.eventName, payload)
    _mark_processed(database, env.eventId)

    if delivered:
        log.info("delivered %d notification(s) for %s", delivered, env.eventName)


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
    log.info("notification worker starting; queue=%s keys=%s", QUEUE, ROUTING_KEYS)
    while True:
        try:
            consume(queue=QUEUE, routing_keys=ROUTING_KEYS, handler=handle)
        except Exception:
            log.exception("notification consumer crashed; reconnecting in 5s")
            time.sleep(5)
