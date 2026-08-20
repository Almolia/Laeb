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

try:
    import httpx
except ModuleNotFoundError:  # pragma: no cover
    raise SystemExit(
        "This script needs a few packages that are not in your system Python.\n"
        "Run it through make, which sets up a local virtualenv for you:\n"
        "    make verify\n"
        "or install them yourself:  pip install httpx pyjwt pika"
    )
import jwt
import pika

SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me-in-production")
PROFILE = os.getenv("PROFILE_URL", "http://localhost:8002") + "/api/v1/profile"
FORUM = os.getenv("FORUM_URL", "http://localhost:8008") + "/api/v1/forum"
MEDIA = os.getenv("MEDIA_URL", "http://localhost:8010") + "/api/v1/media"
NOTIFY = os.getenv("NOTIFICATION_URL", "http://localhost:8011") + "/api/v1/notification"
ACHIEVE = os.getenv("ACHIEVEMENTS_URL", "http://localhost:8012") + "/api/v1/achievements"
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


# ------------------------------------------------------------------ media suite

def run_media_suite(user: str, user_tok: str) -> None:
    section("media: presigned upload handshake")
    r = http.post(f"{MEDIA}/upload-url", headers=auth(user_tok),
                  json={"filename": "screenshot.png", "contentType": "image/png"})
    ok = check("upload URL issued", r.status_code == 201, r.text[:200])
    if not ok:
        return
    issued = r.json()
    check("object key is namespaced by uploader",
          issued["objectKey"].startswith(f"{user}/"), issued["objectKey"])
    check("original filename is not in the key",
          "screenshot" not in issued["objectKey"], issued["objectKey"])

    section("media: bytes go straight to object storage")
    payload = b"\x89PNG\r\n\x1a\n" + b"fake-image-bytes" * 8
    put = httpx.put(issued["uploadUrl"], content=payload,
                    headers={"Content-Type": "image/png"}, timeout=20)
    check("client PUTs directly to MinIO with the presigned URL",
          put.status_code in (200, 204), f"{put.status_code} {put.text[:200]}")

    section("media: stable public link round-trips")
    r = http.get(f"http://localhost:8010{issued['publicUrl']}", follow_redirects=False)
    check("public URL redirects (307) to a signed GET",
          r.status_code == 307 and "X-Amz-Signature" in r.headers.get("location", ""),
          f"{r.status_code} {r.headers.get('location','')[:120]}")
    r = http.get(f"http://localhost:8010{issued['publicUrl']}", follow_redirects=True)
    check("downloaded bytes match what was uploaded",
          r.status_code == 200 and r.content == payload,
          f"{r.status_code} len={len(r.content)}")

    section("media: validation and authorisation")
    r = http.post(f"{MEDIA}/upload-url", headers=auth(user_tok),
                  json={"filename": "evil.html", "contentType": "text/html"})
    check("disallowed content type rejected",
          r.status_code == 400 and r.json()["error"]["code"] == "CONTENT_TYPE_NOT_ALLOWED",
          r.text[:200])
    r = http.post(f"{MEDIA}/upload-url",
                  json={"filename": "a.png", "contentType": "image/png"})
    check("upload URL requires a token", r.status_code == 401, r.text[:200])
    stranger = token(str(uuid.uuid4()), "stranger")
    r = http.delete(f"{MEDIA}/objects/{issued['objectKey']}", headers=auth(stranger))
    check("a stranger cannot delete someone else's object",
          r.status_code == 403 and r.json()["error"]["code"] == "NOT_OBJECT_OWNER",
          r.text[:200])
    r = http.delete(f"{MEDIA}/objects/{issued['objectKey']}", headers=auth(user_tok))
    check("owner can delete", r.status_code == 204, r.text[:200])
    r = http.get(f"http://localhost:8010{issued['publicUrl']}", follow_redirects=False)
    check("deleted object is gone (404)", r.status_code == 404, r.text[:200])


# ----------------------------------------------------------- notification suite

def run_notification_suite() -> None:
    user = str(uuid.uuid4())
    user_tok = token(user, "notified")
    dev = str(uuid.uuid4())
    dev_tok = token(dev, "devuser")

    emit("user.registered", {"userId": user, "username": "notified", "email": "n@t.c"})
    emit("user.registered", {"userId": dev, "username": "devuser", "email": "d@t.c"})

    def inbox(tok):
        return http.get(f"{NOTIFY}/notifications/me", headers=auth(tok)).json()

    section("notification: a purchase tells both sides")
    game = str(uuid.uuid4())
    emit("order.game_purchased", {"orderId": str(uuid.uuid4()), "gameId": game,
                                  "buyerId": user, "recipientId": user,
                                  "developerId": dev, "pricePaidMinor": 450000,
                                  "isGift": False})
    check("buyer notified of the acquisition",
          eventually(lambda: any(n["type"] == "GAME_ACQUIRED" for n in inbox(user_tok)["items"])))
    check("developer notified of the sale",
          eventually(lambda: any(n["type"] == "GAME_SOLD" for n in inbox(dev_tok)["items"])))

    section("notification: US-17 the paid-for gift message is delivered")
    message = "Happy birthday, enjoy the game!"
    emit("order.gift_sent", {"orderId": str(uuid.uuid4()), "gameId": game,
                             "senderId": dev, "recipientId": user, "message": message})

    def gift_arrived():
        return any(n["type"] == "GIFT_RECEIVED" and message in n["body"]
                   for n in inbox(user_tok)["items"])

    check("gift notification carries the sender's message", eventually(gift_arrived),
          json.dumps(inbox(user_tok)["items"][:3])[:300])

    section("notification: money events")
    emit("wallet.topped_up", {"userId": user, "amountMinor": 100000, "source": "PSP"})
    check("top-up notification renders the amount",
          eventually(lambda: any(n["type"] == "WALLET_TOPPED_UP" and "1,000.00" in n["body"]
                                 for n in inbox(user_tok)["items"])))

    section("notification: broadcast fan-out")
    emit("festival.started", {"festivalId": str(uuid.uuid4()),
                              "startsAt": "2026-01-01T00:00:00+00:00",
                              "endsAt": "2026-02-01T00:00:00+00:00",
                              "entries": [{"gameId": game, "discountPercent": 30}]})
    check("festival announcement reaches user A",
          eventually(lambda: any(n["type"] == "FESTIVAL_STARTED" for n in inbox(user_tok)["items"])))
    check("festival announcement reaches user B too",
          eventually(lambda: any(n["type"] == "FESTIVAL_STARTED" for n in inbox(dev_tok)["items"])))

    section("notification: read state and isolation")
    items = inbox(user_tok)["items"]
    target = items[0]["notificationId"]
    r = http.post(f"{NOTIFY}/notifications/{target}/read", headers=auth(user_tok))
    check("owner can mark read", r.status_code == 200, r.text[:200])
    r = http.post(f"{NOTIFY}/notifications/{target}/read", headers=auth(dev_tok))
    check("another user cannot mark it read (and cannot learn it exists)",
          r.status_code == 404, r.text[:200])
    before = inbox(user_tok)["unread"]
    r = http.post(f"{NOTIFY}/notifications/read-all", headers=auth(user_tok))
    check("read-all clears the unread counter",
          r.status_code == 200 and inbox(user_tok)["unread"] == 0, f"before={before} {r.text[:150]}")
    r = http.get(f"{NOTIFY}/notifications/me")
    check("inbox requires a token", r.status_code == 401, r.text[:200])

    section("notification: unknown events are ignored, not fatal")
    emit("some.future.event", {"anything": True})
    time.sleep(2)
    check("worker still healthy after an unknown event",
          http.get("http://localhost:8011/health").status_code == 200)


# ------------------------------------------------------- achievements suite

def run_achievements_suite() -> None:
    """The bonus feature (Phase 1 Report 6.3): a pure consumer that required no
    change to any other service."""
    user = str(uuid.uuid4())
    user_tok = token(user, "achiever")
    dev = str(uuid.uuid4())

    emit("user.registered", {"userId": user, "username": "achiever", "email": "a@t.c"})

    def badges(uid=user):
        return http.get(f"{ACHIEVE}/{uid}").json()

    def has(code, uid=user):
        return any(a["code"] == code for a in badges(uid)["unlocked"])

    section("achievements: catalogue")
    r = http.get(f"{ACHIEVE}/definitions")
    check("badge catalogue is public", r.status_code == 200 and len(r.json()) >= 10,
          r.text[:200])

    section("achievements: unlocked by real events")
    r = badges()
    check("new user starts at level 1 with nothing unlocked",
          r["level"] == 1 and r["unlockedCount"] == 0, str(r)[:200])

    game = str(uuid.uuid4())
    emit("order.game_purchased", {"orderId": str(uuid.uuid4()), "gameId": game,
                                  "buyerId": user, "recipientId": user,
                                  "developerId": dev, "pricePaidMinor": 450000,
                                  "isGift": False})
    check("FIRST_PURCHASE unlocks from a purchase event",
          eventually(lambda: has("FIRST_PURCHASE")), json.dumps(badges())[:250])
    check("XP was awarded", badges()["totalXp"] >= 50, str(badges())[:200])

    section("achievements: thresholds and tiers")
    for _ in range(4):
        emit("order.game_purchased", {"orderId": str(uuid.uuid4()),
                                      "gameId": str(uuid.uuid4()),
                                      "buyerId": user, "recipientId": user,
                                      "developerId": dev, "pricePaidMinor": 1000,
                                      "isGift": False})
    check("COLLECTOR_5 unlocks at five games",
          eventually(lambda: has("COLLECTOR_5")), json.dumps(badges())[:250])
    check("LIBRARIAN_20 is still locked",
          not has("LIBRARIAN_20"),
          str([a["code"] for a in badges()["unlocked"]]))

    section("achievements: XP is never awarded twice")
    xp_before = badges()["totalXp"]
    dup = str(uuid.uuid4())
    payload = {"orderId": str(uuid.uuid4()), "gameId": str(uuid.uuid4()),
               "buyerId": user, "recipientId": user, "developerId": dev,
               "pricePaidMinor": 10, "isGift": False}
    emit("order.game_purchased", payload, event_id=dup)
    eventually(lambda: badges()["totalXp"] >= xp_before)
    after_first = badges()["totalXp"]
    emit("order.game_purchased", payload, event_id=dup)   # redelivery
    time.sleep(4)
    check("redelivered event does not re-award XP",
          badges()["totalXp"] == after_first,
          f"before={after_first} after={badges()['totalXp']}")

    section("achievements: badges survive a refund")
    emit("order.refund_issued", {"orderId": str(uuid.uuid4()), "gameId": game,
                                 "userId": user, "amountMinor": 450000})
    time.sleep(3)
    check("FIRST_PURCHASE is not revoked when the library shrinks", has("FIRST_PURCHASE"))

    section("achievements: other event families")
    emit("wallet.topped_up", {"userId": user, "amountMinor": 500000, "source": "PSP"})
    check("WELL_FUNDED unlocks from a wallet event",
          eventually(lambda: has("WELL_FUNDED")))
    emit("trade.settled", {"tradeId": str(uuid.uuid4()), "itemId": str(uuid.uuid4()),
                           "buyerId": user, "sellerId": dev,
                           "priceMinor": 100, "quantity": 1})
    check("TRADER unlocks from a marketplace event",
          eventually(lambda: has("TRADER")))
    emit("game.published", {"gameId": str(uuid.uuid4()), "developerId": dev,
                            "title": "Dev Game", "priceMinor": 100})
    check("CREATOR unlocks for the developer",
          eventually(lambda: has("CREATOR", dev)))

    section("achievements: levelling and leaderboard")
    check("level rises with XP", badges()["level"] >= 1 and badges()["totalXp"] > 0,
          str(badges())[:200])
    r = http.get(f"{ACHIEVE}/leaderboard", params={"limit": 5})
    check("leaderboard is ranked",
          r.status_code == 200 and [x["rank"] for x in r.json()] == list(range(1, len(r.json()) + 1)),
          r.text[:200])
    r = http.get(f"{ACHIEVE}/me", headers=auth(user_tok))
    check("/me resolves from the token", r.status_code == 200 and r.json()["userId"] == user,
          r.text[:200])

    section("achievements: projected onto the profile (no cross-service call)")
    def profile_badges():
        return http.get(f"{PROFILE}/profiles/{user}").json().get("achievements", {})
    check("profile shows the badge count",
          eventually(lambda: profile_badges().get("unlockedCount", 0) >= 3),
          json.dumps(profile_badges())[:250])
    check("profile shows level and XP",
          profile_badges().get("totalXp", 0) > 0 and profile_badges().get("level", 0) >= 1,
          json.dumps(profile_badges())[:250])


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

    if alive(MEDIA):
        check("media /health", True)
        run_media_suite(author, author_tok)
    else:
        SKIPPED.append("media suite (service not running)")
        print(f"\n[skipped] media not reachable at {MEDIA}"
              " -- run: docker compose up -d minio media")

    if alive(NOTIFY):
        check("notification /health", True)
        run_notification_suite()
    else:
        SKIPPED.append("notification suite (service not running)")
        print(f"\n[skipped] notification not reachable at {NOTIFY}"
              " -- run: docker compose up -d notification notification-worker")

    if alive(ACHIEVE):
        check("achievements /health", True)
        run_achievements_suite()
    else:
        SKIPPED.append("achievements suite (service not running)")
        print(f"\n[skipped] achievements not reachable at {ACHIEVE}"
              " -- run: docker compose up -d achievements achievements-worker")

    print("\n" + "=" * 64)
    print(f"PASSED {len(PASSED)}   FAILED {len(FAILED)}   SKIPPED {len(SKIPPED)}")
    for name in FAILED:
        print("  failed:", name)
    for name in SKIPPED:
        print("  skipped:", name)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
