"""Forum use cases (US-29 .. US-33).

Concurrency note: emoji reactions are a read-modify-write on a nested document, so
they use optimistic concurrency -- a `version` field guards the update and the whole
attempt retries on conflict. Without it, two users reacting in the same millisecond
would silently lose one reaction, which then desynchronises the post score that feeds
the Profile top-5 widget.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from pymongo.database import Database

from app.application.outbox import make_entry
from app.domain.model import (
    Actor,
    DomainError,
    apply_reaction,
    assert_can_modify,
    clamp_pagination,
    count_reactions,
    normalize_search_term,
    remove_reaction,
    user_reaction,
    validate_body,
    validate_comment_body,
    validate_emoji,
    validate_media_urls,
    validate_title,
)
from app.infrastructure.mongo import OUTBOX_FIELD

log = logging.getLogger(__name__)

EVENT_POST_STATS_CHANGED = "forum.post_stats_changed"
EVENT_POST_DELETED = "forum.post_deleted"

# Never leak internal bookkeeping to API clients.
_PUBLIC_FIELDS = {OUTBOX_FIELD: 0, "version": 0}

_MAX_REACTION_RETRIES = 5


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else value


def _active(query: dict | None = None) -> dict:
    """Deleted posts are tombstoned rather than removed, so their pending outbox
    entry can still be published. Every read must therefore exclude them."""
    base = {"deleted": {"$ne": True}}
    if query:
        base.update(query)
    return base


# --- US-29: boards -------------------------------------------------------------

def ensure_board(db: Database, game_id: str, title: str, developer_id: str | None = None) -> None:
    """Every published game gets a forum page (US-29). Idempotent: driven by the
    `game.published` event, which may be redelivered."""
    db.boards.update_one(
        {"_id": game_id},
        {
            "$set": {"gameId": game_id, "title": title, "developerId": developer_id},
            "$setOnInsert": {"createdAt": _now()},
        },
        upsert=True,
    )


def get_board(db: Database, game_id: str) -> dict:
    board = db.boards.find_one({"_id": game_id})
    if board is None:
        raise DomainError("BOARD_NOT_FOUND", "No forum exists for this game", 404)
    return {
        "gameId": board["_id"],
        "title": board.get("title"),
        "postCount": db.posts.count_documents(_active({"gameId": game_id})),
        "createdAt": _iso(board.get("createdAt")),
    }


def list_boards(db: Database, limit: int | None = None, offset: int | None = None) -> list[dict]:
    safe_limit, safe_offset = clamp_pagination(limit, offset)
    cursor = db.boards.find({}).sort("createdAt", -1).skip(safe_offset).limit(safe_limit)
    return [
        {"gameId": b["_id"], "title": b.get("title"), "createdAt": _iso(b.get("createdAt"))}
        for b in cursor
    ]


# --- US-30: posts --------------------------------------------------------------

def _serialize_post(doc: dict, viewer_id: str | None = None) -> dict:
    return {
        "postId": doc["_id"],
        "gameId": doc["gameId"],
        "authorId": doc["authorId"],
        "authorUsername": doc.get("authorUsername"),
        "title": doc["title"],
        "body": doc["body"],
        "mediaUrls": doc.get("mediaUrls", []),
        "reactions": {e: len(u) for e, u in (doc.get("reactions") or {}).items()},
        "reactionCount": doc.get("reactionCount", 0),
        "commentCount": doc.get("commentCount", 0),
        "myReaction": user_reaction(doc.get("reactions"), viewer_id) if viewer_id else None,
        "createdAt": _iso(doc.get("createdAt")),
        "updatedAt": _iso(doc.get("updatedAt")),
    }


def create_post(
    db: Database,
    actor: Actor,
    username: str,
    game_id: str,
    title: str | None,
    body: str | None,
    media_urls: list[str] | None,
) -> dict:
    """US-30. Media are URLs obtained from the Media service; bytes never pass here."""
    if db.boards.find_one({"_id": game_id}) is None:
        # Self-healing: a forum can exist for a game whose published event we missed.
        ensure_board(db, game_id, title=game_id)

    doc = {
        "_id": str(uuid.uuid4()),
        "gameId": game_id,
        "authorId": actor.user_id,
        "authorUsername": username,
        "title": validate_title(title),
        "body": validate_body(body),
        "mediaUrls": validate_media_urls(media_urls),
        "reactions": {},
        "reactionCount": 0,
        "commentCount": 0,
        "version": 0,
        "createdAt": _now(),
        "updatedAt": _now(),
        OUTBOX_FIELD: [],
    }
    db.posts.insert_one(doc)
    return _serialize_post(doc, actor.user_id)


def list_posts(
    db: Database,
    game_id: str,
    q: str | None = None,
    limit: int | None = None,
    offset: int | None = None,
    viewer_id: str | None = None,
) -> dict:
    """US-30 listing and US-33 search, both scoped to one game's forum."""
    safe_limit, safe_offset = clamp_pagination(limit, offset)
    term = normalize_search_term(q)

    if term:
        # US-33: MongoDB text index, ranked by relevance.
        query = _active({"gameId": game_id, "$text": {"$search": term}})
        # Sort by relevance without projecting the score: MongoDB 4.4+ allows this,
        # and it avoids mixing an exclusion projection with a $meta inclusion.
        cursor = (
            db.posts.find(query, _PUBLIC_FIELDS)
            .sort([("score", {"$meta": "textScore"})])
            .skip(safe_offset)
            .limit(safe_limit)
        )
    else:
        query = _active({"gameId": game_id})
        cursor = (
            db.posts.find(query, _PUBLIC_FIELDS)
            .sort("createdAt", -1)
            .skip(safe_offset)
            .limit(safe_limit)
        )

    items = [_serialize_post(doc, viewer_id) for doc in cursor]
    return {
        "items": items,
        "total": db.posts.count_documents(query),
        "limit": safe_limit,
        "offset": safe_offset,
        "query": term,
    }


def _load_post(db: Database, post_id: str) -> dict:
    doc = db.posts.find_one(_active({"_id": post_id}))
    if doc is None:
        raise DomainError("POST_NOT_FOUND", "No such post", 404)
    return doc


def get_post(db: Database, post_id: str, viewer_id: str | None = None) -> dict:
    doc = _load_post(db, post_id)
    payload = _serialize_post(doc, viewer_id)
    payload["comments"] = list_comments(db, post_id)["items"]
    return payload


def update_post(
    db: Database, actor: Actor, post_id: str, title: str | None, body: str | None
) -> dict:
    doc = _load_post(db, post_id)
    assert_can_modify(actor, doc["authorId"])
    updates = {"updatedAt": _now()}
    if title is not None:
        updates["title"] = validate_title(title)
    if body is not None:
        updates["body"] = validate_body(body)
    db.posts.update_one({"_id": post_id}, {"$set": updates})
    return _serialize_post(_load_post(db, post_id), actor.user_id)


def delete_post(db: Database, actor: Actor, post_id: str) -> None:
    """Deleting a post must also retract it from the author's Profile top-5 widget,
    otherwise a deleted post lingers there forever."""
    doc = _load_post(db, post_id)
    assert_can_modify(actor, doc["authorId"])

    # Tombstone the post and enqueue the retraction event in ONE atomic document
    # update. Removing the document outright would destroy the pending outbox entry
    # with it, losing the event; the tombstone keeps it publishable and every read
    # path filters it out through _active().
    db.posts.update_one(
        {"_id": post_id},
        {
            "$set": {"deleted": True, "updatedAt": _now()},
            "$push": {
                OUTBOX_FIELD: make_entry(
                    EVENT_POST_DELETED,
                    {"postId": post_id, "authorId": doc["authorId"], "gameId": doc["gameId"]},
                )
            },
        },
    )
    db.comments.delete_many({"postId": post_id})


# --- US-31: comments -----------------------------------------------------------

def add_comment(
    db: Database, actor: Actor, username: str, post_id: str, body: str | None
) -> dict:
    """US-31. Two writes: the comment document, then an atomic counter bump that also
    enqueues the stats event."""
    post = _load_post(db, post_id)
    doc = {
        "_id": str(uuid.uuid4()),
        "postId": post_id,
        "authorId": actor.user_id,
        "authorUsername": username,
        "body": validate_comment_body(body),
        "createdAt": _now(),
    }
    db.comments.insert_one(doc)

    new_count = db.comments.count_documents({"postId": post_id})
    db.posts.update_one(
        {"_id": post_id},
        {
            "$set": {"commentCount": new_count, "updatedAt": _now()},
            "$push": {
                OUTBOX_FIELD: make_entry(
                    EVENT_POST_STATS_CHANGED,
                    _stats_payload(post, reaction_count=post.get("reactionCount", 0),
                                   comment_count=new_count),
                )
            },
        },
    )
    return {
        "commentId": doc["_id"],
        "postId": post_id,
        "authorId": doc["authorId"],
        "authorUsername": username,
        "body": doc["body"],
        "createdAt": _iso(doc["createdAt"]),
    }


def list_comments(
    db: Database, post_id: str, limit: int | None = None, offset: int | None = None
) -> dict:
    safe_limit, safe_offset = clamp_pagination(limit or 100, offset)
    cursor = (
        db.comments.find({"postId": post_id})
        .sort("createdAt", 1)
        .skip(safe_offset)
        .limit(safe_limit)
    )
    return {
        "items": [
            {
                "commentId": c["_id"],
                "postId": c["postId"],
                "authorId": c["authorId"],
                "authorUsername": c.get("authorUsername"),
                "body": c["body"],
                "createdAt": _iso(c.get("createdAt")),
            }
            for c in cursor
        ],
        "total": db.comments.count_documents({"postId": post_id}),
    }


# --- US-32: emoji reactions ----------------------------------------------------

def _stats_payload(post: dict, reaction_count: int, comment_count: int) -> dict:
    """Payload of `forum.post_stats_changed`, consumed by the Profile service to
    build the top-5 widget (US-07)."""
    return {
        "postId": post["_id"],
        "authorId": post["authorId"],
        "gameId": post["gameId"],
        "title": post.get("title"),
        "reactionCount": reaction_count,
        "commentCount": comment_count,
    }


def _mutate_reactions(db: Database, post_id: str, user_id: str, emoji: str | None) -> dict:
    """Read-modify-write guarded by `version` (optimistic concurrency).

    emoji=None removes the user's reaction.
    """
    for attempt in range(_MAX_REACTION_RETRIES):
        post = _load_post(db, post_id)
        current = post.get("reactions") or {}
        updated = (
            remove_reaction(current, user_id)
            if emoji is None
            else apply_reaction(current, user_id, emoji)
        )
        new_count = count_reactions(updated)
        version = post.get("version", 0)

        result = db.posts.update_one(
            {"_id": post_id, "version": version},
            {
                "$set": {
                    "reactions": updated,
                    "reactionCount": new_count,
                    "version": version + 1,
                    "updatedAt": _now(),
                },
                "$push": {
                    OUTBOX_FIELD: make_entry(
                        EVENT_POST_STATS_CHANGED,
                        _stats_payload(
                            post,
                            reaction_count=new_count,
                            comment_count=post.get("commentCount", 0),
                        ),
                    )
                },
            },
        )
        if result.modified_count == 1:
            return _serialize_post(_load_post(db, post_id), user_id)

        log.warning("reaction conflict on post=%s, retry %d", post_id, attempt + 1)

    raise DomainError(
        "REACTION_CONFLICT", "Too many concurrent reactions, please retry", 409
    )


def react(db: Database, actor: Actor, post_id: str, emoji: str | None) -> dict:
    """US-32. Reacting again replaces the previous emoji (see domain.apply_reaction)."""
    return _mutate_reactions(db, post_id, actor.user_id, validate_emoji(emoji))


def unreact(db: Database, actor: Actor, post_id: str) -> dict:
    return _mutate_reactions(db, post_id, actor.user_id, None)
