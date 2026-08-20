#!/usr/bin/env python3
"""Acceptance check for all 39 user stories, driven through the API gateway.

Every assertion maps to a user-story ID from the Phase 1 report, so this doubles as
the traceability evidence for Phase 2 grading.

    pip install httpx
    python scripts/verify_all_stories.py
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
ID, CAT, WAL = f"{BASE}/api/v1/identity", f"{BASE}/api/v1/catalog", f"{BASE}/api/v1/wallet"
ORD, PRF, FRM = f"{BASE}/api/v1/order", f"{BASE}/api/v1/profile", f"{BASE}/api/v1/forum"
REV, TRD, FES = f"{BASE}/api/v1/review", f"{BASE}/api/v1/trading", f"{BASE}/api/v1/festival"
MED, NTF, ACH = f"{BASE}/api/v1/media", f"{BASE}/api/v1/notification", f"{BASE}/api/v1/achievements"

RESULTS: dict[str, list] = {}
http = httpx.Client(timeout=30)


def check(us: str, name: str, cond: bool, detail: str = "") -> bool:
    RESULTS.setdefault(us, []).append((name, bool(cond), detail))
    print(f"{'  ok  ' if cond else ' FAIL '} [{us}] {name}"
          + (f"\n         -> {detail}" if detail and not cond else ""))
    return cond


def _as_list(payload):
    """Services differ on whether a collection is a bare list or {items: [...]}."""
    if isinstance(payload, dict):
        return payload.get("items", [])
    return payload or []


def auth(t: str) -> dict:
    return {"Authorization": f"Bearer {t}", "content-type": "application/json"}


def idem(t: str) -> dict:
    return {**auth(t), "Idempotency-Key": str(uuid.uuid4())}


def eventually(fn, timeout=40.0, interval=1.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(interval)
    return False


def reg(name: str) -> str:
    r = http.post(f"{ID}/auth/register", json={
        "username": name, "email": f"{name}@laebproject.com", "password": "pass1234"})
    r.raise_for_status()
    return r.json()["userId"]


def login(name: str, pw: str = "pass1234") -> str:
    r = http.post(f"{ID}/auth/login", json={"username": name, "password": pw})
    r.raise_for_status()
    return r.json()["accessToken"]


def fund(user_id: str, amount: int) -> None:
    http.post(f"{WAL}/internal/credit",
              headers={"Idempotency-Key": str(uuid.uuid4()), "content-type": "application/json"},
              json={"userId": user_id, "amountMinor": amount, "reason": "TOPUP",
                    "refType": "TOPUP", "refId": "acceptance"})


def publish_game(dev_tok: str, admin_tok: str, title: str, price: int = 450000) -> str:
    gid = http.post(f"{CAT}/games", headers=auth(dev_tok), json={
        "title": title, "description": "A roguelike about deep space salvage.",
        "genre": "action"}).json()["gameId"]
    http.post(f"{CAT}/games/{gid}/review/start", headers=auth(admin_tok))
    http.post(f"{CAT}/games/{gid}/review/approve", headers=auth(admin_tok),
              json={"suggestedPriceMinor": price + 50000, "note": "ok"})
    http.post(f"{CAT}/games/{gid}/price", headers=auth(dev_tok), json={"priceMinor": price})
    http.post(f"{CAT}/games/{gid}/publish", headers=auth(admin_tok))
    return gid


def main() -> int:
    sfx = uuid.uuid4().hex[:8]
    print(f"acceptance run {sfx} against {BASE}\n")

    # ---------------- 1.1 accounts and roles ----------------
    print("== Domain 1.1: accounts, roles, profile ==")
    admin_tok = login(os.getenv("ADMIN_USERNAME", "admin"), os.getenv("ADMIN_PASSWORD", "admin123"))
    check("US-04", "admin account pre-exists and can log in", bool(admin_tok))

    dev_n, buyer_n, friend_n = f"dev_{sfx}", f"buyer_{sfx}", f"friend_{sfx}"
    dev_id, buyer_id, friend_id = reg(dev_n), reg(buyer_n), reg(friend_n)
    check("US-01", "guest can register an account", all([dev_id, buyer_id, friend_id]))

    buyer_tok = login(buyer_n)
    check("US-02", "user can authenticate and receive a JWT", bool(buyer_tok))
    check("US-02", "bad credentials rejected",
          http.post(f"{ID}/auth/login", json={"username": buyer_n, "password": "wrong"}).status_code == 401)

    r = http.post(f"{ID}/role-requests", headers=auth(buyer_tok), json={"role": "DEVELOPER"})
    check("US-03", "base user can request a role upgrade", r.status_code in (200, 201), r.text[:200])
    req_id = r.json().get("requestId") if r.status_code in (200, 201) else None
    if req_id:
        check("US-03", "admin sees the pending request",
              any(x.get("requestId") == req_id for x in http.get(f"{ID}/role-requests",
                  headers=auth(admin_tok), params={"status": "PENDING"}).json()))
        check("US-03", "admin can approve it",
              http.post(f"{ID}/role-requests/{req_id}/approve", headers=auth(admin_tok)).status_code == 200)

    r = http.post(f"{ID}/users/{dev_id}/roles", headers=auth(admin_tok), json={"role": "DEVELOPER"})
    check("US-04", "admin grants a role", r.status_code in (200, 201), r.text[:200])
    dev_tok = login(dev_n)
    check("US-04", "granted role appears in the new token",
          "DEVELOPER" in http.get(f"{ID}/auth/me", headers=auth(dev_tok)).json()["roles"])
    check("US-04", "non-admin cannot grant roles",
          http.post(f"{ID}/users/{buyer_id}/roles", headers=auth(buyer_tok),
                    json={"role": "ADMIN"}).status_code == 403)
    check("US-04", "admin can revoke a role",
          http.delete(f"{ID}/users/{dev_id}/roles/SUPPORT", headers=auth(admin_tok)).status_code in (200, 204, 404))

    check("US-05", "profile is created for a new user",
          eventually(lambda: http.get(f"{PRF}/profiles/{buyer_id}").status_code == 200))
    r = http.put(f"{PRF}/profiles/me", headers=auth(buyer_tok),
                 json={"displayName": "Buyer One", "avatarUrl": "https://cdn.example/a.png"})
    check("US-05", "user sets name and picture",
          r.status_code == 200 and r.json()["displayName"] == "Buyer One", r.text[:200])

    http.post(f"{PRF}/presence/heartbeat", headers=auth(buyer_tok))
    check("US-08", "online status visible on the profile",
          http.get(f"{PRF}/profiles/{buyer_id}").json()["online"] is True)
    check("US-08", "a user with no heartbeat is offline",
          http.get(f"{PRF}/presence/{friend_id}").json()["online"] is False)

    # ---------------- 1.2 publishing ----------------
    print("\n== Domain 1.2: publishing and revenue share ==")
    title = f"Space Rogue {sfx}"
    gid = http.post(f"{CAT}/games", headers=auth(dev_tok), json={
        "title": title, "description": "A roguelike about deep space salvage.",
        "genre": "action"}).json()["gameId"]
    check("US-09", "developer submits a game", bool(gid))
    check("US-09", "a base user cannot submit a game",
          http.post(f"{CAT}/games", headers=auth(buyer_tok),
                    json={"title": "x", "description": "y"}).status_code == 403)

    check("US-13", "cannot publish before review",
          http.post(f"{CAT}/games/{gid}/publish", headers=auth(admin_tok)).status_code == 409)
    http.post(f"{CAT}/games/{gid}/review/start", headers=auth(admin_tok))
    r = http.post(f"{CAT}/games/{gid}/review/approve", headers=auth(admin_tok),
                  json={"suggestedPriceMinor": 500000, "note": "good"})
    check("US-10", "support reviews and approves", r.status_code == 200, r.text[:200])
    check("US-11", "support's suggested price is recorded",
          http.get(f"{CAT}/games/{gid}").json().get("suggestedPriceMinor") == 500000)
    check("US-12", "only the owning developer may set the price",
          http.post(f"{CAT}/games/{gid}/price", headers=auth(buyer_tok),
                    json={"priceMinor": 1}).status_code == 403)
    r = http.post(f"{CAT}/games/{gid}/price", headers=auth(dev_tok), json={"priceMinor": 450000})
    check("US-12", "developer sets their own final price", r.status_code == 200, r.text[:200])
    r = http.post(f"{CAT}/games/{gid}/publish", headers=auth(admin_tok))
    check("US-13", "support publishes at the developer's price", r.status_code == 200, r.text[:200])
    check("US-13", "published game is visible in the store",
          any(g["gameId"] == gid for g in http.get(f"{CAT}/games", params={"state": "Published", "size": 100}).json()["items"]))

    # ---------------- 1.3 purchase, gift, refund ----------------
    print("\n== Domain 1.3 / 1.7: purchase, gift, refund, wallet ==")
    fund(buyer_id, 5_000_000)
    check("US-34", "wallet reflects a top-up",
          http.get(f"{WAL}/wallets/me", headers=auth(buyer_tok)).json()["balanceMinor"] >= 5_000_000)

    r = http.post(f"{WAL}/giftcards", headers=idem(admin_tok), json={"amountMinor": 250000, "count": 1})
    codes = r.json().get("codes", []) if r.status_code in (200, 201) else []
    if codes:
        before = http.get(f"{WAL}/wallets/me", headers=auth(buyer_tok)).json()["balanceMinor"]
        r = http.post(f"{WAL}/giftcards/redeem", headers=idem(buyer_tok), json={"code": codes[0]})
        check("US-35", "gift card redeems into the wallet", r.status_code == 200, r.text[:200])
        check("US-35", "balance increased by the card value",
              http.get(f"{WAL}/wallets/me", headers=auth(buyer_tok)).json()["balanceMinor"] == before + 250000)
        check("US-35", "the same code cannot be redeemed twice",
              http.post(f"{WAL}/giftcards/redeem", headers=idem(buyer_tok),
                        json={"code": codes[0]}).status_code == 409)

    dev_before = http.get(f"{WAL}/wallets/me", headers=auth(dev_tok)).json()["balanceMinor"]
    r = http.post(f"{ORD}/orders", headers=idem(buyer_tok), json={"gameId": gid})
    check("US-15", "buyer purchases with wallet balance", r.status_code in (200, 201), r.text[:250])
    order_id = r.json()["id"] if r.status_code in (200, 201) else None
    check("US-15", "charged the developer's stated price", r.json().get("totalMinor") == 450000 if order_id else False)
    check("US-14", "developer received exactly 70%",
          eventually(lambda: http.get(f"{WAL}/wallets/me", headers=auth(dev_tok)).json()["balanceMinor"] == dev_before + 315000),
          f"before={dev_before}")
    check("US-15", "game appears in the buyer's library",
          eventually(lambda: any(e["gameId"] == gid for e in http.get(f"{ORD}/library/me", headers=auth(buyer_tok)).json()["items"])))
    check("US-06", "purchase shows on the buyer's profile",
          eventually(lambda: any(g["gameId"] == gid for g in http.get(f"{PRF}/profiles/{buyer_id}").json()["purchasedGames"])))
    check("US-15", "buying the same game twice is refused",
          http.post(f"{ORD}/orders", headers=idem(buyer_tok), json={"gameId": gid}).status_code == 409)

    gift_gid = publish_game(dev_tok, admin_tok, f"Gift Game {sfx}", 100000)
    msg = "Happy birthday, enjoy!"
    r = http.post(f"{ORD}/orders/gift", headers=idem(buyer_tok),
                  json={"gameId": gift_gid, "recipientId": friend_id, "message": msg})
    check("US-16", "user gifts a game to another user", r.status_code in (200, 201), r.text[:250])
    if r.status_code in (200, 201):
        body = r.json()
        check("US-17", "message surcharge is 0.2% of the price",
              body["surchargeMinor"] == 200 and body["totalMinor"] == 100200,
              f"surcharge={body['surchargeMinor']} total={body['totalMinor']}")
    check("US-16", "gift lands in the recipient's library",
          eventually(lambda: any(g["gameId"] == gift_gid for g in http.get(f"{PRF}/profiles/{friend_id}").json()["purchasedGames"])))
    check("US-16", "gift is NOT in the sender's library",
          not any(g["gameId"] == gift_gid for g in http.get(f"{PRF}/profiles/{buyer_id}").json()["purchasedGames"]))
    check("US-16", "cannot gift to yourself",
          http.post(f"{ORD}/orders/gift", headers=idem(buyer_tok),
                    json={"gameId": gid, "recipientId": buyer_id}).status_code == 400)

    friend_tok = login(friend_n)
    check("US-17", "the paid-for message reaches the recipient",
          eventually(lambda: any(msg in n["body"] for n in
                     http.get(f"{NTF}/notifications/me", headers=auth(friend_tok)).json()["items"])))

    no_msg_gid = publish_game(dev_tok, admin_tok, f"No Message {sfx}", 100000)
    r = http.post(f"{ORD}/orders/gift", headers=idem(buyer_tok),
                  json={"gameId": no_msg_gid, "recipientId": friend_id})
    check("US-17", "no message means no surcharge",
          r.status_code in (200, 201) and r.json()["surchargeMinor"] == 0, r.text[:200])

    # ---------------- 1.4 reviews ----------------
    print("\n== Domain 1.4: reviews ==")
    check("US-20", "a non-owner cannot review",
          http.post(f"{REV}/games/{gid}/reviews", headers=auth(friend_tok),
                    json={"verdict": "LIKE", "text": "I have not bought this game."}).status_code == 403)
    check("US-19", "verdict is mandatory and constrained",
          http.post(f"{REV}/games/{gid}/reviews", headers=auth(buyer_tok),
                    json={"verdict": "MAYBE", "text": "a long enough explanation"}).status_code == 400)
    check("US-19", "explanatory text is mandatory",
          http.post(f"{REV}/games/{gid}/reviews", headers=auth(buyer_tok),
                    json={"verdict": "LIKE", "text": ""}).status_code == 400)
    r = http.post(f"{REV}/games/{gid}/reviews", headers=auth(buyer_tok),
                  json={"verdict": "LIKE", "text": "Superb pacing and a fair economy."})
    check("US-19", "owner posts a like/dislike review with text", r.status_code == 201, r.text[:250])
    review_id = r.json()["reviewId"] if r.status_code == 201 else None
    check("US-19", "the same user cannot review twice",
          http.post(f"{REV}/games/{gid}/reviews", headers=auth(buyer_tok),
                    json={"verdict": "LIKE", "text": "another attempt entirely"}).status_code == 409)

    r = http.get(f"{REV}/games/{gid}/reviews")
    check("US-21", "anyone can read a game's reviews",
          r.status_code == 200 and r.json()["total"] >= 1, r.text[:250])
    r = http.get(f"{REV}/games/{gid}/reviews/summary")
    check("US-21", "review summary reports the verdict split",
          r.status_code == 200 and r.json()["likes"] >= 1, r.text[:200])

    if review_id:
        r = http.post(f"{REV}/reviews/{review_id}/reactions", headers=auth(friend_tok), json={"emoji": "🔥"})
        check("US-22", "another user reacts with an emoji",
              r.status_code == 200 and r.json()["reactionCount"] == 1, r.text[:250])
        r = http.post(f"{REV}/reviews/{review_id}/reactions", headers=auth(friend_tok), json={"emoji": "👍"})
        check("US-22", "reacting again replaces, never stacks",
              r.json()["reactionCount"] == 1, r.text[:200])
        check("US-22", "text is rejected as a reaction",
              http.post(f"{REV}/reviews/{review_id}/reactions", headers=auth(friend_tok),
                        json={"emoji": "LGTM"}).status_code == 400)

    # ---------------- 1.6 forum ----------------
    print("\n== Domain 1.6: forum ==")
    check("US-29", "every published game has a forum",
          eventually(lambda: http.get(f"{FRM}/boards/{gid}").status_code == 200))
    r = http.post(f"{FRM}/boards/{gid}/posts", headers=auth(buyer_tok), json={
        "title": "Surviving the derelict freighter",
        "body": "Salvage the reactor before the nebula jump.",
        "mediaUrls": ["https://cdn.example/clip.png"]})
    check("US-30", "user posts with media", r.status_code == 201, r.text[:250])
    post_id = r.json()["postId"] if r.status_code == 201 else None
    check("US-30", "unsafe media URLs are rejected",
          http.post(f"{FRM}/boards/{gid}/posts", headers=auth(buyer_tok),
                    json={"title": "bad", "body": "x", "mediaUrls": ["javascript:alert(1)"]}).status_code == 400)
    if post_id:
        check("US-31", "user comments on a post",
              http.post(f"{FRM}/posts/{post_id}/comments", headers=auth(friend_tok),
                        json={"body": "This worked, thanks!"}).status_code == 201)
        r = http.post(f"{FRM}/posts/{post_id}/reactions", headers=auth(friend_tok), json={"emoji": "🔥"})
        check("US-32", "user reacts to a post with emoji",
              r.status_code == 200 and r.json()["reactionCount"] == 1, r.text[:200])
        r = http.get(f"{FRM}/boards/{gid}/posts", params={"q": "derelict"})
        check("US-33", "user searches posts within a game's forum",
              r.status_code == 200 and r.json()["total"] >= 1, r.text[:200])
        check("US-07", "top posts appear on the author's profile",
              eventually(lambda: any(p["postId"] == post_id for p in
                         http.get(f"{PRF}/profiles/{buyer_id}").json()["topPosts"])))

    # ---------------- 1.5 marketplace ----------------
    print("\n== Domain 1.5: item marketplace ==")
    r = http.post(f"{TRD}/games/{gid}/items", headers=auth(dev_tok),
                  json={"name": f"Plasma Cutter {sfx}", "description": "A salvage tool"})
    check("US-23", "developer defines an in-app item", r.status_code in (200, 201), r.text[:250])
    item_id = r.json().get("itemId") or r.json().get("id") if r.status_code in (200, 201) else None
    check("US-23", "a base user cannot define items",
          http.post(f"{TRD}/games/{gid}/items", headers=auth(buyer_tok),
                    json={"name": "x"}).status_code == 403)

    if item_id:
        r = http.post(f"{TRD}/items/{item_id}/grants", headers=auth(dev_tok), json={
            "recipientMode": "EXPLICIT", "userIds": [buyer_id, friend_id],
            "quantityMode": "FIXED", "quantity": 5})
        check("US-24", "developer distributes items to chosen players",
              r.status_code in (200, 201), r.text[:250])
        r = http.post(f"{TRD}/items/{item_id}/grants", headers=auth(dev_tok), json={
            "recipientMode": "RANDOM", "userCount": 2,
            "quantityMode": "RANDOM", "minQuantity": 1, "maxQuantity": 3})
        check("US-24", "developer distributes items randomly",
              r.status_code in (200, 201), r.text[:250])
        check("US-24", "granted items show in the inventory",
              eventually(lambda: any(i.get("itemId") == item_id for i in
                         _as_list(http.get(f"{TRD}/inventory/me", headers=auth(buyer_tok)).json()))))

        fund(friend_id, 5_000_000)
        r = http.post(f"{TRD}/orders/sell", headers=auth(buyer_tok),
                      json={"itemId": item_id, "priceMinor": 1000, "quantity": 1})
        check("US-26", "owner creates a sell order", r.status_code in (200, 201), r.text[:250])
        r = http.post(f"{TRD}/orders/buy", headers=auth(friend_tok),
                      json={"itemId": item_id, "priceMinor": 1500, "quantity": 1})
        check("US-25", "user creates a buy order at their own price",
              r.status_code in (200, 201), r.text[:250])

        r = http.post(f"{TRD}/internal/run-match-cycle", headers=auth(admin_tok))
        check("US-27", "matching cycle runs", r.status_code in (200, 201), r.text[:250])
        def settled():
            trades = http.get(f"{TRD}/trades", headers=auth(admin_tok), params={"itemId": item_id}).json()
            return any(t.get("status") == "SETTLED" for t in _as_list(trades))
        check("US-27", "buy above sell matches at the SELLER's price",
              eventually(settled, 30),
              str(http.get(f"{TRD}/trades", headers=auth(admin_tok), params={"itemId": item_id}).text)[:300])
        tlist = _as_list(http.get(f"{TRD}/trades", headers=auth(admin_tok), params={"itemId": item_id}).json())
        if tlist:
            check("US-27", "settled at 1000 (seller's price), not 1500 (buyer's bid)",
                  tlist[0].get("priceMinor") == 1000, str(tlist[0])[:200])
        check("US-28", "item ownership transferred to the buyer",
              eventually(lambda: any(i.get("itemId") == item_id for i in
                         _as_list(http.get(f"{TRD}/inventory/me", headers=auth(friend_tok)).json()))))

    # ---------------- 1.8 festivals ----------------
    print("\n== Domain 1.8: festivals ==")
    fest_gid = publish_game(dev_tok, admin_tok, f"Festival Game {sfx}", 200000)
    now = time.time()
    from datetime import datetime, timedelta, timezone as tz
    starts = (datetime.now(tz.utc) - timedelta(minutes=1)).isoformat()
    ends = (datetime.now(tz.utc) + timedelta(days=1)).isoformat()
    r = http.post(f"{FES}/festivals", headers=auth(admin_tok), json={
        "name": f"Summer Sale {sfx}", "description": "Discounts",
        "startsAt": starts, "endsAt": ends})
    check("US-37", "platform creates a festival", r.status_code in (200, 201), r.text[:250])
    fid = r.json().get("festivalId") or r.json().get("id") if r.status_code in (200, 201) else None

    if fid:
        r = http.post(f"{FES}/festivals/{fid}/entries", headers=auth(admin_tok),
                      json={"gameId": fest_gid, "discountPercent": 50})
        check("US-37", "platform adds a game with a discount", r.status_code in (200, 201), r.text[:250])
        r = http.get(f"{FES}/festivals/entries/pending", headers=auth(dev_tok))
        check("US-38", "developer sees the pending approval", r.status_code == 200, r.text[:200])
        r = http.post(f"{FES}/festivals/{fid}/entries/{fest_gid}/approve", headers=auth(dev_tok))
        check("US-38", "developer approves participation", r.status_code in (200, 201), r.text[:250])
        http.post(f"{FES}/internal/festivals/{fid}/activate", headers=auth(admin_tok))
        check("US-39", "discount reaches the catalog price",
              eventually(lambda: http.get(f"{CAT}/games/{fest_gid}/effective-price").json()["discountPercent"] == 50, 30),
              http.get(f"{CAT}/games/{fest_gid}/effective-price").text[:200])
        eff = http.get(f"{CAT}/games/{fest_gid}/effective-price").json()
        check("US-39", "discounted price is half the base",
              eff["effectivePriceMinor"] == 100000, str(eff)[:200])
        r = http.post(f"{ORD}/orders", headers=idem(friend_tok), json={"gameId": fest_gid})
        check("US-39", "user buys at the discounted price",
              r.status_code in (200, 201) and r.json()["totalMinor"] == 100000, r.text[:250])
        check("US-39", "active festivals are browsable",
              http.get(f"{FES}/festivals", params={"status": "ACTIVE"}).status_code == 200)

    # ---------------- refunds (US-18 / US-36) ----------------
    print("\n== Domain 1.7: refunds ==")
    if order_id:
        bal_before = http.get(f"{WAL}/wallets/me", headers=auth(buyer_tok)).json()["balanceMinor"]
        r = http.post(f"{ORD}/orders/{order_id}/refund", headers=auth(buyer_tok))
        check("US-18", "refund within 12 hours succeeds", r.status_code == 200, r.text[:250])
        check("US-18", "money returns to the buyer's wallet",
              eventually(lambda: http.get(f"{WAL}/wallets/me", headers=auth(buyer_tok)).json()["balanceMinor"] == bal_before + 450000),
              f"before={bal_before}")
        check("US-36", "ledger records the reversal",
              any("REFUND" in str(e.get("reason", "")).upper() or int(e.get("amountMinor", 0)) == 450000
                  for e in _as_list(http.get(f"{WAL}/wallets/me/ledger", headers=auth(buyer_tok)).json())))
        check("US-18", "refunded game leaves the library",
              eventually(lambda: not any(e["gameId"] == gid for e in
                         http.get(f"{ORD}/library/me", headers=auth(buyer_tok)).json()["items"])))
        check("US-18", "refunding twice is refused",
              http.post(f"{ORD}/orders/{order_id}/refund", headers=auth(buyer_tok)).status_code == 409)

    # ---------------- bonus ----------------
    print("\n== Bonus feature ==")
    check("BONUS", "achievements unlocked from real activity",
          eventually(lambda: http.get(f"{ACH}/{buyer_id}").json()["unlockedCount"] >= 1))
    check("BONUS", "badges surface on the profile",
          http.get(f"{PRF}/profiles/{buyer_id}").json()["achievements"]["unlockedCount"] >= 1)

    # ---------------- report ----------------
    print("\n" + "=" * 70)
    passed = sum(1 for v in RESULTS.values() for _, ok, _ in v if ok)
    failed = [(us, n, d) for us, v in RESULTS.items() for n, ok, d in v if not ok]
    stories = sorted(RESULTS)
    broken = sorted({us for us, _, _ in failed})
    print(f"checks: {passed} passed, {len(failed)} failed")
    print(f"user stories covered: {len(stories)}")
    if broken:
        print(f"stories with failures: {', '.join(broken)}")
        for us, n, d in failed:
            print(f"  [{us}] {n}\n      {d[:200]}")
    else:
        print("ALL COVERED USER STORIES PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
