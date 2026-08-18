# B3 — Profile, Forum, Media & Notifications

**Wave B · Days 4–7 · Branch `feat/b3-social`**

> You own four services plus the bonus feature. None of them is individually hard — but together they are the **proof that the architecture works**. The Profile page is the single clearest demonstration of CQRS in the whole project: it renders data owned by four other services while querying **only its own database**. That is the argument the entire Phase 1 report is built on, and you are the one who makes it true.
>
> User stories: **US-05, US-06, US-07, US-08, US-29…US-33**, plus the bonus feature.

---

## 0. Schedule

| When | Task |
|---|---|
| Day 4, 09:00–10:30 | Onboarding: run the stack, read the handoff, get tokens |
| Day 4, 10:30–14:00 | Profile: schema, CRUD, presence via Redis |
| Day 4, 14:00–19:00 | 🔴 The two CQRS projections + the event consumers |
| Day 5, 09:00–12:00 | Notification service |
| Day 5, 12:00–15:00 | Media service (MinIO presigned URLs) |
| Day 5, 15:00–19:00 | Forum: boards, posts, comments |
| Day 6, 09:00–13:00 | Forum: emoji reactions, search, `forum.post_stats_changed` |
| Day 6, 13:00–17:00 | Wire the top-5-posts widget end to end; integrate with B1 and B2 |
| Day 6, 17:00–19:00 | Tests |
| Day 7, 09:00–14:00 | 🏆 Achievements service (bonus, +0.6) |
| Day 7, 14:00–19:00 | READMEs, PR, help B1 with the release |

---

## 1. Day 4 — onboarding

```bash
git clone <repo> && cd Laeb && git checkout main && git pull
cp .env.example .env && make up && sleep 45
bash scripts/smoke.sh
git checkout -b feat/b3-social
```

Read `docs/HANDOFF.md` and `docs/contracts.md` §"Event catalog" — you consume more events than anyone else, so that table is your specification. **Commit something on Day 4.**

---

## 2. Profile Service

**Database:** Postgres `profile` + Redis · **Port:** 8002 · **Route prefix:** `/api/v1/profile`

Covers **US-05, US-06, US-07, US-08**.

### 2.1 Tables

```sql
profiles(
  user_id      UUID PRIMARY KEY,
  username     VARCHAR(50)  NOT NULL,
  display_name VARCHAR(100),
  avatar_url   VARCHAR(500),
  bio          TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
)

-- 🔴 PROJECTION (read model). Written ONLY by event handlers, never by an HTTP request.
purchased_games(
  user_id    UUID        NOT NULL,
  game_id    UUID        NOT NULL,
  title      VARCHAR(200),
  price_minor BIGINT,
  is_gift    BOOLEAN     NOT NULL DEFAULT false,
  purchased_at TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (user_id, game_id)
)

-- 🔴 PROJECTION. Top 5 across ALL forums, by reactions + comments.
top_posts(
  user_id        UUID        NOT NULL,
  post_id        UUID        NOT NULL,
  game_id        UUID        NOT NULL,
  title          VARCHAR(300),
  reaction_count INT         NOT NULL DEFAULT 0,
  comment_count  INT         NOT NULL DEFAULT 0,
  score          INT         NOT NULL DEFAULT 0,   -- reactions + comments
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, post_id)
)
CREATE INDEX ix_top_posts_score ON top_posts(user_id, score DESC);
-- plus: processed_events
```

### 2.2 Presence via Redis (US-08, NFR-05)

Online status is the **existence of a key with a TTL**. No polling, no database, no cross-service call.

```python
PRESENCE_TTL_SECONDS = 60

def heartbeat(user_id: str) -> None:
    redis.setex(f"presence:{user_id}", PRESENCE_TTL_SECONDS, "1")

def is_online(user_id: str) -> bool:
    return redis.exists(f"presence:{user_id}") == 1

def bulk_online(user_ids: list[str]) -> dict[str, bool]:
    if not user_ids:
        return {}
    keys = [f"presence:{u}" for u in user_ids]
    return {u: bool(v) for u, v in zip(user_ids, redis.mget(keys))}
```

The client calls `POST /presence/heartbeat` every 30 seconds. Stop calling and the key expires within 60 — the user goes offline automatically with no cleanup job. **This is the design; explain it in one sentence in the demo.**

### 2.3 Endpoints

| Method | Path | Auth | Returns | US |
|---|---|---|---|---|
| GET | `/profiles/{userId}` | public | the full aggregate below | US-05…US-08 |
| PUT | `/profiles/me` | any | `{displayName, avatarUrl, bio}` | US-05 |
| POST | `/presence/heartbeat` | any | `{ok: true}` | US-08 |
| GET | `/presence/{userId}` | public | `{online: bool}` | US-08 |
| POST | `/internal/presence/bulk` | any | `{userIds:[]}` → `{userId: bool}` | |

`GET /profiles/{userId}` returns everything in **one query against one database**:

```json
{
  "userId": "...",
  "username": "gamer42",
  "displayName": "Gamer 42",
  "avatarUrl": "http://localhost:9000/media/...",
  "online": true,
  "purchasedGames": [ {"gameId":"...","title":"Space Rogue","purchasedAt":"..."} ],
  "topPosts": [ {"postId":"...","gameId":"...","title":"...","reactionCount":12,
                 "commentCount":5,"score":17} ]
}
```

> 🔴 **This endpoint must never make an HTTP call to another service.** If you find yourself calling Order to get purchases or Forum to get posts, stop — that is exactly the design the Phase 1 report rejects (§3.2, §5.1). Everything comes from your two projection tables and one Redis lookup.

### 2.4 🔴 The event consumers (queue `q.profile`)

| Event | Action |
|---|---|
| `user.registered` | create the profile row (`displayName` defaults to username) |
| `order.game_purchased` | upsert into `purchased_games` for `recipientId` (**not** `buyerId` — a gift belongs to the receiver) |
| `order.refund_issued` | delete the `purchased_games` row |
| `forum.post_stats_changed` | upsert `top_posts`, recompute `score`, then **keep only the top 5** for that user |

```python
def handle(env):
    with session_factory()() as db:
        if not claim(db, env.eventId):      # shared_kernel.inbox — idempotency
            return
        match env.eventName:
            case "user.registered":
                upsert_profile(db, env.payload)
            case "order.game_purchased":
                p = env.payload
                upsert_purchase(db, p["recipientId"], p["gameId"],
                                p.get("title"), p["pricePaidMinor"], p["isGift"])
            case "order.refund_issued":
                remove_purchase(db, env.payload["userId"], env.payload["gameId"])
            case "forum.post_stats_changed":
                upsert_top_post(db, env.payload)
                prune_to_top_five(db, env.payload["authorId"])
        db.commit()
```

```python
def prune_to_top_five(db, user_id: str) -> None:
    """US-07: exactly the 5 best posts, across ALL forums."""
    db.execute(text("""
        DELETE FROM top_posts WHERE user_id = :uid AND post_id NOT IN (
            SELECT post_id FROM top_posts WHERE user_id = :uid
            ORDER BY score DESC, updated_at DESC LIMIT 5)
    """), {"uid": user_id})
```

**Eventual consistency is expected and documented.** A purchase may take a second or two to appear on the profile. The Phase 1 report accepts this explicitly (§5.3) — do not try to make it synchronous.

---

## 3. Media Service (Day 5)

**Storage:** MinIO · **Port:** 8010 · **Route prefix:** `/api/v1/media`

Small but used by Forum, Catalog and avatars.

```python
from minio import Minio

client = Minio(settings.minio_endpoint, access_key=..., secret_key=..., secure=False)

@app.on_event("startup")
def ensure_bucket():
    if not client.bucket_exists(BUCKET):
        client.make_bucket(BUCKET)
```

| Method | Path | Auth | Body | Returns |
|---|---|---|---|---|
| POST | `/upload-url` | any | `{filename, contentType}` | `{objectKey, uploadUrl, publicUrl, expiresIn}` |
| GET | `/{objectKey}` | public | — | 307 redirect to a presigned GET |
| DELETE | `/{objectKey}` | owner/ADMIN | — | 204 |

```python
object_key = f"{user_id}/{uuid4()}{Path(filename).suffix}"
upload_url = client.presigned_put_object(BUCKET, object_key, expires=timedelta(minutes=15))
```

The client `PUT`s the bytes **directly to MinIO** — the file never passes through our services. That is the design and it is worth one sentence in the report: heavy binaries do not load the application tier (Phase 1 §5.1).

Validate `contentType` against an allow-list (`image/png`, `image/jpeg`, `image/gif`, `image/webp`, `video/mp4`) and reject the rest with 400. The "virus scanning hook" from the Phase 1 catalogue: leave a clearly-marked stub function with a comment, and list it in the README as designed-but-not-implemented. Do not silently drop it — an honest gap is fine, an undocumented one is not.

---

## 4. Notification Service (Day 5)

**Database:** MongoDB `notification` · **Port:** 8011 · **Route prefix:** `/api/v1/notification`

A **pure consumer** — no other service calls it, and it calls nobody. It exists to prove that adding a service requires zero changes elsewhere (NFR-08).

```javascript
// notifications
{ _id, userId, type, title, body, data: {}, read: false, createdAt }
db.notifications.createIndex({ userId: 1, createdAt: -1 })
```

| Event | Notification |
|---|---|
| `user.role_granted` | "You are now a DEVELOPER" |
| `game.published` | to the developer: "Your game X is live" |
| `order.game_purchased` | to the buyer: "You bought X"; to the developer: "X was purchased" |
| `order.gift_sent` | 🔴 to the recipient: "Y sent you X" **including the paid-for message** (US-17) |
| `order.refund_issued` | "Your refund for X was processed" |
| `trade.settled` | to both sides: "Your trade completed" |
| `item.granted` | "You received an item" |
| `wallet.topped_up` | "Your wallet was topped up" |
| `festival.started` | "Festival X has begun" |

| Method | Path | Auth |
|---|---|---|
| GET | `/notifications/me` | any (`?unreadOnly=true`) |
| POST | `/notifications/{id}/read` | owner |
| POST | `/notifications/read-all` | any |

Email is **out of scope** — log the intent (`log.info("would send email to %s", ...)`) and say so in the README. The Phase 1 report mentions an email provider; note it as designed, in-app implemented.

> The gift message (US-17) is the whole reason the sender paid the 0.2% surcharge. **Verify it actually arrives in the recipient's notification** — this is a favourite examiner question and it is easy to leave broken.

---

## 5. Forum Service (Days 5–6)

**Database:** MongoDB `forum` · **Port:** 8008 · **Route prefix:** `/api/v1/forum`

Covers **US-29…US-33**.

### 5.1 Collections

```javascript
// boards — one per game, auto-created from game.published
{ _id: gameId, gameId, title, createdAt }

// posts
{ _id, gameId, authorId, authorUsername, title, body,
  mediaUrls: [], reactions: { "👍": [userId], "🔥": [userId] },
  reactionCount: 0, commentCount: 0, createdAt, updatedAt }

db.posts.createIndex({ gameId: 1, createdAt: -1 })
db.posts.createIndex({ title: "text", body: "text" })   // 🔴 US-33 search
db.posts.createIndex({ authorId: 1 })

// comments
{ _id, postId, authorId, authorUsername, body, createdAt }
db.comments.createIndex({ postId: 1, createdAt: 1 })
```

### 5.2 Endpoints

| Method | Path | Auth | Body / Query | US |
|---|---|---|---|---|
| GET | `/boards/{gameId}` | public | — | US-29 |
| GET | `/boards/{gameId}/posts` | public | `?q=&limit=&offset=` | US-30, **US-33** |
| POST | `/boards/{gameId}/posts` | any | `{title, body, mediaUrls[]}` | US-30 |
| GET | `/posts/{id}` | public | — | includes comments |
| PUT | `/posts/{id}` | author | `{title, body}` | |
| DELETE | `/posts/{id}` | author/ADMIN | — | |
| POST | `/posts/{id}/comments` | any | `{body}` | US-31 |
| GET | `/posts/{id}/comments` | public | `?limit=&offset=` | US-31 |
| POST | `/posts/{id}/reactions` | any | `{emoji}` | US-32 |
| DELETE | `/posts/{id}/reactions` | any | — | US-32 |

**Search (US-33)** — Mongo text index, scoped to one game's board:

```python
cursor = db.posts.find(
    {"gameId": game_id, "$text": {"$search": q}},
    {"score": {"$meta": "textScore"}}
).sort([("score", {"$meta": "textScore"})]).skip(offset).limit(limit)
```

When `q` is absent, fall back to `find({"gameId": game_id}).sort("createdAt", -1)`.

Media: the client gets an upload URL from Media, `PUT`s the file to MinIO, then sends the resulting `publicUrl` in `mediaUrls`. Forum stores URLs only, never bytes.

### 5.3 🔴 `forum.post_stats_changed` — the event that powers US-07

Emit it whenever a post's reaction count or comment count changes: on add/remove reaction, on add/delete comment.

```python
def emit_stats(post) -> None:
    publish(EventEnvelope(
        eventName="forum.post_stats_changed",
        producer="forum",
        payload={
            "postId": str(post["_id"]),
            "authorId": post["authorId"],
            "gameId": post["gameId"],
            "title": post["title"],
            "reactionCount": post["reactionCount"],
            "commentCount": post["commentCount"],
        },
    ))
```

> **Note on the outbox.** `shared_kernel.outbox` is built on SQLAlchemy and Postgres. Forum is MongoDB. Two acceptable options: (a) publish directly after a successful write — simple, with a small at-most-once risk on a crash between write and publish; or (b) implement a small `outbox` collection in Mongo and have the worker poll it. **Do (a) for post stats** — losing a reaction count update is harmless and the profile widget is explicitly eventually-consistent (Phase 1 §5.3). **Write this choice and its justification in your README**; it is a legitimate, defensible trade-off and a good thing to be asked about.

Also consume `game.published` on queue `q.forum` to auto-create the board (US-29: every game has a forum page).

### 5.4 End-to-end check for US-07

```bash
# create 6 posts as one user, give them different numbers of reactions and comments
# then:
curl -s $BASE/profile/profiles/$USER_ID | jq '.topPosts'
# must return exactly 5, ordered by (reactions + comments) descending
```

This crosses Forum → RabbitMQ → Profile → the projection. It is the best single demonstration of event-driven CQRS in the project. Get it working and put it in `demo.sh`.

---

## 6. 🏆 Achievements Service (Day 7 — bonus, +0.6)

Phase 1 §6.3. **Confirm with the TA that this is the approved feature before building it.** If they approved a different one (§6.1 recommendations or §6.2 market analytics), build that instead — the marks are for the approved feature.

Why this one is the right choice under time pressure: it is a **pure event consumer**. Zero changes to any existing service. It plugs into the event stream and nothing else. That is not just convenient — it is a live demonstration of NFR-08 ("adding a new domain must not require changes to unrelated services"), which makes it worth more in the report than a bigger feature would be.

**Database:** Postgres `achievements` · **Port:** 8012 · **Route prefix:** `/api/v1/achievements`

```sql
achievement_defs(code PK, title, description, icon, xp)
user_achievements(user_id, code, unlocked_at, PRIMARY KEY (user_id, code))
user_xp(user_id PK, total_xp, level)
user_counters(user_id, counter, value, PRIMARY KEY (user_id, counter))
-- plus processed_events
```

Seed the definitions on startup:

| code | Trigger | XP |
|---|---|---|
| `FIRST_PURCHASE` | first `order.game_purchased` | 50 |
| `COLLECTOR_5` | 5 games owned | 100 |
| `GENEROUS` | first `order.gift_sent` | 75 |
| `CRITIC` | first review (via `forum.post_stats_changed` / a review event) | 50 |
| `POPULAR_POST` | a post reaches 10 reactions | 150 |
| `TRADER` | first `trade.settled` | 100 |
| `BIG_SPENDER` | cumulative spend over a threshold | 200 |
| `COMMUNITY_VOICE` | 10 posts authored | 100 |

Level = `1 + total_xp // 500`.

| Method | Path |
|---|---|
| GET | `/achievements/{userId}` — unlocked + locked, with progress |
| GET | `/achievements/definitions` |
| GET | `/leaderboard?limit=10` |

Surface it on the profile: add `achievements: {level, totalXp, recent: [...]}` to `GET /profiles/{userId}` by having Profile consume an `achievement.unlocked` event into a small projection. Keep it optional — if you run out of time, the standalone endpoint is enough for the marks.

Document it properly in `Phase 1 Report.md` §6 (coordinate with B1, who owns the doc update): what it is, why it adds value, and — importantly — **that it required no modification to any existing service**.

---

## 7. Definition of done

- [ ] `GET /profiles/{id}` returns purchases, top-5 posts and online status **from one database**
- [ ] Purchase a game → it appears on the profile within seconds
- [ ] Refund it → it disappears
- [ ] A gift lands in the **recipient's** profile, not the sender's
- [ ] Stop sending heartbeats → the user goes offline within 60s
- [ ] Exactly 5 posts in the widget, correctly ordered, across multiple game forums
- [ ] Forum search finds posts by a word in the body
- [ ] A post with an image renders a working MinIO URL
- [ ] The gift message arrives in the recipient's notifications
- [ ] Every consumer is idempotent (redeliver the same event from the RabbitMQ UI → no duplicates)
- [ ] Achievements unlock from real events
- [ ] Four service READMEs written
- [ ] Commits spread across Days 4–7

---

## 8. If you get blocked

| Symptom | Fix |
|---|---|
| Projections stay empty | Check queue `q.profile` exists and is bound in the RabbitMQ UI (:15672), and that `profile-worker` is running. Bindings are declared by the consumer at startup |
| Events consumed twice | You skipped `claim(db, env.eventId)` at the top of the handler |
| Gift lands on the wrong profile | Use `recipientId`, not `buyerId`, from `order.game_purchased` |
| Mongo `$text` returns nothing | The text index isn't created. Create indexes on startup, not by hand |
| MinIO URL 403s in the browser | Presigned GET expired, or you returned the internal `minio:9000` host instead of `localhost:9000`. Configure a public base URL env var |
| Top-5 has 6+ rows | `prune_to_top_five` isn't running after every upsert |
| Nothing to consume yet (B1/B2 unfinished) | Publish events by hand from the RabbitMQ UI using the payloads in `docs/contracts.md`. Do not wait for them |
| Out of time on Day 7 | Cut in this order: Achievements-on-profile → the leaderboard → Achievements entirely → media type validation. **Never cut the two Profile projections** — they are the architecture's main argument |
