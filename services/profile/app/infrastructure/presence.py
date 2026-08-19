"""Presence adapter (US-08) backed by Redis TTL keys.

Design: "online" is not a column anyone writes and nobody has to clean up -- it is
simply *the existence of a key that expires*. The client POSTs a heartbeat every
~30s; the key lives for PRESENCE_TTL_SECONDS. Stop beating and the user goes offline
by itself. No cron job, no cross-service call, no stale rows.

Fault isolation (NFR-02): presence is a decoration on the profile page, not the point
of it. If Redis is unavailable every read degrades to "offline" and the profile still
renders. A broken cache must never take down a page that Postgres can serve.
"""

from __future__ import annotations

import logging

import redis

from shared_kernel.config import settings

from app.domain.model import PRESENCE_TTL_SECONDS

log = logging.getLogger(__name__)

_KEY_PREFIX = "presence:"
_client: redis.Redis | None = None


def _key(user_id: str) -> str:
    return f"{_KEY_PREFIX}{user_id}"


def client() -> redis.Redis | None:
    """Lazily build a client. Returns None when Redis is not configured."""
    global _client
    if _client is None:
        if not settings.redis_url:
            log.warning("REDIS_URL is not set; presence will always report offline")
            return None
        _client = redis.Redis.from_url(
            settings.redis_url,
            socket_timeout=1,
            socket_connect_timeout=1,
            decode_responses=True,
        )
    return _client


def heartbeat(user_id: str) -> bool:
    """Mark the user online for the next PRESENCE_TTL_SECONDS. True if recorded."""
    conn = client()
    if conn is None:
        return False
    try:
        conn.setex(_key(user_id), PRESENCE_TTL_SECONDS, "1")
        return True
    except redis.RedisError:
        log.warning("presence heartbeat failed for user=%s", user_id, exc_info=True)
        return False


def is_online(user_id: str) -> bool:
    conn = client()
    if conn is None:
        return False
    try:
        return bool(conn.exists(_key(user_id)))
    except redis.RedisError:
        log.warning("presence lookup failed for user=%s", user_id, exc_info=True)
        return False


def bulk_online(user_ids: list[str]) -> dict[str, bool]:
    """One round trip for many users -- used by list views so a page of 50 profiles
    costs a single MGET rather than 50 EXISTS calls."""
    if not user_ids:
        return {}
    conn = client()
    if conn is None:
        return {uid: False for uid in user_ids}
    try:
        values = conn.mget([_key(uid) for uid in user_ids])
        return {uid: value is not None for uid, value in zip(user_ids, values)}
    except redis.RedisError:
        log.warning("bulk presence lookup failed", exc_info=True)
        return {uid: False for uid in user_ids}


def ping() -> None:
    """Readiness probe hook. Raises when Redis is unreachable."""
    conn = client()
    if conn is None:
        raise RuntimeError("redis is not configured")
    conn.ping()
