"""MongoDB access for the Notification service (database `notification`).

Collections
    notifications     one document per delivered notification
    users             ids seen via user.registered, used to fan out broadcasts
    processed_events  inbox deduplication (_id = eventId)
"""

from __future__ import annotations

import logging
import os

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database

log = logging.getLogger(__name__)

_client: MongoClient | None = None


def client() -> MongoClient:
    global _client
    if _client is None:
        _client = MongoClient(
            os.getenv("MONGO_URL", "mongodb://mongo:27017"),
            serverSelectionTimeoutMS=5000,
        )
    return _client


def db() -> Database:
    return client()[os.getenv("MONGO_DB", "notification")]


def ensure_indexes() -> None:
    database = db()
    database.notifications.create_index(
        [("userId", ASCENDING), ("createdAt", DESCENDING)], name="ix_notif_user"
    )
    database.notifications.create_index(
        [("userId", ASCENDING), ("read", ASCENDING)], name="ix_notif_unread"
    )
    log.info("notification indexes ensured")


def ping() -> None:
    client().admin.command("ping")


def close() -> None:
    global _client
    if _client is not None:
        _client.close()
        _client = None
