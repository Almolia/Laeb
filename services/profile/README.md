# profile service

**Owner (Wave):** B3
**Status:** ✅ implemented (Phase 1 of B3)

## Purpose

The profile page: display name and avatar, the user's purchased games, their top 5
forum posts across all forums, and live online status.

This is the clearest demonstration of CQRS in the platform. The page renders data
owned by **three other services** (Order, Forum, Catalog) while querying **only its
own database plus one Redis lookup**. There is not a single synchronous call to
another microservice on the read path.

## User stories

| US | Requirement | Where |
|---|---|---|
| US-05 | Name and picture | `PUT /profiles/me` |
| US-06 | Purchased games shown on the profile | `purchased_games` projection |
| US-07 | Top 5 posts across **all** forums, by feedback + comments | `top_posts` projection |
| US-08 | Online / offline status | Redis TTL keys |

## Endpoints

Base: `http://localhost:8000/api/v1/profile` (through the gateway) or `:8002` directly.

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/profiles/me` | any | Own profile (lazily creates it) |
| PUT | `/profiles/me` | any | US-05 — `{displayName, avatarUrl, bio}` |
| GET | `/profiles/{userId}` | public | US-05..US-08 — the full profile aggregate |
| POST | `/presence/heartbeat` | any | US-08 — call every ~30s |
| GET | `/presence/{userId}` | public | US-08 |
| POST | `/internal/presence/bulk` | any | `{userIds:[...]}` → `{userId: bool}` |
| GET | `/health`, `/ping` | public | smoke checks |

> **Path note (deviation from the stub README):** the stub suggested
> `GET /api/v1/profile/{userId}`. That collides with `/api/v1/profile/health`, which
> `scripts/smoke.sh` requires — a user whose id was literally `health` would break
> routing. Profiles are therefore a sub-resource: `/api/v1/profile/profiles/{userId}`.

### `GET /profiles/{userId}` response

```json
{
  "userId": "...", "username": "gamer42", "displayName": "Gamer 42",
  "avatarUrl": "http://localhost:9000/media/...", "bio": null,
  "online": true,
  "purchasedGames": [
    {"gameId": "...", "title": "Space Rogue", "pricePaidMinor": 450000,
     "isGift": false, "purchasedAt": "..."}
  ],
  "topPosts": [
    {"postId": "...", "gameId": "...", "title": "...",
     "reactionCount": 12, "commentCount": 5, "score": 17}
  ],
  "createdAt": "..."
}
```

## Database

PostgreSQL `profile` + Redis (presence).

| Table | Kind | Written by |
|---|---|---|
| `profiles` | write model | HTTP (`PUT /profiles/me`) |
| `purchased_games` | **projection** | worker only |
| `top_posts` | **projection** | worker only |
| `game_titles` | **projection** | worker only |
| `processed_events` | inbox dedup | worker only |

Tables are created by `shared_kernel.db.init_schema()` on startup — the same call in
every service, so the api and worker containers starting together cannot lose a
`CREATE TABLE` race against each other.

## Events

**Out:** none. This service is a pure consumer plus a read API.

**In** — queue `q.profile`:

| Event | Effect |
|---|---|
| `user.registered` | create the profile shell |
| `game.published` | update the local `game_titles` lookup |
| `order.game_purchased` | add to `purchased_games` for **recipientId** |
| `order.refund_issued` | remove from `purchased_games` |
| `forum.post_stats_changed` | upsert `top_posts`, then prune to the best 5 |

## Decisions I made

1. **`game_titles` projection.** `order.game_purchased` carries `gameId` but **not the
   game title** (verified against the Order implementation on `main`). Without a local
   copy, rendering a library would require a synchronous fan-out to Catalog on every
   profile read — exactly the coupling the architecture rejects. So the worker also
   consumes `game.published` and keeps a tiny id→title table. A purchase whose title
   has not arrived yet renders with `title: null` and self-heals; that is acceptable
   eventual consistency per Phase 1 Report §5.3.

2. **Presence degrades to "offline" if Redis is down** rather than failing the request
   (NFR-02). A cache outage must not take down a page Postgres can serve.

3. **Lazy profile creation.** `user.registered` normally creates the row, but
   `GET/PUT /profiles/me` will create it from the JWT claims if the event was missed.
   Self-healing without asking Identity anything.

4. **Ranking is defined once**, in `domain.post_score` / `domain.select_top_posts`, and
   the SQL prune uses the identical ordering (`score DESC, post_id ASC`). The
   `post_id` tie-break makes the widget deterministic — without it, equal-scoring
   posts could swap between two reads of unchanged data.

## Tests

```bash
# pure domain -- no Docker, no database, no broker
cd services/profile && PYTHONPATH=. pytest tests -q          # 19 tests
docker compose exec profile pytest -q

# live integration against the running containers
docker compose up -d postgres redis rabbitmq profile profile-worker
pip install httpx pyjwt pika
python scripts/verify_b3.py
```

**Verified live:** 19/19 unit tests and 17/17 integration checks pass, covering
US-05..US-08, the gift-ownership rule, refund retraction, presence expiry, redelivery
idempotency and the error envelope.

## Local run

```bash
docker compose up -d profile profile-worker
curl localhost:8002/health
open http://localhost:8002/docs
```

## Known gaps

- `achievements` block on the profile (bonus feature) is not wired yet — Phase 4 of B3.
- **Readiness semantics.** This service registers `presence.ping` as a readiness check,
  but Redis is a *soft* dependency here — the profile still serves correctly with
  presence degraded to "offline". `shared_kernel.health` currently returns HTTP 200 even
  when a check fails (the body reports `status: degraded`), which happens to be the
  right outcome for this service. **B2:** if the Kubernetes readiness probe is pointed at
  `/ready`, be aware it never fails today; making it return 503 would need per-check
  hard/soft classification first, otherwise Profile pods would drop out of the load
  balancer over a dependency it tolerates by design.
