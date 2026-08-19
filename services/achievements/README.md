# achievements service

**Owner (Wave):** B3
**Status:** ✅ implemented — **bonus feature** (Phase 1 Report §6.3)

## Purpose

Gamified badges and XP: users earn achievements for buying games, gifting, trading,
posting in forums and publishing games, and level up as XP accumulates.

## Why this is the bonus feature worth having

It is a **pure event consumer**. It subscribes to nine events that already existed and
required **zero changes to any other service** — no new endpoint, no new call, no
modified schema anywhere else. That is exactly the claim NFR-08 makes ("adding a new
domain must not require changes to unrelated services"), delivered as working software
rather than asserted in a document. Worth saying out loud in the demo.

> ⚠️ Confirm with the TA that this is the approved competitive-advantage feature. The
> Phase 1 report proposes three (§6.1 recommendations, §6.2 market analytics, §6.3
> achievements); the marks follow whichever was approved.

## Endpoints

Base: `http://localhost:8000/api/v1/achievements` (gateway) or `:8012` directly.

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/definitions` | public | The full badge catalogue |
| GET | `/leaderboard?limit=` | public | Top users by XP |
| GET | `/me` | any | Caller's badges and progress |
| GET | `/{userId}` | public | Any user's badges (they decorate a profile) |
| GET | `/health`, `/ping` | public | smoke checks |

Read-only by design: nothing can unlock a badge except a domain event.

## Badges

Thirteen definitions across five event families — purchases (`FIRST_PURCHASE`,
`COLLECTOR_5`, `LIBRARIAN_20`, `BIG_SPENDER`), gifting (`GENEROUS`, `SANTA`), trading
(`TRADER`, `MARKET_MAKER`), wallet (`WELL_FUNDED`), forum (`COMMUNITY_VOICE`,
`POPULAR_POST`), items (`COLLECTOR_ITEMS`) and publishing (`CREATOR`).

Level = `1 + totalXp // 500`.

## Database

PostgreSQL `achievements` (pre-created in `infra/postgres/init.sql`).

| Table | Purpose |
|---|---|
| `user_counters` | incrementing counters per user |
| `user_posts` | one row per forum post, with its reaction count |
| `user_achievements` | unlocked badges |
| `user_xp` | total XP and level |
| `outbox`, `processed_events` | shared-kernel plumbing |

## Events

**In** — queue `q.achievements`: `order.game_purchased`, `order.gift_sent`,
`order.refund_issued`, `trade.settled`, `item.granted`, `wallet.topped_up`,
`game.published`, `forum.post_stats_changed`, `forum.post_deleted`.

**Out**: `achievement.unlocked` → consumed by Profile, which projects it so badges
render on the profile page without a cross-service call.

## Decisions I made

1. **Forum posts are a table, not a counter.** `forum.post_stats_changed` fires many
   times for the same post, so incrementing a counter would over-count wildly. One row
   per post makes "posts authored" and "best post" exact and idempotent under
   redelivery.

2. **Badges are never revoked.** A refund decrements `games_owned` below the
   threshold again, but `evaluate()` is passed the set already held and never returns
   those, so the badge (and its XP) stays. Taking a badge back would be hostile.

3. **XP cannot be double-awarded.** `evaluate()` only ever returns badges not already
   held, and the worker wraps `inbox.claim()` and the counter update in one
   transaction — so a redelivered event changes nothing. There is an integration test
   that replays an event and asserts the XP total is unchanged.

4. **Counters are clamped at zero** so a refund on an empty library cannot push
   `games_owned` to -1 and then require two purchases to earn the first badge.

5. **`achievement.unlocked` goes through the transactional outbox** in the same
   transaction as the unlock, so the Profile projection can never disagree with this
   service's own database.

## Tests

```bash
cd services/achievements && pytest tests -q     # 22 domain tests, no Docker
docker compose exec achievements pytest -q

docker compose up -d postgres rabbitmq achievements achievements-worker
python scripts/verify_b3.py
```

**Verified live:** 22/22 unit tests and 17 integration checks — unlocking across five
event families, tier thresholds, non-revocation after a refund, XP not double-awarded
on redelivery, the leaderboard, and the projection onto the profile page.

## Known gaps

- Achievements are evaluated only when an event touches a user; there is no backfill
  for users who were active before this service was deployed. A one-off replay of the
  event stream (or a small backfill job) would fix it.
