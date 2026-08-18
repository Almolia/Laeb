# B3 — Delivery Report

**Branch:** `feat/b3-social` · **Scope:** Profile, Forum, Media, Notification, Achievements (bonus)

## What was delivered

| Service | Port | Stories | Store |
|---|---|---|---|
| **profile** | 8002 | US-05, US-06, US-07, US-08 | Postgres + Redis |
| **forum** | 8008 | US-29 … US-33 | MongoDB |
| **media** | 8010 | supports US-30 (post media), avatars, game assets | MinIO |
| **notification** | 8011 | supports US-17 (paid gift message) | MongoDB |
| **achievements** | 8012 | **bonus feature** (Phase 1 §6.3) | Postgres |

All five follow the Clean Architecture layering from Phase 1 §3.1 — `domain` has no
framework or database imports, so every domain suite runs with no Docker at all.

## Verification

| Suite | Result |
|---|---|
| Unit tests (5 services, run locally and in-container) | **107 passed** |
| `scripts/verify_b3.py` — B3 services in isolation | **77 / 77** |
| `scripts/verify_b3_integration.py` — real platform through the gateway | **26 / 26** |
| `scripts/smoke.sh` | 10/12 (trading + festival are B2's, still unmerged) |
| `scripts/demo.sh` | B3 sections implemented and passing |

The integration suite drives the **real** services — Identity issues tokens, Catalog
runs the publishing workflow, Wallet holds the money, Order runs the purchase saga —
and asserts that the B3 services reacted to events no test harness produced.

```bash
docker compose up -d
pip install httpx pyjwt pika
python scripts/verify_b3.py              # B3 in isolation
python scripts/verify_b3_integration.py  # cross-service
```

## 🔴 Platform bugs found and fixed — please read

Cross-service integration surfaced defects outside B3. All are fixed on this branch;
the owners should be aware.

**1. Every coded error in every service returned HTTP 500** *(shared kernel)*
`shared_kernel/errors.py` passed `JSONResponse(status_code, content)` — the signature
is `(content, status_code)`. Every handler crashed *inside itself*, so `401
UNAUTHENTICATED`, `403 FORBIDDEN`, `409 INSUFFICIENT_FUNDS`, `409 ILLEGAL_TRANSITION`
and every other coded error surfaced as Internal Server Error, platform-wide.
**A3 / B1: any test asserting on those codes was passing against a 500.**

**2. Intermittent worker death broke event publishing** *(all Postgres services)*
Each service runs api + worker containers that start together and both call
`create_all()`. Postgres raises `DuplicateTable` on the concurrent CREATE, so whichever
loses the race crashes. `catalog-worker` died this way — which stopped its outbox
publisher, so `game.published` never reached the broker and Forum, Notification and
Achievements never saw a published game. Non-deterministic, so it would have failed a
live demo unpredictably. Fixed with `shared_kernel.db.init_schema()`, which treats
losing the race as success.

**3. The Order service was non-functional end to end** *(order)*
- `main.py` never mounted `app/adapters/router.py` → `POST /orders` was 404.
- Nothing created the schema → the `orders` database was **empty**.
- `models.py` declared its own `declarative_base()`, so orders/entitlements sat on
  different metadata from the shared outbox and idempotency tables.
- `order-worker` was still the scaffold stub → the outbox was never drained, so
  `order.game_purchased`, `order.gift_sent` and `order.refund_issued` **never left the
  service**. It looked healthy while silently dropping every event it produced.
- Internal URLs used host-published ports (`catalog:8003`, `wallet:8005`) instead of
  the in-network `:8000`, so Order could not reach either dependency.
- It read `priceMinor`/`developerId` from `/effective-price`, which returns
  `effectivePriceMinor`/`isPublished`; and sent `surchargeMinor` to
  `purchase-split`, which requires `orderId`.
- A bare `except Exception` reported both mismatches as `GAME_NOT_FOUND` and
  `INSUFFICIENT_FUNDS` — schema errors disguised as business outcomes.
- `payload.model_dump()` left UUID objects in the idempotency body, so hashing raised
  *after the money had already moved*.

Order now uses `effectivePriceMinor`, which is what makes festival discounts (US-39)
apply with no change in the order path.

## Contract additions

Two events added to `docs/contracts.md`:

| Event | Producer | Consumer | Why |
|---|---|---|---|
| `forum.post_deleted` | forum | profile | A deleted post otherwise sat in the author's top-5 widget forever |
| `achievement.unlocked` | achievements | profile | Projects badges onto the profile page without a cross-service call |

## Design decisions worth defending in the viva

1. **The profile page makes zero synchronous cross-service calls.** It renders data
   owned by Order, Forum, Catalog and Achievements from three local tables plus one
   Redis lookup. A local `game_titles` projection exists precisely because
   `order.game_purchased` carries `gameId` but not the title — without it, rendering a
   library would require calling Catalog on every read.

2. **A real Transactional Outbox on standalone MongoDB.** Mongo has no multi-document
   transactions, so a separate outbox collection could not be written atomically with
   the post update. Pending events are embedded in the post document and pushed in the
   same `update_one`, which Mongo *does* guarantee is atomic. NFR-06 is true here, not
   approximated.

3. **Optimistic concurrency on forum reactions**, guarded by a `version` field —
   otherwise two simultaneous reactions lose an update and desynchronise the score
   that feeds the profile widget.

4. **Two MinIO clients.** S3 v4 signs the `Host` header, so a URL signed for
   `minio:9000` is rejected when a browser calls `localhost:9000`, and rewriting the
   host invalidates the signature. Signing uses a client bound to the public endpoint.

5. **Achievements required no change to any other service** — it subscribes to nine
   events that already existed. That is NFR-08 demonstrated rather than claimed.

## Remaining gaps (not B3)

- **B2's `trading` and `festival` are unmerged** (`feat/B2-marketplace-festivals`,
  9 commits). Once merged, `smoke.sh` should be 12/12 and the Notification/Achievements
  handlers for `trade.settled` and `item.granted` — already implemented and unit-tested
  — will fire from real trades.
- **Order has no gift or refund HTTP endpoints.** The sagas exist in
  `app/application/sagas.py` but only `POST /orders` is mounted, so US-16, US-17 and
  US-18 cannot be driven through the API. The B3 consumers for those events are
  implemented and verified against published events.
- Email delivery, virus scanning and thumbnails are documented as designed-not-built.
