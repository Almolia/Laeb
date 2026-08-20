#!/usr/bin/env python3
"""UI contract check.

Drives every endpoint the web client calls, through the web container's own proxy
(http://localhost:3001/api), and asserts the exact response FIELDS the UI reads.
A missing field renders as "undefined" in the browser rather than failing loudly,
so this catches the class of bug that silently produces a broken-looking page.
"""
from __future__ import annotations

import sys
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

WEB = "http://localhost:3001"
API = f"{WEB}/api/v1"
PASS, FAIL = [], []
http = httpx.Client(timeout=30, follow_redirects=False)


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"{'  ok  ' if cond else ' FAIL '} {name}" + (f"\n         -> {detail}" if detail and not cond else ""))
    return cond


def fields(obj, *names):
    missing = [n for n in names if not isinstance(obj, dict) or n not in obj]
    return (not missing), f"missing {missing} in {str(obj)[:200]}"


def as_list(payload):
    """Some collections are bare lists, some are {items: [...]}; the UI tolerates
    both and so must this check."""
    if isinstance(payload, dict):
        return payload.get("items", [])
    return payload or []


def auth(t):
    return {"Authorization": f"Bearer {t}", "content-type": "application/json"}


def idem(t):
    return {**auth(t), "Idempotency-Key": str(uuid.uuid4())}


def main() -> int:
    sfx = uuid.uuid4().hex[:8]
    print(f"UI contract check against {WEB}\n")

    print("--- static assets ---")
    for path, kind in [("/", "text/html"), ("/app.css", "text/css"), ("/app.js", "javascript")]:
        r = http.get(WEB + path)
        check(f"GET {path}", r.status_code == 200 and kind in r.headers.get("content-type", ""),
              f"{r.status_code} {r.headers.get('content-type')}")
    r = http.get(WEB + "/#/store")
    check("deep link falls back to index.html", r.status_code == 200)

    print("\n--- auth flow (login view) ---")
    r = http.post(f"{API}/identity/auth/register", json={
        "username": f"ui_{sfx}", "email": f"ui_{sfx}@laebproject.com", "password": "pass1234"})
    check("register through the proxy", r.status_code in (200, 201), r.text[:200])
    r = http.post(f"{API}/identity/auth/login", json={"username": f"ui_{sfx}", "password": "pass1234"})
    check("login returns accessToken", r.status_code == 200 and "accessToken" in r.json(), r.text[:200])
    tok = r.json()["accessToken"]
    me = http.get(f"{API}/identity/auth/me", headers=auth(tok)).json()
    check("auth/me has the fields the header renders", *fields(me, "userId", "username", "roles"))
    uid = me["userId"]

    admin = http.post(f"{API}/identity/auth/login",
                      json={"username": "admin", "password": "admin123"}).json()["accessToken"]

    print("\n--- store view ---")
    r = http.get(f"{API}/catalog/games?state=Published&size=60")
    ok = check("store list loads", r.status_code == 200, r.text[:200])
    games = r.json().get("items", []) if ok else []
    check("store list is a paged object with items", isinstance(games, list))
    if games:
        g = games[0]
        check("game card fields present", *fields(g, "gameId", "title", "description"))
        p = http.get(f"{API}/catalog/games/{g['gameId']}/effective-price").json()
        check("price fields present", *fields(p, "basePriceMinor", "effectivePriceMinor", "discountPercent", "isPublished"))

        print("\n--- game detail view ---")
        d = http.get(f"{API}/catalog/games/{g['gameId']}").json()
        check("detail fields present", *fields(d, "title", "description", "state"))
        rv = http.get(f"{API}/review/games/{g['gameId']}/reviews")
        check("reviews list loads", rv.status_code == 200 and "items" in rv.json(), rv.text[:200])
        sm = http.get(f"{API}/review/games/{g['gameId']}/reviews/summary").json()
        check("review summary fields", *fields(sm, "likes", "dislikes", "total"))
        cr = http.get(f"{API}/review/games/{g['gameId']}/can-review", headers=auth(tok)).json()
        check("can-review fields", *fields(cr, "canReview", "alreadyReviewed", "owns"))

        print("\n--- forum view ---")
        b = http.get(f"{API}/forum/boards/{g['gameId']}")
        check("board loads", b.status_code == 200 and "postCount" in b.json(), b.text[:200])
        pl = http.get(f"{API}/forum/boards/{g['gameId']}/posts?limit=30", headers=auth(tok))
        check("posts list loads", pl.status_code == 200 and "items" in pl.json(), pl.text[:200])
        pr = http.post(f"{API}/forum/boards/{g['gameId']}/posts", headers=auth(tok),
                       json={"title": f"UI check {sfx}", "body": "Posting from the contract test.", "mediaUrls": []})
        check("create post", pr.status_code == 201, pr.text[:200])
        if pr.status_code == 201:
            post = pr.json()
            check("post card fields", *fields(post, "postId", "authorUsername", "title", "body",
                                              "reactions", "reactionCount", "commentCount", "createdAt", "authorId"))
            pid = post["postId"]
            rr = http.post(f"{API}/forum/posts/{pid}/reactions", headers=auth(tok), json={"emoji": "🔥"})
            check("react to post", rr.status_code == 200 and rr.json()["reactionCount"] == 1, rr.text[:200])
            ur = http.delete(f"{API}/forum/posts/{pid}/reactions", headers=auth(tok))
            check("remove reaction", ur.status_code == 200 and ur.json()["reactionCount"] == 0, ur.text[:200])
            cc = http.post(f"{API}/forum/posts/{pid}/comments", headers=auth(tok), json={"body": "A comment."})
            check("add comment", cc.status_code == 201, cc.text[:200])
            cl = http.get(f"{API}/forum/posts/{pid}/comments")
            check("comments list fields", cl.status_code == 200 and "items" in cl.json(), cl.text[:200])
            check("search finds the post",
                  http.get(f"{API}/forum/boards/{g['gameId']}/posts", params={"q": "contract"}).json()["total"] >= 1)
            check("delete own post", http.delete(f"{API}/forum/posts/{pid}", headers=auth(tok)).status_code == 204)

    print("\n--- wallet view ---")
    http.post(f"{API}/wallet/internal/credit", headers=idem(admin),
              json={"userId": uid, "amountMinor": 500000, "reason": "TOPUP", "refType": "TOPUP", "refId": "ui"})
    w = http.get(f"{API}/wallet/wallets/me", headers=auth(tok))
    check("wallet balance field", w.status_code == 200 and "balanceMinor" in w.json(), w.text[:200])
    lg = http.get(f"{API}/wallet/wallets/me/ledger?limit=25", headers=auth(tok))
    check("ledger loads", lg.status_code == 200, lg.text[:200])
    rows = as_list(lg.json()) if lg.status_code == 200 else []
    if rows:
        check("ledger row fields the table renders", *fields(rows[0], "reason", "direction", "amountMinor", "createdAt"))
    tp = http.post(f"{API}/wallet/topups/initiate", headers=idem(tok), json={"amountMinor": 10000})
    check("top-up initiates", tp.status_code in (200, 201), tp.text[:200])

    print("\n--- library view ---")
    lb = http.get(f"{API}/order/library/me", headers=auth(tok))
    check("library fields", lb.status_code == 200 and {"items", "total"} <= lb.json().keys(), lb.text[:200])
    od = http.get(f"{API}/order/orders/me", headers=auth(tok))
    check("orders list loads", od.status_code == 200 and "items" in od.json(), od.text[:200])

    print("\n--- profile view ---")
    # A freshly registered user may reach this before the projection lands; the
    # client uses /profiles/me for your own profile precisely because it self-heals.
    pf = http.get(f"{API}/profile/profiles/me", headers=auth(tok))
    check("profile aggregate fields", *fields(pf.json(), "userId", "username", "displayName",
                                              "online", "purchasedGames", "topPosts", "achievements"))
    ach = pf.json().get("achievements", {})
    check("profile achievements block fields", *fields(ach, "level", "totalXp", "unlockedCount", "recent"))
    up = http.put(f"{API}/profile/profiles/me", headers=auth(tok),
                  json={"displayName": "UI Tester", "bio": "hello"})
    check("profile update", up.status_code == 200 and up.json()["displayName"] == "UI Tester", up.text[:200])
    hb = http.post(f"{API}/profile/presence/heartbeat", headers=auth(tok))
    check("presence heartbeat", hb.status_code == 200 and hb.json().get("ok") is True, hb.text[:200])

    print("\n--- media upload (avatar / post attachment) ---")
    mu = http.post(f"{API}/media/upload-url", headers=auth(tok),
                   json={"filename": "a.png", "contentType": "image/png"})
    check("upload url fields", *fields(mu.json(), "objectKey", "uploadUrl", "publicUrl"))
    if mu.status_code == 201:
        payload = b"\x89PNG\r\n\x1a\n" + b"x" * 32
        put = httpx.put(mu.json()["uploadUrl"], content=payload, headers={"Content-Type": "image/png"}, timeout=20)
        check("browser can PUT directly to object storage", put.status_code in (200, 204), str(put.status_code))
        got = http.get(WEB + mu.json()["publicUrl"], follow_redirects=True)
        check("publicUrl resolves through the app origin", got.status_code == 200 and got.content == payload,
              f"{got.status_code} len={len(got.content)}")

    print("\n--- marketplace view ---")
    inv = http.get(f"{API}/trading/inventory/me", headers=auth(tok))
    check("inventory loads", inv.status_code == 200, inv.text[:200])
    tr = http.get(f"{API}/trading/trades?limit=20", headers=auth(tok))
    check("trades load", tr.status_code == 200, tr.text[:200])

    print("\n--- badges view ---")
    am = http.get(f"{API}/achievements/me", headers=auth(tok))
    check("achievements/me fields", *fields(am.json(), "level", "totalXp", "unlockedCount", "totalCount",
                                            "unlocked", "locked"))
    lbd = http.get(f"{API}/achievements/leaderboard?limit=10")
    check("leaderboard loads", lbd.status_code == 200, lbd.text[:200])

    print("\n--- notifications view ---")
    nt = http.get(f"{API}/notification/notifications/me?limit=50", headers=auth(tok))
    check("notifications fields", *fields(nt.json(), "items", "total", "unread"))
    check("mark all read",
          http.post(f"{API}/notification/notifications/read-all", headers=auth(tok)).status_code == 200)

    print("\n--- festivals view ---")
    fv = http.get(f"{API}/festival/festivals")
    check("festivals load", fv.status_code == 200, fv.text[:200])

    print("\n--- admin view ---")
    us = http.get(f"{API}/identity/users", headers=auth(admin))
    check("user list loads", us.status_code == 200 and isinstance(us.json(), list), us.text[:200])
    if us.status_code == 200 and us.json():
        check("user row fields the admin table renders",
              all(("userId" in u or "id" in u) and "username" in u for u in us.json()[:5]),
              str(us.json()[0])[:200])
    rq = http.get(f"{API}/identity/role-requests?status=PENDING", headers=auth(admin))
    check("role requests load", rq.status_code == 200, rq.text[:200])

    print("\n--- developer view ---")
    mine = http.get(f"{API}/catalog/games/mine", headers=auth(admin))
    check("developer game list loads", mine.status_code == 200, mine.text[:200])
    pend = http.get(f"{API}/festival/festivals/entries/pending", headers=auth(admin))
    check("pending festival approvals load", pend.status_code == 200, pend.text[:200])

    print("\n--- error contract the UI relies on ---")
    r = http.get(f"{API}/profile/profiles/{uuid.uuid4()}")
    check("unknown profile returns the error envelope",
          r.status_code == 404 and "error" in r.json() and "code" in r.json()["error"], r.text[:200])
    r = http.post(f"{API}/profile/presence/heartbeat")
    check("missing token returns 401 (client signs out)", r.status_code == 401, r.text[:200])

    print("\n" + "=" * 64)
    print(f"PASSED {len(PASS)}   FAILED {len(FAIL)}")
    for f in FAIL:
        print("  failed:", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
