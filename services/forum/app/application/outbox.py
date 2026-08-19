"""Transactional Outbox for a MongoDB-backed service (NFR-06).

The shared kernel's outbox is SQLAlchemy/Postgres only, and this service stores its
state in MongoDB. A standalone MongoDB deployment (which is what docker-compose runs)
does not support multi-document transactions, so a separate `outbox` collection could
not be written atomically with the post update -- a crash in between would silently
lose the event, which is exactly the failure NFR-06 exists to prevent.

The fix: MongoDB guarantees atomicity for a *single document* update. So pending
events are embedded in the post document itself and pushed in the very same
`update_one` that changes the counters. State change and event enqueue therefore
commit together or not at all -- a real Transactional Outbox, not an approximation.

A publisher loop then drains them:  publish -> $pull.
Crashing between those two steps redelivers the event, which is safe because every
consumer deduplicates through shared_kernel.inbox.claim().
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone

from pymongo.database import Database

from shared_kernel.events import EventEnvelope, publish
from shared_kernel.logging import correlation_id

from app.infrastructure.mongo import OUTBOX_FIELD

log = logging.getLogger(__name__)

PRODUCER = "forum"


def make_entry(event_name: str, payload: dict) -> dict:
    """Build an outbox entry to `$push` alongside a state change."""
    return {
        "eventId": str(uuid.uuid4()),
        "eventName": event_name,
        "payload": payload,
        "correlationId": correlation_id.get(),
        "occurredAt": datetime.now(timezone.utc).isoformat(),
    }


def drain_once(database: Database, batch_size: int = 100) -> int:
    """Publish every pending entry found, then remove it. Returns how many were sent."""
    sent = 0
    cursor = database.posts.find(
        {f"{OUTBOX_FIELD}.0": {"$exists": True}},
        {OUTBOX_FIELD: 1},
    ).limit(batch_size)

    for doc in cursor:
        for entry in doc.get(OUTBOX_FIELD, []):
            try:
                publish(
                    EventEnvelope(
                        eventId=entry["eventId"],
                        eventName=entry["eventName"],
                        occurredAt=entry.get("occurredAt")
                        or datetime.now(timezone.utc).isoformat(),
                        correlationId=entry.get("correlationId", "-"),
                        producer=PRODUCER,
                        payload=entry["payload"],
                    )
                )
            except Exception:
                # Leave the entry in place; the next cycle retries it.
                log.exception("failed to publish outbox entry=%s", entry.get("eventId"))
                continue

            database.posts.update_one(
                {"_id": doc["_id"]},
                {"$pull": {OUTBOX_FIELD: {"eventId": entry["eventId"]}}},
            )
            sent += 1

    return sent


def run_publisher(database: Database, poll_seconds: float = 1.0) -> None:
    """Runs forever inside the forum worker."""
    log.info("forum outbox publisher started")
    while True:
        try:
            count = drain_once(database)
            if count:
                log.info("published %d forum outbox entries", count)
        except Exception:
            log.exception("forum outbox cycle failed")
        time.sleep(poll_seconds)
