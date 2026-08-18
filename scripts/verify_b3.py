#!/usr/bin/env python3
"""Integration verification for the B3 services (Profile, Forum).

Drives the running containers over HTTP and RabbitMQ, asserting the user stories
B3 owns end to end -- including the cross-service CQRS loop where a forum reaction
travels through the broker and lands in the Profile top-5 widget.

Upstream domain events (user.registered, game.published, order.*) are published
directly to the exchange, so Identity / Catalog / Order do not need to be running.

    pip install httpx pyjwt pika
    python scripts/verify_b3.py

Environment overrides: PROFILE_URL, FORUM_URL, AMQP_URL, JWT_SECRET.
"""
from __future__ import annotations

import json
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import jwt
import pika

SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me-in-production")
PROFILE = os.getenv("PROFILE_URL", "http://localhost:8002") + "/api/v1/profile"
FORUM = os.getenv("FORUM_URL", "http://localhost:8008") + "/api/v1/forum"
AMQP = os.getenv("AMQP_URL", "amqp://guest:guest@localhost:5672/")
EXCHANGE = os.getenv("EVENT_EXCHANGE", "platform.events")

PASSED: list[str] = []
FAILED: list[str] = []
SKIPPED: list[str] = []

http = httpx.Client(timeout=15)


def check(name: str, condition: bool, detail: str = "") -> bool:
    (PASSED if condition else FAILED).append(name)
    mark = "  ok  " if condition else " FAIL "
    print(f"{mark} {name}" + (f"\n         -> {detail}" if detail and not condition else ""))
    return condition


def section(title: str) -> None:
    print(f"\n--- {title} ---")


def token(user_id: str, username: str, roles: tuple[str, ...] = ("BASE_USER",)) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": user_id,
            "username": username,
            "roles": list(roles),
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(hours=2)).timestamp()),
        },
        SECRET,
        algorithm="HS256",
    )


def auth(tok: str) -> dict:
    return {"Authorization": f"Bearer {tok}", "content-type": "application/json"}


def emit(event_name: str, payload: dict, event_id: str | None = None) -> str:
    conn = pika.BlockingConnection(pika.URLParameters(AMQP))
    try:
        ch = conn.channel()
        ch.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
        envelope = {
            "eventId": event_id or str(uuid.uuid4()),
            "eventName": event_name,
            "occurredAt": datetime.now(timezone.utc).isoformat(),
            "correlationId": str(uuid.uuid4()),
            "producer": "verify-b3",
            "version": 1,
            "payload": payload,
        }
        ch.basic_publish(
            exchange=EXCHANGE,
            routing_key=event_name,
            body=json.dumps(envelope).encode(),
            properties=pika.BasicProperties(delivery_mode=2),
        )
        return envelope["eventId"]
    finally:
        conn.close()


def eventually(predicate, timeout: float = 30.0, interval: float = 0.5) -> bool:
    """Projections are eventually consistent by design, so polling is the correct
    way to assert on them (Phase 1 Report section 5.3)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(interval)
    return False


def alive(base: str) -> bool:
    try:
        return http.get(f"{base}/health", timeout=3).status_code == 200
    except Exception:
        return False


def profile_of(user_id: str) -> dict:
    return http.get(f"{PROFILE}/profiles/{user_id}").json()


# ---------------------------------------------------------------- profile suite

def run_profile_suite() -> None:
    section("US-05 profile identity")
    user = str(uuid.uuid4())
    user_tok = token(user, "gamer42")
    friend = str(uuid.uuid4())
    friend_tok = token(friend, "friend")

    emit("user.registered", {"userId": user, "username": "gamer42", "email": "g@t.c"})
    check("profile created from user.registered",
          eventually(lambda: http.get(f"{PROFILE}/profiles/{user}").status_code == 200))

    r = http.put(f"{PROFILE}/profiles/me", headers=auth(user_tok),
                 json={"displayName": "Gamer 42", "avatarUrl": "https://cdn.example/a.png"})
    check("US-05 display name and avatar saved",
          r.status_code == 200 and r.json()["displayName"] == "Gamer 42", r.text[:200])

    r = http.put(f"{PROFILE}/profiles/me", headers=auth(user_tok),
                 json={"avatarUrl": "javascript:alert(1)"})
    check("non-http avatar rejected", r.status_code == 400, r.text[:200])

    section("US-06 purchased games projection")
    game = str(uuid.uuid4())
    order = str(uuid.uuid4())
    emit("game.published", {"gameId": game, "developerId": "dev1",
                            "title": "Space Rogue", "priceMinor": 450000})
    emit("order.game_purchased", {"orderId": order, "gameId": game, "buyerId": user,
                                  "recipientId": user, "developerId": "dev1",
                                  "pricePaidMinor": 450000, "isGift": False})
    check("US-06 purchase lands on the profile",
          eventually(lambda: any(g["gameId"] == game for g in profile_of(user)["purchasedGames"])))
    check("title resolved locally (no synchronous call to Catalog)",
          any(g["gameId"] == game and g["title"] == "Space Rogue"
              for g in profile_of(user)["purchasedGames"]),
          str(profile_of(user)["purchasedGames"])[:250])

    section("US-16 a gift belongs to the recipient")
    gift_game = str(uuid.uuid4())
    emit("user.registered", {"userId": friend, "username": "friend", "email": "f@t.c"})
    eventually(lambda: http.get(f"{PROFILE}/profiles/{friend}").status_code == 200)
    emit("game.published", {"gameId": gift_game, "developerId": "dev1",
                            "title": "Gifted Game", "priceMinor": 100})
    emit("order.game_purchased", {"orderId": str(uuid.uuid4()), "gameId": gift_game,
                                  "buyerId": user, "recipientId": friend,
                                  "developerId": "dev1", "pricePaidMinor": 100,
                                  "isGift": True})
    check("gift appears in the recipient's library",
          eventually(lambda: any(g["gameId"] == gift_game
                                 for g in profile_of(friend)["purchasedGames"])))
    check("gift does not appear in the sender's library",
          not any(g["gameId"] == gift_game for g in profile_of(user)["purchasedGames"]))

    section("US-18 / US-36 refund retracts the game")
    emit("order.refund_issued", {"orderId": order, "gameId": game,
                                 "userId": user, "amountMinor": 450000})
    check("refunded game leaves the library",
          eventually(lambda: not any(g["gameId"] == game
                                     for g in profile_of(user)["purchasedGames"])))

    section("US-08 presence")
    check("offline before any heartbeat",
          http.get(f"{PROFILE}/presence/{friend}").json()["online"] is False)
    r = http.post(f"{PROFILE}/presence/heartbeat", headers=auth(friend_tok))
    check("heartbeat accepted", r.status_code == 200 and r.json()["ok"] is True, r.text[:200])
    check("online after heartbeat",
          http.get(f"{PROFILE}/presence/{friend}").json()["online"] is True)
    r = http.post(f"{PROFILE}/internal/presence/bulk", json={"userIds": [friend, user]})
    check("bulk presence lookup",
          r.json().get(friend) is True and r.json().get(user) is False, r.text[:200])

    section("NFR-06 idempotent consumers")
    dup = str(uuid.uuid4())
    dup_game = str(uuid.uuid4())
    emit("game.published", {"gameId": dup_game, "developerId": "d",
                            "title": "Original", "priceMinor": 1}, event_id=dup)
    emit("order.game_purchased", {"orderId": str(uuid.uuid4()), "gameId": dup_game,
                                  "buyerId": user, "recipientId": user,
                                  "developerId": "d", "pricePaidMinor": 1, "isGift": False})
    eventually(lambda: any(g["gameId"] == dup_game for g in profile_of(user)["purchasedGames"]))
    emit("game.published", {"gameId": dup_game, "developerId": "d",
                            "title": "TAMPERED", "priceMinor": 1}, event_id=dup)
    time.sleep(4)
    library = profile_of(user)["purchasedGames"]
    check("redelivered eventId is skipped",
          any(g["gameId"] == dup_game and g["title"] == "Original" for g in library),
          str(library)[:250])
    check("no duplicate projection rows",
          len([g for g in library if g["gameId"] == dup_game]) == 1)

    section("error handling")
    r = http.get(f"{PROFILE}/profiles/{uuid.uuid4()}")
    check("unknown profile -> 404 with error envelope",
          r.status_code == 404 and "error" in r.json(), r.text[:200])
    r = http.post(f"{PROFILE}/presence/heartbeat")
    check("missing token -> 401 with error envelope",
          r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHENTICATED",
          r.text[:200])

    return user, user_tok


# ------------------------------------------------------------------ forum suite

def run_forum_suite(author: str, author_tok: str) -> None:
    fan, fan2 = str(uuid.uuid4()), str(uuid.uuid4())
    fan_tok, fan2_tok = token(fan, "fan1"), token(fan2, "fan2")
    game = str(uuid.uuid4())

    section("US-29 every published game gets a forum")
    emit("game.published", {"gameId": game, "developerId": "dev1",
                            "title": "Space Rogue", "priceMinor": 450000})
    check("forum board auto-created from game.published",
          eventually(lambda: http.get(f"{FORUM}/boards/{game}").status_code == 200))

    section("US-30 posts with media")
    posts = []
    for i in range(6):
        r = http.post(f"{FORUM}/boards/{game}/posts", headers=auth(author_tok),
                      json={"title": f"Strategy guide part {i}",
                            "body": f"Detailed roguelike tactics number {i}",
                            "mediaUrls": ["https://cdn.example/clip.png"] if i == 0 else []})
        if r.status_code != 201:
            check(f"create post {i}", False, r.text[:200])
            return
        posts.append(r.json()["postId"])
    check("six posts created", len(posts) == 6)
    r = http.post(f"{FORUM}/boards/{game}/posts", headers=auth(author_tok),
                  json={"title": "bad", "body": "x", "mediaUrls": ["javascript:alert(1)"]})
    check("non-http media URL rejected", r.status_code == 400, r.text[:200])

    section("US-33 search within a game's forum")
    r = http.get(f"{FORUM}/boards/{game}/posts", params={"q": "roguelike"})
    check("text search finds the posts",
          r.status_code == 200 and r.json()["total"] >= 6, r.text[:200])
    r = http.get(f"{FORUM}/boards/{game}/posts", params={"q": "zzzznomatch"})
    check("search with no match returns nothing",
          r.status_code == 200 and r.json()["total"] == 0, r.text[:200])

    section("US-32 emoji feedback")
    http.post(f"{FORUM}/posts/{posts[0]}/reactions", headers=auth(fan_tok),
              json={"emoji": "🔥"})
    r = http.post(f"{FORUM}/posts/{posts[0]}/reactions", headers=auth(fan_tok),
                  json={"emoji": "👍"})
    check("reacting twice as one user replaces, never stacks",
          r.status_code == 200 and r.json()["reactionCount"] == 1, r.text[:200])
    r = http.post(f"{FORUM}/posts/{posts[0]}/reactions", headers=auth(fan2_tok),
                  json={"emoji": "👍"})
    check("different users stack", r.json()["reactionCount"] == 2, r.text[:200])
    r = http.post(f"{FORUM}/posts/{posts[0]}/reactions", headers=auth(fan_tok),
                  json={"emoji": "LGTM"})
    check("plain text rejected as a reaction", r.status_code == 400, r.text[:200])
    r = http.delete(f"{FORUM}/posts/{posts[0]}/reactions", headers=auth(fan_tok))
    check("removing a reaction lowers the count", r.json()["reactionCount"] == 1)

    section("US-31 comments")
    r = http.post(f"{FORUM}/posts/{posts[1]}/comments", headers=auth(fan_tok),
                  json={"body": "great write-up"})
    check("comment created", r.status_code == 201, r.text[:200])
    check("post detail carries the comment",
          http.get(f"{FORUM}/posts/{posts[1]}").json()["commentCount"] == 1)

    section("US-07 the cross-service loop: forum -> broker -> profile widget")
    for index, votes in [(2, 2), (3, 3), (4, 4), (5, 5)]:
        for n in range(votes):
            voter = token(str(uuid.uuid4()), f"voter{index}{n}")
            http.post(f"{FORUM}/posts/{posts[index]}/reactions",
                      headers=auth(voter), json={"emoji": "⭐"})

    def widget_ready() -> bool:
        top = profile_of(author)["topPosts"]
        return len(top) == 5 and top[0]["score"] == 5

    check("profile shows exactly five posts, best first",
          eventually(widget_ready, 40),
          json.dumps(profile_of(author)["topPosts"], ensure_ascii=False)[:300])
    top = profile_of(author)["topPosts"]
    check("ordered by score descending",
          [p["score"] for p in top] == sorted([p["score"] for p in top], reverse=True),
          str(top)[:200])

    section("deleting a post retracts it from the widget")
    victim = top[0]["postId"]
    r = http.delete(f"{FORUM}/posts/{victim}", headers=auth(author_tok))
    check("delete returns 204", r.status_code == 204, r.text[:200])
    check("deleted post is gone from the forum",
          http.get(f"{FORUM}/posts/{victim}").status_code == 404)
    check("deleted post leaves the profile widget",
          eventually(lambda: victim not in {p["postId"] for p in profile_of(author)["topPosts"]}, 30))

    section("authorisation")
    r = http.put(f"{FORUM}/posts/{posts[1]}", headers=auth(fan_tok),
                 json={"title": "hijacked"})
    check("a non-author cannot edit a post",
          r.status_code == 403 and r.json()["error"]["code"] == "NOT_CONTENT_OWNER",
          r.text[:200])
    r = http.post(f"{FORUM}/boards/{game}/posts", json={"title": "anon", "body": "anon"})
    check("unauthenticated post rejected", r.status_code == 401, r.text[:200])


def main() -> int:
    print(f"verify-b3  profile={PROFILE}  forum={FORUM}")

    if not alive(PROFILE):
        print(f"\nProfile is not reachable at {PROFILE}. Start it with:")
        print("  docker compose up -d profile profile-worker")
        return 2

    check("profile /health", True)
    author, author_tok = run_profile_suite()

    if alive(FORUM):
        check("forum /health", True)
        run_forum_suite(author, author_tok)
    else:
        SKIPPED.append("forum suite (service not running)")
        print(f"\n[skipped] forum not reachable at {FORUM}"
              " -- run: docker compose up -d forum forum-worker")

    print("\n" + "=" * 64)
    print(f"PASSED {len(PASSED)}   FAILED {len(FAILED)}   SKIPPED {len(SKIPPED)}")
    for name in FAILED:
        print("  failed:", name)
    for name in SKIPPED:
        print("  skipped:", name)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
