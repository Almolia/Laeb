"""Notification use cases: persist what the domain decided, and read it back."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from pymongo.database import Database

from app.domain.model import BROADCAST, DomainError, Notification, build, is_broadcast

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else value


def remember_user(db: Database, user_id: str, username: str | None = None) -> None:
    """Broadcasts need an audience. This is the only reason the service tracks users,
    and it stores nothing beyond an id and a display name."""
    db.users.update_one(
        {"_id": user_id},
        {"$set": {"username": username}, "$setOnInsert": {"seenAt": _now()}},
        upsert=True,
    )


def _insert(db: Database, notification: Notification) -> None:
    db.notifications.insert_one({
        "_id": str(uuid.uuid4()),
        "userId": notification.user_id,
        "type": notification.type,
        "title": notification.title,
        "body": notification.body,
        "data": notification.data,
        "read": False,
        "createdAt": _now(),
    })


def deliver(db: Database, event_name: str, payload: dict) -> int:
    """Translate one domain event into stored notifications. Returns how many."""
    delivered = 0
    for notification in build(event_name, payload):
        if is_broadcast(notification):
            # Fan out to every user we have seen. Bounded by the user base, and the
            # only place this service writes more than a couple of documents at once.
            for row in db.users.find({}, {"_id": 1}):
                _insert(db, Notification(
                    user_id=row["_id"], type=notification.type,
                    title=notification.title, body=notification.body,
                    data=notification.data,
                ))
                delivered += 1
        else:
            _insert(db, notification)
            delivered += 1
    return delivered


def list_for_user(
    db: Database, user_id: str, unread_only: bool = False,
    limit: int = 50, offset: int = 0,
) -> dict:
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    query: dict = {"userId": user_id}
    if unread_only:
        query["read"] = False

    cursor = (
        db.notifications.find(query)
        .sort("createdAt", -1)
        .skip(offset)
        .limit(limit)
    )
    return {
        "items": [
            {
                "notificationId": n["_id"],
                "type": n["type"],
                "title": n["title"],
                "body": n["body"],
                "data": n.get("data", {}),
                "read": n.get("read", False),
                "createdAt": _iso(n.get("createdAt")),
            }
            for n in cursor
        ],
        "total": db.notifications.count_documents(query),
        "unread": db.notifications.count_documents({"userId": user_id, "read": False}),
        "limit": limit,
        "offset": offset,
    }


def mark_read(db: Database, user_id: str, notification_id: str) -> dict:
    result = db.notifications.update_one(
        {"_id": notification_id, "userId": user_id},   # ownership enforced in the filter
        {"$set": {"read": True, "readAt": _now()}},
    )
    if result.matched_count == 0:
        raise DomainError("NOTIFICATION_NOT_FOUND", "No such notification", 404)
    return {"notificationId": notification_id, "read": True}


def mark_all_read(db: Database, user_id: str) -> dict:
    result = db.notifications.update_many(
        {"userId": user_id, "read": False},
        {"$set": {"read": True, "readAt": _now()}},
    )
    return {"markedRead": result.modified_count}
