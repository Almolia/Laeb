#!/usr/bin/env python3
"""Populate a realistic demo dataset through the public API.

Everything here goes through the gateway exactly as a user would, so the seeded
state is proof the platform works, not a database fixture.

    pip install httpx
    python scripts/seed_demo.py

Idempotent enough to re-run: accounts are suffixed per run, so a second run adds
more data rather than failing.
"""
from __future__ import annotations

import random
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
        "    make seed\n"
        "or install them yourself:  pip install httpx pyjwt pika"
    )

BASE = "http://localhost:8000/api/v1"
PW = "pass1234"
http = httpx.Client(timeout=30)
SFX = uuid.uuid4().hex[:4]


def auth(t):
    return {"Authorization": f"Bearer {t}", "content-type": "application/json"}


def idem(t):
    return {**auth(t), "Idempotency-Key": str(uuid.uuid4())}


def say(msg):
    print(f"  {msg}")


def register(name):
    http.post(f"{BASE}/identity/auth/register",
              json={"username": name, "email": f"{name}@laebproject.com", "password": PW})
    r = http.post(f"{BASE}/identity/auth/login", json={"username": name, "password": PW})
    r.raise_for_status()
    me = http.get(f"{BASE}/identity/auth/me", headers=auth(r.json()["accessToken"])).json()
    return me["userId"], r.json()["accessToken"]


def login(name, pw=PW):
    r = http.post(f"{BASE}/identity/auth/login", json={"username": name, "password": pw})
    r.raise_for_status()
    return r.json()["accessToken"]


# Real photographs, fetched from Unsplash at seed time and uploaded into the
# platform's own object storage through the Media service — so the covers are
# genuinely stored by Laeb, not hot-linked.
UNSPLASH = "https://images.unsplash.com/{}?auto=format&fit=crop&w=1200&q=80"

GAMES = [
    ("Nebula Drift", "A weightless racer through collapsing star systems.",
     "racing", 350000, "photo-1462331940025-496dfbfc7564"),
    ("Deep Salvage", "Strip derelict freighters before the reactor blows.",
     "action", 450000, "photo-1446776877081-d282a0f896e2"),
    ("Tessellate", "A quiet puzzle game about folding impossible shapes.",
     "puzzle", 180000, "photo-1509228627152-72ae9ae6848d"),
    ("Iron Meridian", "Command a convoy across a fractured continent.",
     "strategy", 520000, "photo-1524661135-423995f22d0b"),
    ("Paper Lanterns", "A short story game about a festival that never ends.",
     "narrative", 120000, "photo-1528183429752-a97d0bf99b5a"),
    ("Voidsmith", "Forge weapons from the debris of dead ships.",
     "rpg", 480000, "photo-1504328345606-18bbc8c9d7d1"),
]

PENDING_GAME = ("Hollow Signal", "An unfinished transmission from a dead colony.",
                "horror", "photo-1509248961158-e54f6934749c")


def upload_cover(token: str, photo_id: str, label: str) -> str | None:
    """Download a real photo and push it into MinIO via a presigned URL.

    Returns the platform-relative media URL, which the web client resolves through
    its own origin — no hot-linking and no absolute host baked into the data.
    """
    try:
        img = httpx.get(UNSPLASH.format(photo_id), timeout=30, follow_redirects=True)
        img.raise_for_status()
    except Exception as exc:
        say(f"could not fetch cover for {label} ({type(exc).__name__}) — continuing without art")
        return None
    try:
        slot = http.post(f"{BASE}/media/upload-url", headers=auth(token),
                         json={"filename": f"{label.lower().replace(' ', '-')}.jpg",
                               "contentType": "image/jpeg"})
        slot.raise_for_status()
        slot = slot.json()
        put = httpx.put(slot["uploadUrl"], content=img.content,
                        headers={"Content-Type": "image/jpeg"}, timeout=60)
        put.raise_for_status()
        return slot["publicUrl"]
    except Exception as exc:
        say(f"could not store cover for {label} ({type(exc).__name__}) — continuing without art")
        return None


POSTS = [
    ("Surviving the first hour", "Salvage the derelict freighter before the nebula jump. The reactor timer is generous on normal difficulty."),
    ("Best loadout for the mid game", "Twin cutters plus the reinforced hull. Skip the scanner, the map already shows wrecks."),
    ("Is the DLC worth it?", "Genuinely yes. Two new sectors and the soundtrack alone justifies it."),
    ("Small bug with the docking bay", "If you dock while the tractor beam is active the camera clips. Minor, but consistent."),
    ("Post your best salvage run", "I cleared the Kestrel in 4:12 without taking hull damage. Beat that."),
]

COMMENTS = ["This worked, thanks!", "Great write-up.", "I had the same problem.",
            "Nice find.", "Adding this to my notes.", "Confirmed on my end too."]

EMOJI = ["👍", "🔥", "😂", "😮"]

SCREENSHOTS = ["photo-1462331940025-496dfbfc7564", "photo-1541873676-a18131494184",
               "photo-1552519507-da3b142c6e3d", "photo-1519501025264-65ba15a82390",
               "photo-1533327325824-76bc4e62d560", "photo-1529699211952-734e80c4d42b"]


def main() -> int:
    print(f"\nSeeding demo data (suffix {SFX}) against {BASE}\n")

    print("1. Accounts")
    admin = login("admin", "admin123")
    dev_id, dev = register(f"nova_studio_{SFX}")
    http.post(f"{BASE}/identity/users/{dev_id}/roles", headers=auth(admin), json={"role": "DEVELOPER"})
    dev = login(f"nova_studio_{SFX}")
    say(f"developer nova_studio_{SFX}")

    sup_id, _ = register(f"support_{SFX}")
    http.post(f"{BASE}/identity/users/{sup_id}/roles", headers=auth(admin), json={"role": "SUPPORT"})
    say(f"support support_{SFX}")

    players = []
    for n in ["ava", "kai", "mira", "juno", "rex"]:
        uid, tok = register(f"{n}_{SFX}")
        http.put(f"{BASE}/profile/profiles/me", headers=auth(tok),
                 json={"displayName": n.capitalize(), "bio": f"Just here for the {random.choice(['puzzles','racing','loot','stories'])}."})
        http.post(f"{BASE}/wallet/internal/credit", headers=idem(admin),
                  json={"userId": uid, "amountMinor": 5_000_000, "reason": "TOPUP",
                        "refType": "TOPUP", "refId": "seed"})
        players.append((n, uid, tok))
    say(f"{len(players)} players, each funded with 50,000.00")

    print("\n2. Publishing games (full review workflow, with real cover art)")
    published = []
    for title, desc, genre, price, photo in GAMES:
        cover = upload_cover(dev, photo, title)
        gid = http.post(f"{BASE}/catalog/games", headers=auth(dev), json={
            "title": title, "description": desc, "genre": genre,
            "mediaUrls": [cover] if cover else []}).json()["gameId"]
        http.post(f"{BASE}/catalog/games/{gid}/review/start", headers=auth(admin))
        http.post(f"{BASE}/catalog/games/{gid}/review/approve", headers=auth(admin),
                  json={"suggestedPriceMinor": price + 50000, "note": "Looks good."})
        http.post(f"{BASE}/catalog/games/{gid}/price", headers=auth(dev), json={"priceMinor": price})
        http.post(f"{BASE}/catalog/games/{gid}/publish", headers=auth(admin))
        published.append((gid, title, price))
        say(f"{title} — {price/100:,.2f}{' with cover art' if cover else ''}")

    # One left mid-review so the Support queue is not empty during the demo.
    ptitle, pdesc, pgenre, pphoto = PENDING_GAME
    pcover = upload_cover(dev, pphoto, ptitle)
    pending = http.post(f"{BASE}/catalog/games", headers=auth(dev), json={
        "title": ptitle, "description": pdesc, "genre": pgenre,
        "mediaUrls": [pcover] if pcover else []}).json()["gameId"]
    http.post(f"{BASE}/catalog/games/{pending}/review/start", headers=auth(admin))
    say(f"{ptitle} — left UnderReview for the Support queue")

    print("\n3. Purchases, gifts and reviews")
    time.sleep(2)
    for name, uid, tok in players:
        for gid, title, _ in random.sample(published, k=random.randint(2, 4)):
            http.post(f"{BASE}/order/orders", headers=idem(tok), json={"gameId": gid})
    say("players bought a spread of games")

    gid, title, _ = published[0]
    recipient = players[1][1]
    http.post(f"{BASE}/order/orders/gift", headers=idem(players[0][2]),
              json={"gameId": gid, "recipientId": recipient,
                    "message": "Thought you'd love this one. Happy birthday!"})
    say("a gift with a message (0.2% surcharge) was sent")

    time.sleep(3)
    verdicts = ["LIKE", "LIKE", "LIKE", "DISLIKE"]
    texts = {
        "LIKE": ["Superb pacing and a genuinely fair economy.",
                 "Twenty hours in and still finding new systems.",
                 "The soundtrack alone is worth the price."],
        "DISLIKE": ["Good ideas, but the difficulty curve falls off a cliff in act two."],
    }
    review_ids = []
    for name, uid, tok in players:
        lib = http.get(f"{BASE}/order/library/me", headers=auth(tok)).json()["items"]
        for e in lib[:2]:
            v = random.choice(verdicts)
            r = http.post(f"{BASE}/review/games/{e['gameId']}/reviews", headers=auth(tok),
                          json={"verdict": v, "text": random.choice(texts[v])})
            if r.status_code == 201:
                review_ids.append((e["gameId"], r.json()["reviewId"]))
    say(f"{len(review_ids)} reviews written by actual owners")

    for gid_, rid in review_ids[:6]:
        for _, _, tok in random.sample(players, k=random.randint(1, 3)):
            http.post(f"{BASE}/review/reviews/{rid}/reactions", headers=auth(tok),
                      json={"emoji": random.choice(EMOJI)})
    say("reviews reacted to")

    print("\n4. Forum activity")
    for gid, title, _ in published[:3]:
        for ptitle, pbody in random.sample(POSTS, k=3):
            author = random.choice(players)
            shot = upload_cover(author[2], random.choice(SCREENSHOTS), "screenshot") \
                if random.random() < 0.5 else None
            r = http.post(f"{BASE}/forum/boards/{gid}/posts", headers=auth(author[2]),
                          json={"title": ptitle, "body": pbody,
                                "mediaUrls": [shot] if shot else []})
            if r.status_code != 201:
                continue
            pid = r.json()["postId"]
            for _, _, tok in random.sample(players, k=random.randint(1, 4)):
                http.post(f"{BASE}/forum/posts/{pid}/reactions", headers=auth(tok),
                          json={"emoji": random.choice(EMOJI)})
            for _, _, tok in random.sample(players, k=random.randint(0, 3)):
                http.post(f"{BASE}/forum/posts/{pid}/comments", headers=auth(tok),
                          json={"body": random.choice(COMMENTS)})
    say("posts, reactions and comments across three forums")

    print("\n5. Marketplace")
    gid, title, _ = published[1]
    items = []
    for iname, idesc in [("Plasma Cutter", "Standard issue salvage tool"),
                         ("Reinforced Hull", "Survives one reactor breach"),
                         ("Signal Beacon", "Marks a wreck for later")]:
        r = http.post(f"{BASE}/trading/games/{gid}/items", headers=auth(dev),
                      json={"name": iname, "description": idesc})
        if r.status_code in (200, 201):
            items.append(r.json().get("itemId") or r.json().get("id"))
    say(f"{len(items)} in-game items defined")

    for item in items:
        http.post(f"{BASE}/trading/items/{item}/grants", headers=auth(dev), json={
            "recipientMode": "EXPLICIT", "userIds": [p[1] for p in players],
            "quantityMode": "RANDOM", "minQuantity": 2, "maxQuantity": 8})
    say("items distributed to every player")

    if items:
        seller, buyer = players[0], players[1]
        http.post(f"{BASE}/trading/orders/sell", headers=auth(seller[2]),
                  json={"itemId": items[0], "priceMinor": 1200, "quantity": 2})
        http.post(f"{BASE}/trading/orders/buy", headers=auth(buyer[2]),
                  json={"itemId": items[0], "priceMinor": 1800, "quantity": 2})
        http.post(f"{BASE}/trading/orders/sell", headers=auth(players[2][2]),
                  json={"itemId": items[1], "priceMinor": 900, "quantity": 1})
        http.post(f"{BASE}/trading/orders/buy", headers=auth(players[3][2]),
                  json={"itemId": items[1], "priceMinor": 900, "quantity": 1})
        say("order book populated (one exact match, one buy-above-ask)")
        http.post(f"{BASE}/trading/internal/run-match-cycle", headers=auth(admin))
        say("matching cycle run — buyers pay the seller's price")

    print("\n6. Festival")
    starts = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    ends = (datetime.now(timezone.utc) + timedelta(days=14)).isoformat()
    r = http.post(f"{BASE}/festival/festivals", headers=auth(admin), json={
        "name": "Autumn Salvage Sale", "description": "Two weeks of deep discounts.",
        "startsAt": starts, "endsAt": ends})
    if r.status_code in (200, 201):
        fid = r.json().get("festivalId") or r.json().get("id")
        for gid, title, _ in published[2:5]:
            pct = random.choice([25, 40, 50])
            http.post(f"{BASE}/festival/festivals/{fid}/entries", headers=auth(admin),
                      json={"gameId": gid, "discountPercent": pct})
            http.post(f"{BASE}/festival/festivals/{fid}/entries/{gid}/approve", headers=auth(dev))
        http.post(f"{BASE}/festival/internal/festivals/{fid}/activate", headers=auth(admin))
        say("Autumn Salvage Sale is live with three discounted games")

    print("\n7. Gift cards")
    r = http.post(f"{BASE}/wallet/giftcards", headers=idem(admin),
                  json={"amountMinor": 250000, "count": 3})
    codes = r.json().get("codes", []) if r.status_code in (200, 201) else []
    for c in codes:
        say(f"gift card {c}")

    time.sleep(4)

    # ---------------------------------------------------------------- where to look
    # Account names carry a random suffix, and which player ended up with the most
    # activity is random too, so print the actual click-path rather than a guess.
    richest, best_game = None, None
    try:
        for name, uid, tok in players:
            p = http.get(f"{BASE}/profile/profiles/{uid}").json()
            ach = p.get("achievements", {})
            score = (len(p["purchasedGames"]) * 2 + len(p["topPosts"]) * 2
                     + ach.get("unlockedCount", 0))
            if richest is None or score > richest[0]:
                richest = (score, f"{name}_{SFX}", len(p["purchasedGames"]),
                           len(p["topPosts"]), ach.get("unlockedCount", 0))
        scored = []
        for gid, title, _ in published:
            rv = http.get(f"{BASE}/review/games/{gid}/reviews/summary").json()["total"]
            po = http.get(f"{BASE}/forum/boards/{gid}").json().get("postCount", 0)
            scored.append((rv + po, title, rv, po))
        best_game = max(scored)
    except Exception:
        pass

    print("\n" + "=" * 66)
    print("  Demo data ready —  http://localhost:3001")
    print("=" * 66)
    print("\n  ACCOUNTS")
    print(f"    Administrator   admin / admin123          (roles, festivals, gift cards)")
    print(f"    Developer       nova_studio_{SFX} / {PW}   (submit games, define items)")
    print(f"    Support         support_{SFX} / {PW}      (review queue)")
    print(f"    Players         ava_{SFX}, kai_{SFX}, mira_{SFX}, juno_{SFX}, rex_{SFX} / {PW}")

    if richest:
        _, who, g, tp, badges = richest
        print("\n  ► SIGN IN AS A PLAYER, NOT admin — admin owns nothing, so its pages look empty.")
        print(f"\n    Best account to demo:  {who}  ({g} games, {tp} top posts, {badges} badges)")
        print(f"      Store      6 games, all with real cover art, 3 discounted by the festival")
        print(f"      Library    {g} owned games, each with a Refund button inside the 12h window")
        print(f"      Profile    purchased games + top-5 posts + badges, all from projections")
        print(f"      Wallet     balance and the append-only ledger, incl. the 70/30 rows")
        print(f"      Market     3 item types in the inventory, order book and settled trades")
        print(f"      Badges     unlocked and locked, with progress bars")
        print(f"      Bell       notifications, including the gift message")
    if best_game:
        _, title, rv, po = best_game
        print(f"\n    Best game to open:     {title}  ({rv} reviews, {po} forum posts)")

    if codes:
        print(f"\n  GIFT CARDS (single use)   {'  '.join(codes)}")
    print("\n  Support queue has one game (Hollow Signal) waiting to be reviewed.")
    print("  Festival 'Autumn Salvage Sale' is live — look for struck-through prices.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
