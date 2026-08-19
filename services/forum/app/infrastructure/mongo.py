"""MongoDB access for the Forum service (database `forum`).

Collections
    boards           one per game, auto-created from `game.published`   (US-29)
    posts            post + embedded reactions, counters and outbox     (US-30/32)
    comments         one document per comment                           (US-31)
    processed_events inbox deduplication for the worker                 (NFR-06)
"""

from __future__ import annotations

import logging
import os

from pymongo import ASCENDING, DESCENDING, MongoClient, TEXT
from pymongo.database import Database

log = logging.getLogger(__name__)

_client: MongoClient | None = None

# Pending outbox entries are embedded in the post document; see application/outbox.py
OUTBOX_FIELD = "_outbox"


def _mongo_url() -> str:
    return os.getenv("MONGO_URL", "mongodb://mongo:27017")


def _database_name() -> str:
    return os.getenv("MONGO_DB", "forum")


def client() -> MongoClient:
    global _client
    if _client is None:
        _client = MongoClient(_mongo_url(), serverSelectionTimeoutMS=5000)
    return _client


def db() -> Database:
    return client()[_database_name()]


def ensure_indexes() -> None:
    """Created on startup rather than by hand so a fresh volume is always correct."""
    database = db()

    # US-33: full-text search within one game's forum.
    database.posts.create_index(
        [("title", TEXT), ("body", TEXT)], name="ix_posts_text"
    )
    database.posts.create_index(
        [("gameId", ASCENDING), ("createdAt", DESCENDING)], name="ix_posts_game_created"
    )
    database.posts.create_index([("authorId", ASCENDING)], name="ix_posts_author")
    # Lets the outbox publisher find documents with pending events cheaply.
    database.posts.create_index(
        [(f"{OUTBOX_FIELD}.eventId", ASCENDING)],
        name="ix_posts_outbox",
        sparse=True,
    )
    database.comments.create_index(
        [("postId", ASCENDING), ("createdAt", ASCENDING)], name="ix_comments_post"
    )
    log.info("forum indexes ensured on database=%s", _database_name())


def ping() -> None:
    """Readiness probe hook. Raises when MongoDB is unreachable."""
    client().admin.command("ping")


def close() -> None:
    global _client
    if _client is not None:
        _client.close()
        _client = None
