# B1 — Order, Reviews & Release Lead

**Wave B · Days 4–7 · Branch `feat/b1-order-reviews`**

> You own the flow the examiner will actually watch: a user buys a game, money splits 70/30, the library updates, a projection catches up, a notification fires. You also own the **submission package** — on Day 7 you are the one who makes sure a clean clone runs and the documents match the code.
>
> Wave A is gone. Everything you need is in `docs/HANDOFF.md`, `docs/contracts.md`, `services/catalog/README.md` and `services/wallet/README.md`. Read all four before writing a line.
>
> User stories: **US-15…US-22, US-36**.

---

## 0. Schedule

| When | Task |
|---|---|
| Day 4, 09:00–10:30 | Onboarding: run the stack, read the handoff, get tokens, call Catalog and Wallet by hand |
| Day 4, 10:30–13:00 | Order: domain layer + schema + entitlements |
| Day 4, 13:00–19:00 | 🔴 The purchase saga, end to end |
| Day 5, 09:00–13:00 | Gift flow (+0.2% surcharge) |
| Day 5, 13:00–17:00 | Refund flow (12-hour window) + compensation |
| Day 5, 17:00–19:00 | Order tests; announce `entitlements/check` is live (B3 and B2 may want it) |
| Day 6, 09:00–14:00 | Review service |
| Day 6, 14:00–19:00 | Integration: run the full chain with B2 and B3, fix seams |
| Day 7, 09:00–13:00 | Hardening: circuit breakers, timeouts, saga failure tests |
| Day 7, 13:00–19:00 | 🔴 Release: `demo.sh`, traceability matrix, Phase 1 doc update, clean-clone verify, tag |

If you join on Day 5 instead of Day 4, compress Day 4 and Day 5 into one and drop the Review service's emoji reactions first.

---

## 1. Day 4 morning — onboarding (do not skip)

```bash
git clone <repo> && cd Laeb
git checkout main && git pull
cp .env.example .env
make up            # wait ~45s
bash scripts/smoke.sh
```

Then, by hand, prove to yourself that your two dependencies work:

```bash
BASE=http://localhost:8000/api/v1

# 1. get tokens
ADMIN=$(curl -s -X POST $BASE/identity/auth/login -H 'content-type: application/json' \
  -d '{"username":"admin","password":"admin123"}' | jq -r .accessToken)

# 2. find a published game and its price
curl -s "$BASE/catalog/games?state=Published" | jq
curl -s "$BASE/catalog/games/<id>/effective-price" | jq

# 3. move money directly, then look at the ledger
curl -s -X POST $BASE/wallet/internal/credit -H "Idempotency-Key: $(uuidgen)" \
  -H 'content-type: application/json' \
  -d '{"userId":"<uuid>","amountMinor":10000000,"reason":"TOPUP","refType":"TOPUP","refId":"seed"}'
curl -s $BASE/wallet/wallets/me -H "Authorization: Bearer $TOKEN"
```

If any of that fails, fix it or work around it **first** — a broken dependency discovered on Day 6 costs you the demo. Log what you find in `docs/HANDOFF.md` under "Known gaps".

Create branch: `git checkout -b feat/b1-order-reviews`. **Commit something today.**

---

## 2. Order Service

**Database:** Postgres `orders` · **Port:** 8004 · **Route prefix:** `/api/v1/order`

### 2.1 Tables

```sql
orders(
  id                UUID PRIMARY KEY,
  buyer_id          UUID        NOT NULL,
  recipient_id      UUID        NOT NULL,      -- == buyer_id unless it is a gift
  game_id           UUID        NOT NULL,
  developer_id      UUID        NOT NULL,
  base_price_minor  BIGINT      NOT NULL,      -- effective price from Catalog
  surcharge_minor   BIGINT      NOT NULL DEFAULT 0,   -- 0.2% gift-message fee
  total_minor       BIGINT      NOT NULL,
  is_gift           BOOLEAN     NOT NULL DEFAULT false,
  gift_message      TEXT,
  status            VARCHAR(20) NOT NULL,      -- PENDING|COMPLETED|FAILED|REFUNDED
  wallet_tx_group_id UUID,                     -- 🔴 store this: refunds need it
  failure_reason    VARCHAR(100),
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  completed_at      TIMESTAMPTZ
)
CREATE INDEX ix_orders_buyer ON orders(buyer_id, created_at DESC);

entitlements(
  id          UUID PRIMARY KEY,
  user_id     UUID        NOT NULL,
  game_id     UUID        NOT NULL,
  order_id    UUID        NOT NULL REFERENCES orders(id),
  granted_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  revoked_at  TIMESTAMPTZ,
  UNIQUE (user_id, game_id)          -- 🔴 prevents buying the same game twice
)

refund_requests(
  id           UUID PRIMARY KEY,
  order_id     UUID        NOT NULL REFERENCES orders(id),
  requested_by UUID        NOT NULL,
  status       VARCHAR(20) NOT NULL,   -- APPROVED | REJECTED
  reason       VARCHAR(100),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
)
-- plus: outbox, processed_events, idempotency_keys
```

### 2.2 Domain rules — put these in `app/domain/rules.py`, pure Python, unit-tested

```python
"""Pure domain. No framework imports."""
from datetime import datetime, timedelta, timezone

REFUND_WINDOW_HOURS = 12                 # US-18
GIFT_SURCHARGE_PER_MILLE = 2             # 0.2%  — US-17


def gift_surcharge(price_minor: int) -> int:
    """0.2% of the game price, rounded half up.
    🔴 The Phase 1 report said 200% in two places. That was a documentation bug.
    The project definition says 0.2%. This is the correct value."""
    return (price_minor * GIFT_SURCHARGE_PER_MILLE + 500) // 1000


def gift_total(price_minor: int, has_message: bool) -> tuple[int, int]:
    """Returns (surcharge, total)."""
    surcharge = gift_surcharge(price_minor) if has_message else 0
    return surcharge, price_minor + surcharge


def refund_deadline(purchased_at: datetime) -> datetime:
    return purchased_at + timedelta(hours=REFUND_WINDOW_HOURS)


def is_refundable(purchased_at: datetime, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    return now <= refund_deadline(purchased_at)
```

```python
# tests/test_rules.py
def test_gift_surcharge_is_two_per_mille():
    assert gift_surcharge(500_000) == 1_000        # 0.2% of 500000
    assert gift_surcharge(1_000) == 2
    assert gift_surcharge(0) == 0

def test_refund_window_boundary():
    t = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert is_refundable(t, t + timedelta(hours=11, minutes=59))
    assert not is_refundable(t, t + timedelta(hours=12, seconds=1))
```

### 2.3 Endpoints

| Method | Path | Auth | Body | Notes |
|---|---|---|---|---|
| POST | `/orders` | any | `{gameId}` + `Idempotency-Key` | US-15 |
| POST | `/orders/gift` | any | `{gameId, recipientId, message?}` + `Idempotency-Key` | US-16, US-17 |
| GET | `/orders/me` | any | `?limit=&offset=` | purchase history |
| GET | `/orders/{id}` | owner | — | includes `refundableUntil` |
| POST | `/orders/{id}/refund` | owner | — | US-18 |
| GET | `/library/me` | any | — | active entitlements |
| GET | `/internal/entitlements/check` | any | `?userId=&gameId=` | `{owned: true/false}` |
| GET | `/internal/entitlements/by-user` | any | `?userId=` | `[gameId]` — B3 may use this to backfill |

### 2.4 🔴 The purchase saga (US-15) — orchestration, with compensation

```
1. Validate                 → 409 ALREADY_OWNED if an entitlement exists
2. GET catalog effective-price
                            → 404 GAME_NOT_FOUND
                            → 409 GAME_NOT_PUBLISHED if isPublished == false
3. Create order PENDING     (local tx, commit — so a crash leaves a visible record)
4. POST wallet purchase-split with Idempotency-Key = order.id
                            → 409 INSUFFICIENT_FUNDS  ⇒ order FAILED, return 409
5. Store wallet_tx_group_id, create Entitlement, mark COMPLETED,
   enqueue outbox event  ── ALL IN ONE LOCAL TRANSACTION
6. Return 201
```

**Compensation:** if step 5 throws (for example the `UNIQUE(user_id, game_id)` constraint fires because of a race), you must give the money back:

```python
try:
    with db.begin():
        order.wallet_tx_group_id = tx_group
        db.add(Entitlement(user_id=order.recipient_id, game_id=order.game_id,
                           order_id=order.id))
        order.status = "COMPLETED"
        order.completed_at = datetime.now(timezone.utc)
        enqueue(db, "order.game_purchased", {...}, producer="order")
except Exception:
    # 🔴 SAGA COMPENSATION — the wallet already moved. Undo it.
    wallet_client.reverse(tx_group, reason="ENTITLEMENT_FAILED",
                          idempotency_key=f"{order.id}-compensate")
    order.status = "FAILED"
    order.failure_reason = "ENTITLEMENT_FAILED"
    db.commit()
    raise AppError("PURCHASE_FAILED", "Purchase could not be completed", 500)
```

**Use `order.id` as the wallet `Idempotency-Key`.** If the client retries the same purchase, the wallet recognises the key and does not charge twice. This is the whole point of the pattern — say so in the demo.

**Idempotency on your own endpoint too:** the client sends `Idempotency-Key`; use `shared_kernel.idempotency` so a double-tapped Buy button creates one order, not two.

**Add a deliberate failure switch for the demo.** An env var `DEMO_FAIL_ENTITLEMENT=true` that makes step 5 throw. Then in `demo.sh` you can show: buy → wallet debited → entitlement fails → **money returned to the buyer**, with the ledger proving it. Examiners look specifically for working compensation; most teams claim it and cannot show it.

### 2.5 Gift flow (US-16, US-17)

Same saga, with three differences:
- `recipient_id = body.recipientId`, `is_gift = true`
- `surcharge = gift_surcharge(price)` **only if a message is attached**; `total = price + surcharge`
- The **buyer** is debited `total`; the developer's 70% is calculated on the **base price**, not the total — the surcharge is a platform fee. Call `purchase-split` with `amountMinor = basePrice`, then a separate `debit` of the surcharge with `reason="GIFT_SURCHARGE"`. Two calls, two idempotency keys (`{orderId}-split`, `{orderId}-surcharge`). **Write this decision in your README.**
- Reject `recipientId == buyerId` with 400, and reject a gift to someone who already owns the game with 409.
- Emit both `order.game_purchased` (recipientId = the receiver) and `order.gift_sent`.

### 2.6 Refund flow (US-18, US-36)

```
1. Load the order; 403 if not the buyer
2. 409 ORDER_NOT_COMPLETED unless status == COMPLETED
3. 409 REFUND_WINDOW_EXPIRED unless is_refundable(order.completed_at)
4. POST wallet /internal/reverse {txGroupId: order.wallet_tx_group_id}
     with Idempotency-Key = f"{order.id}-refund"
5. In one local tx: entitlement.revoked_at = now, order.status = REFUNDED,
   refund_requests row, enqueue "order.refund_issued"
6. Return 200 {refundedAmountMinor}
```

The surcharge is **not** refunded (it paid for a service already rendered — the message was delivered). Decide, implement, document. Either choice is defensible; an undocumented choice is not.

### 2.7 Resilience on outbound calls (NFR-02)

Every call to Catalog and Wallet gets a timeout and a circuit breaker:

```python
# app/infrastructure/http.py
import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

TIMEOUT = httpx.Timeout(3.0, connect=1.0)

@retry(stop=stop_after_attempt(3),
       wait=wait_exponential(multiplier=0.2, max=2),
       retry=retry_if_exception_type(httpx.TransportError))
def get_effective_price(game_id: str, correlation_id: str) -> dict:
    with httpx.Client(timeout=TIMEOUT) as c:
        r = c.get(f"http://catalog:8000/api/v1/catalog/games/{game_id}/effective-price",
                  headers={"X-Correlation-Id": correlation_id})
        r.raise_for_status()
        return r.json()
```

🔴 **Never retry a money call on a timeout without the same idempotency key.** Retrying `purchase-split` is safe *only* because the key is stable. Add that as a comment in the code — it is exactly the kind of thing a viva question targets.

Add a simple circuit breaker in `shared_kernel` (open after 5 consecutive failures, half-open after 30s) and wrap both clients. Twenty lines. It satisfies NFR-02 and it is visible in the code review.

---

## 3. Review Service (Day 6 morning)

**Database:** MongoDB `review` · **Port:** 8006 · **Route prefix:** `/api/v1/review`

Covers **US-19…US-22**.

### 3.1 Collections

```javascript
// reviews
{ _id, gameId, authorId, authorUsername, verdict: "LIKE"|"DISLIKE",
  text: "...", reactions: { "👍": ["userId"], "🔥": ["userId"] },
  createdAt, updatedAt }
db.reviews.createIndex({ gameId: 1, createdAt: -1 })
db.reviews.createIndex({ gameId: 1, authorId: 1 }, { unique: true })  // one review per user per game

// ownership   ← 🔴 the local projection, built from events
{ _id: "userId:gameId", userId, gameId, grantedAt }

// processed_events
{ _id: eventId, processedAt }
```

### 3.2 🔴 Ownership is checked against the projection, never by calling Order

This is the loose-coupling decision from Phase 1 §3.2. **Implement it exactly as documented** — the report claims it and conformance is graded.

```python
def assert_owns(db, user_id: str, game_id: str) -> None:
    if db.ownership.find_one({"_id": f"{user_id}:{game_id}"}) is None:
        raise AppError("NOT_GAME_OWNER",
                       "Only users who own this game can review it", 403)
```

Worker consumes on queue `q.review`:
- `order.game_purchased` → upsert `{_id: f"{recipientId}:{gameId}"}`
- `order.refund_issued` → delete it (a refunded user no longer owns the game)

Both guarded by `claim(event_id)` for idempotency.

### 3.3 Endpoints

| Method | Path | Auth | Body | Notes |
|---|---|---|---|---|
| POST | `/games/{gameId}/reviews` | owner of the game | `{verdict, text}` | US-19, US-20 |
| GET | `/games/{gameId}/reviews` | public | `?limit=&offset=` | US-21 |
| GET | `/games/{gameId}/reviews/summary` | public | — | `{likes, dislikes, total}` |
| PUT | `/reviews/{id}` | author | `{verdict, text}` | edit own review |
| POST | `/reviews/{id}/reactions` | any | `{emoji}` | US-22 |
| DELETE | `/reviews/{id}/reactions` | any | — | remove own reaction |

**Validation that is explicitly required by the spec:**
- `verdict` ∈ {LIKE, DISLIKE} — **mandatory**, no default
- `text` — **mandatory**, non-empty after trim, ≥ 10 characters. The requirement says the critic *must* explain their opinion; enforce it.
- Non-owner → **403** (US-20 is a whole user story about rejecting this)
- Second review of the same game by the same user → **409**, point them at `PUT`

Reactions: one emoji per user per review (a second reaction replaces the first). Store as `{emoji: [userIds]}` and use `$addToSet` / `$pull`.

---

## 4. Day 6 afternoon — integration

Sit with B2 and B3 and run the whole chain end to end:

```
register → grant DEVELOPER → submit game → support approves → developer prices →
support publishes → buyer tops up → buyer purchases → 70/30 in the ledger →
profile projection shows the game → notification created → buyer reviews →
another user reacts → buyer refunds within 12h → entitlement revoked →
ledger reversed → profile projection drops the game → review ownership removed
```

Every broken seam you find here is a seam that would have broken in the demo. Fix them together, then write the whole chain into `scripts/demo.sh`.

---

## 5. Day 7 — the release (you own this)

### 5.1 Morning — hardening

- [ ] Saga compensation test: force `DEMO_FAIL_ENTITLEMENT=true`, buy, assert balance restored and no entitlement
- [ ] Idempotency test: same `Idempotency-Key` twice → one order, one ledger group
- [ ] Concurrency test: two simultaneous purchases of the same game by one user → exactly one succeeds
- [ ] Circuit breaker: `docker compose stop wallet`, attempt a purchase, assert a clean 503 within 3 seconds (not a 30-second hang) — this is NFR-02 evidence
- [ ] Every service still `/health` green after the chaos

### 5.2 Afternoon — the submission package

**a) `scripts/demo.sh`** — one labelled section per user-story group, every assertion checked, exits non-zero on any failure. It must cover **all 39 stories**. This script *is* your demo; rehearse it once.

**b) `docs/traceability.md`** — the table that makes conformance checking easy for the grader:

| US | Requirement | Service | Endpoint / mechanism | Test | Demo step |
|---|---|---|---|---|---|
| US-15 | Buy with wallet balance | order | `POST /orders` | `test_purchase_saga` | demo.sh §3.1 |
| US-14 | 70/30 split | wallet | `POST /internal/purchase-split` | `test_split_sums_exactly` | demo.sh §3.2 |
| … | (all 39 rows) | | | | |

**c) Update `Phase 1 Report.md`** — this is graded. Add a **changelog section at the end** listing every deviation and its reason:

- 🔴 **§3.2 and §5.1 — the gift surcharge.** The report says "200% surcharge = 3× total" in the Order Service row and in the traceability table. The project definition says **0.2%**. US-17 in the same report already says 0.2%. **Fix both places to 0.2%** — this is a contradiction inside our own document and it is exactly what a conformance check catches.
- §3.2, §5.2 — Elasticsearch replaced by Postgres FTS and MongoDB text indexes (ADR-03)
- §3.2 — internal gRPC replaced by REST/JSON (ADR-04)
- §3.2 — Publishing Workflow merged into Catalog (§5.3 already anticipated this; record it as done)
- §3.3 — one Postgres instance with a database and user per service (ADR-02)
- §4.2 — the SPA in the container diagram: mark it as a consumer of the public API, out of scope for Phase 2
- §6 — state which bonus feature was implemented
- **Anything the Phase 1 grading feedback raised** — mandatory per the project definition

**d) `README.md`** at the repo root — what the system is, the architecture diagram, `docker compose up`, how to run the demo, the service table, all the UI URLs.

**e) Clean-clone verification** — on a *different machine*:

```bash
cd /tmp && rm -rf verify && git clone <repo> verify && cd verify
cp .env.example .env && make up && sleep 60
bash scripts/smoke.sh && bash scripts/demo.sh
```

**If this does not pass, nothing else matters.** Leave two hours for it.

**f) Tag and record** — `git tag -a phase2-final -m "Phase 2 submission"`, push, record the demo walkthrough.

### 5.3 Final checklist

- [ ] All 39 user stories work through the gateway
- [ ] `docker compose up` from a clean clone, one command
- [ ] Phase 1 report updated, changelog included, 0.2% fixed
- [ ] Traceability matrix complete
- [ ] Every team member has commits spread across their working days (**check `git shortlog -sn` and `git log --format='%an %ad'`**)
- [ ] Tests pass in CI
- [ ] Bonus features documented (K8s from B2, Achievements from B3)
- [ ] Demo recorded

---

## 6. If you get blocked

| Symptom | Fix |
|---|---|
| Catalog/Wallet behaves unexpectedly | Read `services/<name>/README.md` first — A2 and A3 wrote the integration guide there for you |
| `UNIQUE(user_id, game_id)` fires on a legitimate purchase | The user already owns it — return 409 `ALREADY_OWNED` before touching the wallet |
| Money moved but the order failed | Your compensation path isn't running. Test it deliberately with `DEMO_FAIL_ENTITLEMENT` |
| Duplicate orders on double-click | You skipped `shared_kernel.idempotency` on your own endpoint |
| Mongo `unique` index rejects a valid second review | It should — one review per user per game. Use `PUT` to edit |
| Ownership projection empty | Check `q.review` bindings in the RabbitMQ UI and that the worker container is running |
| Out of time on Day 7 | Cut in this order: review emoji reactions → the demo recording → the circuit breaker. **Never cut the Phase 1 doc update or the clean-clone verification.** |
