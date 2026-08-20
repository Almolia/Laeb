#!/usr/bin/env python3
"""Cross-service integration check for the B3 services.

Unlike scripts/verify_b3.py -- which publishes upstream events by hand so the B3
services can be tested in isolation -- this script drives the REAL platform through
the gateway: Identity issues the tokens, Catalog runs the publishing workflow, Wallet
holds the money, Order runs the purchase saga. The B3 services are then asserted to
have reacted correctly to events they never saw a test harness produce.

    pip install httpx
    python scripts/verify_b3_integration.py

Requires: gateway, identity, catalog, wallet, order, profile, forum, notification,
achievements (and their workers).
"""
from __future__ import annotations

import os
import sys
import time
import uuid

try:
    import httpx
except ModuleNotFoundError:  # pragma: no cover
    raise SystemExit(
        "This script needs a few packages that are not in your system Python.\n"
        "Run it through make, which sets up a local virtualenv for you:\n"
        "    make verify\n"
        "or install them yourself:  pip install httpx pyjwt pika"
    )

BASE = os.getenv("GATEWAY_URL", "http://localhost:8000")
ID = f"{BASE}/api/v1/identity"
CAT = f"{BASE}/api/v1/catalog"
WAL = f"{BASE}/api/v1/wallet"
ORD = f"{BASE}/api/v1/order"
PRF = f"{BASE}/api/v1/profile"
FRM = f"{BASE}/api/v1/forum"
NTF = f"{BASE}/api/v1/notification"
ACH = f"{BASE}/api/v1/achievements"

ADMIN_USER = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASS = os.getenv("ADMIN_PASSWORD", "admin123")

PASSED: list[str] = []
FAILED: list[str] = []
http = httpx.Client(timeout=30)


def check(name: str, condition: bool, detail: str = "") -> bool:
    (PASSED if condition else FAILED).append(name)
    print(f"{'  ok  ' if condition else ' FAIL '} {name}"
          + (f"\n         -> {detail}" if detail and not condition else ""))
    return condition


def section(title: str) -> None:
    print(f"\n--- {title} ---")


def auth(tok: str) -> dict:
    return {"Authorization": f"Bearer {tok}", "content-type": "application/json"}


def eventually(predicate, timeout: float = 40.0, interval: float = 1.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(interval)
    return False


def register(username: str) -> str:
    r = http.post(f"{ID}/auth/register", json={
        "username": username, "email": f"{username}@laebproject.com", "password": "pass1234"})
    if r.status_code not in (200, 201):
        raise SystemExit(f"register failed for {username}: {r.status_code} {r.text[:300]}")
    return r.json()["userId"]


def login(username: str, password: str = "pass1234") -> str:
    r = http.post(f"{ID}/auth/login", json={"username": username, "password": password})
    if r.status_code != 200:
        raise SystemExit(f"login failed for {username}: {r.status_code} {r.text[:300]}")
    return r.json()["accessToken"]


def main() -> int:
    print(f"cross-service integration against {BASE}\n")
    suffix = uuid.uuid4().hex[:8]

    section("identity: real accounts and roles")
    admin_tok = login(ADMIN_USER, ADMIN_PASS)
    check("admin can log in", bool(admin_tok))

    dev_name, buyer_name = f"dev_{suffix}", f"buyer_{suffix}"
    dev_id = register(dev_name)
    buyer_id = register(buyer_name)
    check("developer and buyer registered", bool(dev_id and buyer_id))

    r = http.post(f"{ID}/users/{dev_id}/roles", headers=auth(admin_tok),
                  json={"role": "DEVELOPER"})
    check("admin grants the DEVELOPER role", r.status_code in (200, 201), r.text[:200])

    dev_tok = login(dev_name)
    buyer_tok = login(buyer_name)
    check("new token carries the granted role",
          "DEVELOPER" in http.get(f"{ID}/auth/me", headers=auth(dev_tok)).json()["roles"])

    section("profile: created from the real user.registered event")
    check("buyer profile materialised by the projection",
          eventually(lambda: http.get(f"{PRF}/profiles/{buyer_id}").status_code == 200))

    section("catalog: the real publishing workflow (US-09..US-13)")
    title = f"Space Rogue {suffix}"
    r = http.post(f"{CAT}/games", headers=auth(dev_tok), json={
        "title": title, "description": "A roguelike about deep space salvage.",
        "genre": "action"})
    check("developer submits a game", r.status_code in (200, 201), r.text[:250])
    game_id = r.json()["gameId"] if r.status_code in (200, 201) else None
    if not game_id:
        return 1

    http.post(f"{CAT}/games/{game_id}/review/start", headers=auth(admin_tok))
    r = http.post(f"{CAT}/games/{game_id}/review/approve", headers=auth(admin_tok),
                  json={"suggestedPriceMinor": 500000, "note": "looks good"})
    check("support approves and suggests a price", r.status_code == 200, r.text[:200])
    r = http.post(f"{CAT}/games/{game_id}/price", headers=auth(dev_tok),
                  json={"priceMinor": 450000})
    check("developer sets the final price", r.status_code == 200, r.text[:200])
    r = http.post(f"{CAT}/games/{game_id}/publish", headers=auth(admin_tok))
    check("support publishes", r.status_code == 200, r.text[:200])

    section("forum: board auto-created from the real game.published (US-29)")
    check("forum board exists for the published game",
          eventually(lambda: http.get(f"{FRM}/boards/{game_id}").status_code == 200))

    section("notification: developer told their game is live")
    def dev_inbox():
        return http.get(f"{NTF}/notifications/me", headers=auth(dev_tok)).json()["items"]
    check("developer received GAME_PUBLISHED",
          eventually(lambda: any(n["type"] == "GAME_PUBLISHED" for n in dev_inbox())))

    section("achievements: CREATOR unlocked by publishing")
    check("developer earned the CREATOR badge",
          eventually(lambda: any(a["code"] == "CREATOR"
                                 for a in http.get(f"{ACH}/{dev_id}").json()["unlocked"])))

    section("wallet: fund the buyer through the real service")
    r = http.post(f"{WAL}/internal/credit", headers={
        "Idempotency-Key": str(uuid.uuid4()), "content-type": "application/json"},
        json={"userId": buyer_id, "amountMinor": 2_000_000, "reason": "TOPUP",
              "refType": "TOPUP", "refId": "integration-test"})
    check("buyer wallet funded", r.status_code in (200, 201), r.text[:250])

    section("order: the real purchase saga (US-15)")
    r = http.post(f"{ORD}/orders", headers={
        **auth(buyer_tok), "Idempotency-Key": str(uuid.uuid4())},
        json={"gameId": game_id})
    check("purchase succeeded", r.status_code in (200, 201), r.text[:300])
    if r.status_code not in (200, 201):
        return 1
    check("buyer was charged the developer's price",
          r.json().get("totalMinor") == 450000, str(r.json())[:200])

    section("wallet: 70/30 split visible in the real ledger (US-14)")
    ledger = http.get(f"{WAL}/wallets/me/ledger", headers=auth(dev_tok)).json()
    entries = ledger.get("items", ledger) if isinstance(ledger, dict) else ledger
    check("developer received a 70% credit",
          any(int(e.get("amountMinor", 0)) == 315000 for e in entries),
          str(entries)[:300])

    section("PROFILE reacted to the real purchase (US-06)")
    def library():
        return http.get(f"{PRF}/profiles/{buyer_id}").json()["purchasedGames"]
    check("game appears in the buyer's library",
          eventually(lambda: any(g["gameId"] == game_id for g in library())))
    check("library shows the real game title from the local projection",
          any(g["gameId"] == game_id and g["title"] == title for g in library()),
          str(library())[:300])

    section("NOTIFICATION reacted to the real purchase")
    def buyer_inbox():
        return http.get(f"{NTF}/notifications/me", headers=auth(buyer_tok)).json()["items"]
    check("buyer notified of the acquisition",
          eventually(lambda: any(n["type"] == "GAME_ACQUIRED" for n in buyer_inbox())))
    check("developer notified of the sale",
          eventually(lambda: any(n["type"] == "GAME_SOLD" for n in dev_inbox())))

    section("ACHIEVEMENTS reacted to the real purchase")
    check("buyer earned FIRST_PURCHASE",
          eventually(lambda: any(a["code"] == "FIRST_PURCHASE"
                                 for a in http.get(f"{ACH}/{buyer_id}").json()["unlocked"])))
    check("badge is projected onto the buyer's profile",
          eventually(lambda: http.get(f"{PRF}/profiles/{buyer_id}")
                     .json()["achievements"]["unlockedCount"] >= 1))

    section("FORUM: post on the real board, and the widget follows (US-30..US-33, US-07)")
    r = http.post(f"{FRM}/boards/{game_id}/posts", headers=auth(buyer_tok), json={
        "title": "How to survive the first hour",
        "body": "Salvage the derelict freighter before jumping to the nebula.",
        "mediaUrls": []})
    check("buyer posts on the game's forum", r.status_code == 201, r.text[:250])
    post_id = r.json()["postId"] if r.status_code == 201 else None

    if post_id:
        r = http.get(f"{FRM}/boards/{game_id}/posts", params={"q": "derelict"})
        check("post is findable by full-text search (US-33)",
              r.status_code == 200 and r.json()["total"] >= 1, r.text[:200])
        http.post(f"{FRM}/posts/{post_id}/reactions", headers=auth(dev_tok),
                  json={"emoji": "🔥"})
        check("post reaches the buyer's top-5 widget (US-07)",
              eventually(lambda: any(p["postId"] == post_id for p in
                                     http.get(f"{PRF}/profiles/{buyer_id}").json()["topPosts"])))

    section("presence on a real account (US-08)")
    http.post(f"{PRF}/presence/heartbeat", headers=auth(buyer_tok))
    check("buyer shows as online",
          http.get(f"{PRF}/profiles/{buyer_id}").json()["online"] is True)

    print("\n" + "=" * 64)
    print(f"PASSED {len(PASSED)}   FAILED {len(FAILED)}")
    for name in FAILED:
        print("  failed:", name)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
