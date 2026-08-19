# forum service

**Owner (Wave):** B3
**Status:** ✅ implemented (Phase 2 of B3)

## Purpose

A dedicated discussion board for every game: posts carrying text and media, comments,
emoji feedback, and full-text search within a game's forum.

The Forum is also the **producer** that powers the Profile service's "top 5 posts"
widget (US-07). Every reaction and comment publishes `forum.post_stats_changed`, which
Profile projects into its read model — no synchronous call in either direction.

## User stories

| US | Requirement | Where |
|---|---|---|
| US-29 | Every game has a forum page | `boards`, auto-created from `game.published` |
| US-30 | Posts with text, images, video | `POST /boards/{gameId}/posts` |
| US-31 | Comments on posts | `POST /posts/{postId}/comments` |
| US-32 | Emoji reactions | `POST /posts/{postId}/reactions` |
| US-33 | Search & explore posts in a game's forum | `GET /boards/{gameId}/posts?q=` |

## Endpoints

Base: `http://localhost:8000/api/v1/forum` (gateway) or `:8008` directly.

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/boards` | public | List all forum boards |
| GET | `/boards/{gameId}` | public | US-29 — one game's board |
| GET | `/boards/{gameId}/posts` | public | US-30 list, **US-33 search via `?q=`** |
| POST | `/boards/{gameId}/posts` | any | US-30 — `{title, body, mediaUrls[]}` |
| GET | `/posts/{postId}` | public | Post + its comments |
| PUT | `/posts/{postId}` | author/ADMIN | Edit |
| DELETE | `/posts/{postId}` | author/ADMIN | Delete (tombstoned) |
| GET | `/posts/{postId}/comments` | public | US-31 |
| POST | `/posts/{postId}/comments` | any | US-31 — `{body}` |
| POST | `/posts/{postId}/reactions` | any | US-32 — `{emoji}` |
| DELETE | `/posts/{postId}/reactions` | any | US-32 — remove own reaction |
| GET | `/health`, `/ping` | public | smoke checks |

Anonymous reads work; `myReaction` is populated only when a token is supplied.

## Database

MongoDB `forum`.

| Collection | Contents |
|---|---|
| `boards` | `_id = gameId`, title, createdAt |
| `posts` | post, embedded `reactions`, counters, `version`, `_outbox` |
| `comments` | one document per comment |
| `processed_events` | inbox dedup (`_id = eventId`) |

Indexes are created on startup: a **text index** on `title`+`body` (US-33), plus
`(gameId, createdAt)`, `authorId`, and a sparse index on the outbox field.

## Events

**Out** (via the embedded outbox):

| Event | When | Consumed by |
|---|---|---|
| `forum.post_stats_changed` | reaction added/removed, comment added | profile (US-07), achievements |
| `forum.post_deleted` | post deleted | profile |

**In** — queue `q.forum`: `game.published` → create the board (US-29).

## Decisions I made

1. **Transactional Outbox on standalone MongoDB.** The shared kernel's outbox is
   Postgres/SQLAlchemy only, and standalone MongoDB (what compose runs) has no
   multi-document transactions — so a separate `outbox` collection could *not* be
   written atomically with the post update, and a crash in between would silently lose
   the event. MongoDB does guarantee atomicity for a **single document**, so pending
   events are embedded in the post document and pushed in the very same `update_one`
   that changes the counters. That makes the outbox genuinely transactional rather
   than approximately so, which is what NFR-06 claims. The publisher then does
   publish → `$pull`; a crash between the two redelivers, which is safe because every
   consumer deduplicates via `inbox.claim()`.

2. **Optimistic concurrency on reactions.** Reacting is a read-modify-write on a
   nested document. Two users reacting in the same millisecond would otherwise lose
   one update and desynchronise the post score feeding the Profile widget. Updates are
   guarded by a `version` field and retried up to 5 times, then fail with `409
   REACTION_CONFLICT`.

3. **One reaction per user per post.** Reacting again *replaces* the previous emoji
   rather than stacking, so one person cannot inflate a post's score. Enforced in
   `domain.apply_reaction`.

4. **Deletes are tombstoned, not removed.** Deleting the document outright would
   destroy its pending outbox entry along with it, losing `forum.post_deleted`. The
   post is flagged `deleted: true` in the same atomic update that enqueues the event;
   every read filters through `_active()`.

5. **`forum.post_deleted` is a new event** I added to `docs/contracts.md`. Without it a
   deleted post would sit in the author's top-5 widget forever, since nothing else
   revisits that projection row.

6. **Emoji validation is heuristic** — bounded length plus a rejection of ASCII
   alphanumerics. A full Unicode-property check would need an external table; this
   keeps "LGTM" and essays out of the reaction field while accepting multi-codepoint
   emoji (skin tones, family sequences).

## Tests

```bash
# pure domain -- no Docker, no MongoDB, no broker
cd services/forum && pytest tests -q          # 22 tests
docker compose exec forum pytest -q

# live integration, including the forum -> broker -> profile widget loop
docker compose up -d mongo rabbitmq postgres redis forum forum-worker profile profile-worker
pip install httpx pyjwt pika
python scripts/verify_b3.py
```

**Verified live:** 22/22 unit tests, and 36/36 integration checks across Profile +
Forum — covering US-29..US-33, the one-reaction-per-user rule, media validation, text
search, authorisation, and the full US-07 cross-service loop (a forum reaction
travelling through RabbitMQ into the Profile top-5 widget, and a deleted post being
retracted from it).

## Local run

```bash
docker compose up -d forum forum-worker
curl localhost:8008/health
open http://localhost:8008/docs
```

## Known gaps

- Comment counts are recomputed with `count_documents` on each new comment. Correct
  and self-healing, but O(n) per comment; an `$inc` would be faster and is the obvious
  optimisation if the collection ever grows.
- `scripts/demo.sh` section for US-29..US-33 is filled in during Phase 4.
