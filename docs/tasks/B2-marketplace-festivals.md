# B2 — Marketplace & Festivals

**Wave B · Days 4–7 · Branch `feat/b2-trading-festivals`**

> You own the hardest single algorithm in the project — the **5-minute matching engine** — and the cleanest demonstration of event-driven decoupling — **festivals changing prices without Order or Catalog code changing**. You also own the Kubernetes bonus.
>
> Your dependency is Wallet, which already exists. Read `services/wallet/README.md` §"For B2" before you write the settlement saga.
>
> User stories: **US-23…US-28, US-37, US-38, US-39 (the discount half)**.

---

## 0. Schedule

| When | Task |
|---|---|
| Day 4, 09:00–10:30 | Onboarding: run the stack, read the handoff, exercise Wallet by hand |
| Day 4, 10:30–19:00 | 🔴 The matching algorithm as a **pure function**, with unit tests. No database yet. |
| Day 5, 09:00–14:00 | Items, grants (arbitrary + random), inventory |
| Day 5, 14:00–19:00 | Order book: buy/sell orders, reservation, cancellation |
| Day 6, 09:00–14:00 | Scheduler + Redis distributed lock + `trade.matched` |
| Day 6, 14:00–19:00 | Settlement saga with Wallet; integration with B1/B3 |
| Day 7, 09:00–13:00 | Festival service |
| Day 7, 13:00–17:00 | Kubernetes manifests (bonus, +0.4) |
| Day 7, 17:00–19:00 | READMEs, PR, help B1 with the release |

Writing the matcher **first, as a pure function with tests**, before any database or HTTP code, is deliberate. It is the piece most likely to be subtly wrong, and it is the piece you can verify fastest in isolation.

---

## 1. Day 4 — the matching algorithm

### 1.1 What the requirement actually says

From the project definition §1.5, verbatim in meaning:

- Every **5 minutes** the system matches buy requests against sell requests.
- If a buy and a sell have **exactly the same price**, they are matched and processed.
- If a buy price is **higher** than a sell price, they are matched **by minimum difference**, and the buyer pays **the price the seller set** (which is lower than the buyer's own).

The elegant consequence: **rule (a) is just rule (b) with a difference of zero.** If you always select the pair with the minimum `buy.price − sell.price` among all pairs where `buy.price >= sell.price`, exact matches (difference 0) are naturally selected first. One rule, not two. Say this in the report — it shows you understood the requirement rather than transcribing it.

### 1.2 `services/trading/app/domain/matching.py` — pure, no imports

```python
"""The 5-minute matching engine. Pure domain: no database, no framework, no clock.
Deterministic and fully unit-testable."""
from dataclasses import dataclass


@dataclass
class BookOrder:
    id: str
    user_id: str
    price_minor: int
    quantity: int          # remaining, unfilled
    created_at: float      # epoch seconds; used only for tie-breaking


@dataclass(frozen=True)
class Match:
    buy_order_id: str
    sell_order_id: str
    buyer_id: str
    seller_id: str
    price_minor: int       # 🔴 always the SELLER's price
    quantity: int


def match_orders(buys: list[BookOrder], sells: list[BookOrder]) -> list[Match]:
    """Repeatedly select the eligible (buy, sell) pair with the smallest price
    difference and settle it at the seller's price, until no eligible pair remains.

    Eligible means buy.price_minor >= sell.price_minor.
    Ties are broken by oldest buy, then oldest sell (fairness: first come, first served).
    A user never trades with themselves.
    Partial fills are supported; the remainder stays on the book.
    """
    buys = [b for b in buys if b.quantity > 0]
    sells = [s for s in sells if s.quantity > 0]
    matches: list[Match] = []

    while True:
        best: tuple[int, float, float, BookOrder, BookOrder] | None = None
        for b in buys:
            if b.quantity <= 0:
                continue
            for s in sells:
                if s.quantity <= 0 or s.user_id == b.user_id:
                    continue
                if b.price_minor < s.price_minor:
                    continue
                candidate = (b.price_minor - s.price_minor, b.created_at, s.created_at, b, s)
                if best is None or candidate[:3] < best[:3]:
                    best = candidate
        if best is None:
            return matches

        _, _, _, buy, sell = best
        qty = min(buy.quantity, sell.quantity)
        matches.append(Match(
            buy_order_id=buy.id, sell_order_id=sell.id,
            buyer_id=buy.user_id, seller_id=sell.user_id,
            price_minor=sell.price_minor,      # 🔴 seller's price, per the spec
            quantity=qty,
        ))
        buy.quantity -= qty
        sell.quantity -= qty
```

### 1.3 Tests — write all of these

```python
# tests/test_matching.py
from app.domain.matching import BookOrder, match_orders

def b(i, u, p, q=1, t=0.0): return BookOrder(i, u, p, q, t)

def test_exact_price_match():
    m = match_orders([b("b1", "u1", 100)], [b("s1", "u2", 100)])
    assert len(m) == 1 and m[0].price_minor == 100

def test_buyer_pays_sellers_lower_price():
    m = match_orders([b("b1", "u1", 150)], [b("s1", "u2", 100)])
    assert m[0].price_minor == 100          # NOT 150, NOT 125

def test_minimum_difference_wins():
    # buyer at 150 should match the 140 seller (diff 10), not the 100 seller (diff 50)
    m = match_orders([b("b1", "u1", 150)], [b("s1", "u2", 100), b("s2", "u3", 140)])
    assert m[0].sell_order_id == "s2" and m[0].price_minor == 140

def test_no_match_when_buy_below_sell():
    assert match_orders([b("b1", "u1", 90)], [b("s1", "u2", 100)]) == []

def test_no_self_trade():
    assert match_orders([b("b1", "u1", 100)], [b("s1", "u1", 100)]) == []

def test_partial_fill_leaves_remainder():
    buys, sells = [b("b1", "u1", 100, q=5)], [b("s1", "u2", 100, q=2)]
    m = match_orders(buys, sells)
    assert len(m) == 1 and m[0].quantity == 2
    assert buys[0].quantity == 3            # stays open

def test_oldest_order_wins_a_tie():
    m = match_orders([b("b1", "u1", 100, t=1.0), b("b2", "u3", 100, t=0.0)],
                     [b("s1", "u2", 100)])
    assert m[0].buy_order_id == "b2"

def test_multiple_rounds():
    m = match_orders([b("b1", "u1", 100), b("b2", "u3", 120)],
                     [b("s1", "u2", 90), b("s2", "u4", 110)])
    assert len(m) == 2

def test_empty_book():
    assert match_orders([], []) == []
```

`pytest services/trading/tests/test_matching.py -v` must be green **before you write any database code**. Commit it on its own — it is a clean, visible piece of work in the git history.

---

## 2. Trading Service

**Database:** Postgres `trading` + Redis · **Port:** 8007 · **Route prefix:** `/api/v1/trading`

### 2.1 Tables

```sql
items(
  id          UUID PRIMARY KEY,
  game_id     UUID        NOT NULL,
  developer_id UUID       NOT NULL,
  name        VARCHAR(100) NOT NULL,
  description TEXT,
  icon_url    VARCHAR(500),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
)   -- 🔴 no price column. US-23: items have no default price.

holdings(
  user_id  UUID   NOT NULL,
  item_id  UUID   NOT NULL REFERENCES items(id),
  quantity INT    NOT NULL DEFAULT 0 CHECK (quantity >= 0),
  reserved INT    NOT NULL DEFAULT 0 CHECK (reserved >= 0),   -- locked by open sell orders
  PRIMARY KEY (user_id, item_id)
)

book_orders(
  id           UUID PRIMARY KEY,
  item_id      UUID        NOT NULL REFERENCES items(id),
  user_id      UUID        NOT NULL,
  side         VARCHAR(4)  NOT NULL,     -- BUY | SELL
  price_minor  BIGINT      NOT NULL CHECK (price_minor > 0),
  quantity     INT         NOT NULL CHECK (quantity > 0),
  filled       INT         NOT NULL DEFAULT 0,
  status       VARCHAR(12) NOT NULL DEFAULT 'OPEN',  -- OPEN|PARTIAL|FILLED|CANCELLED
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
)
CREATE INDEX ix_book_open ON book_orders(item_id, side, status)
  WHERE status IN ('OPEN','PARTIAL');

trades(
  id            UUID PRIMARY KEY,
  item_id       UUID        NOT NULL,
  buy_order_id  UUID        NOT NULL,
  sell_order_id UUID        NOT NULL,
  buyer_id      UUID        NOT NULL,
  seller_id     UUID        NOT NULL,
  price_minor   BIGINT      NOT NULL,
  quantity      INT         NOT NULL,
  status        VARCHAR(20) NOT NULL DEFAULT 'PENDING_PAYMENT',
                            -- PENDING_PAYMENT | SETTLED | FAILED
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  settled_at    TIMESTAMPTZ
)

match_cycles(
  id           UUID PRIMARY KEY,
  started_at   TIMESTAMPTZ NOT NULL,
  finished_at  TIMESTAMPTZ,
  matches_made INT NOT NULL DEFAULT 0,
  duration_ms  INT
)   -- feeds the NFR-05 metric and gives you something to show the examiner
-- plus: outbox, processed_events
```

### 2.2 Endpoints

| Method | Path | Auth | Body | US |
|---|---|---|---|---|
| POST | `/games/{gameId}/items` | DEVELOPER (owner) | `{name, description, iconUrl}` | US-23 |
| GET | `/games/{gameId}/items` | public | — | |
| GET | `/items/{id}` | public | — | |
| POST | `/items/{id}/grants` | DEVELOPER (owner) | see below | US-24 |
| GET | `/inventory/me` | any | — | |
| GET | `/inventory/{userId}` | any | — | |
| POST | `/orders/buy` | any | `{itemId, priceMinor, quantity}` | US-25 |
| POST | `/orders/sell` | any | `{itemId, priceMinor, quantity}` | US-26 |
| GET | `/orders/me` | any | `?status=` | |
| DELETE | `/orders/{id}` | owner | — | cancel, releases reservation |
| GET | `/items/{id}/orderbook` | public | — | `{buys:[{price,qty}], sells:[...]}` |
| GET | `/trades` | any | `?itemId=&limit=` | trade history |
| GET | `/match-cycles` | any | `?limit=20` | **show this in the demo** |
| POST | `/internal/run-match-cycle` | ADMIN | — | 🔴 manual trigger — see below |

> 🔴 **Build `POST /internal/run-match-cycle` and never skip it.** Nobody will wait 5 minutes during a demo or a test. The scheduler and this endpoint call the exact same function. The scheduler proves the requirement; the endpoint makes it demonstrable.

### 2.3 Item grants (US-24) — arbitrary *or* random, both required

```json
POST /items/{id}/grants
{
  "recipientMode": "EXPLICIT" | "RANDOM",
  "userIds": ["..."],          // EXPLICIT only
  "userCount": 10,             // RANDOM only — pick this many users at random
  "quantityMode": "FIXED" | "RANDOM",
  "quantity": 3,               // FIXED only
  "minQuantity": 1,            // RANDOM only
  "maxQuantity": 5
}
```

All four combinations must work — the requirement says "to an arbitrary **or random** set of players, in arbitrary **or random** quantities". For `RANDOM` recipients, fetch the candidate user list from Identity: `GET /api/v1/identity/users` (A2 built this endpoint for exactly this purpose — see `services/identity/README.md`). Seed `random` from the request for reproducibility if you like, but do not over-engineer.

Emit `item.granted` per recipient, via the outbox, in the same transaction as the holdings update.

### 2.4 Order placement rules

**Sell order (US-26):** the user must actually hold the item.
```python
holding = get_holding(db, user_id, item_id, lock=True)
available = holding.quantity - holding.reserved
if available < body.quantity:
    raise AppError("INSUFFICIENT_ITEMS",
                   f"You have {available} available, tried to sell {body.quantity}", 409)
holding.reserved += body.quantity        # 🔴 reserve now, or the same item sells twice
```

**Buy order (US-25):** any user, any price. Do *not* reserve funds at order time — funds are checked at settlement by Wallet. Document this: it means a buy order can fail at settlement if the user has spent their balance in the meantime, and your saga handles that path (§2.6).

**Cancellation:** releases the reservation, sets status CANCELLED. Only OPEN or PARTIAL orders can be cancelled.

### 2.5 🔴 The cycle: scheduler + distributed lock (US-27, NFR-05)

In `app/worker.py`:

```python
import time, uuid
from apscheduler.schedulers.background import BackgroundScheduler
from redis import Redis

from shared_kernel.config import settings

LOCK_KEY = "trading:match-cycle:lock"
LOCK_TTL_SECONDS = 280          # < 300 so a crashed holder cannot block the next cycle forever


def run_cycle_with_lock() -> None:
    """Guarded entry point. Both the scheduler and the manual endpoint call this."""
    redis = Redis.from_url(settings.redis_url)
    token = str(uuid.uuid4())
    if not redis.set(LOCK_KEY, token, nx=True, ex=LOCK_TTL_SECONDS):
        log.warning("previous match cycle still running; skipping this tick")
        return
    started = time.monotonic()
    try:
        matches = run_match_cycle()          # the real work
    finally:
        duration_ms = int((time.monotonic() - started) * 1000)
        MATCH_CYCLE_DURATION.observe(duration_ms / 1000)     # Prometheus histogram
        record_cycle(started, duration_ms, len(matches))
        if redis.get(LOCK_KEY) == token.encode():            # only release our own lock
            redis.delete(LOCK_KEY)
        if duration_ms > 240_000:
            log.error("MATCH CYCLE APPROACHING 5-MINUTE SLA: %d ms", duration_ms)


scheduler = BackgroundScheduler()
scheduler.add_job(run_cycle_with_lock, "interval", minutes=5, id="match-cycle",
                  max_instances=1, coalesce=True)
scheduler.start()
```

**Why the lock exists (this is a viva question):** if a cycle takes longer than 5 minutes, the next tick would start while the first is still running, and the same orders would be processed twice — money and items duplicated. The lock makes overlap impossible. The TTL is shorter than the interval so a crashed worker cannot deadlock the book forever. This is NFR-05 and it is called out by name in the Phase 1 report.

Expose the metric:
```python
from prometheus_client import Histogram
MATCH_CYCLE_DURATION = Histogram("trading_match_cycle_duration_seconds",
                                 "Duration of the marketplace matching cycle")
```
A1 already left a Grafana panel waiting for this exact metric name.

`run_match_cycle()` itself:
1. `SELECT DISTINCT item_id FROM book_orders WHERE status IN ('OPEN','PARTIAL')`
2. For each item: load open buys and sells **`WITH FOR UPDATE`** (row-level locking during the cycle, as the Phase 1 report specifies)
3. Convert to `BookOrder`, call `match_orders(...)` — the pure function you already tested
4. For each `Match`: write a `trades` row (PENDING_PAYMENT), update `filled`/`status` on both book orders, `enqueue("trade.matched", ...)`
5. Commit once per item

### 2.6 🔴 The settlement saga (US-28 — atomicity)

```
trading  ──trade.matched──▶  wallet
                              transfers priceMinor × quantity, buyer → seller
wallet   ──trade.payment_settled {tradeId, ok, reason}──▶  trading
   ok=true  → transfer the item, release the reservation, trade SETTLED,
              emit trade.settled
   ok=false → release the reservation, reopen the buy order (or cancel it),
              trade FAILED. 🔴 No item moves, no money moves.
```

```python
def handle_payment_settled(env):
    p = env.payload
    with session_factory()() as db:
        if not claim(db, env.eventId):
            return
        trade = db.get(Trade, p["tradeId"])
        if trade is None or trade.status != "PENDING_PAYMENT":
            return                                   # already handled, or unknown
        if p["ok"]:
            seller = get_holding(db, trade.seller_id, trade.item_id, lock=True)
            buyer = get_or_create_holding(db, trade.buyer_id, trade.item_id, lock=True)
            seller.quantity -= trade.quantity
            seller.reserved -= trade.quantity        # release what we reserved
            buyer.quantity += trade.quantity
            trade.status = "SETTLED"
            trade.settled_at = datetime.now(timezone.utc)
            enqueue(db, "trade.settled", {...}, producer="trading")
        else:
            release_reservation(db, trade)           # COMPENSATION
            reopen_buy_order(db, trade.buy_order_id)
            trade.status = "FAILED"
        db.commit()
```

**Demonstrate the failure path.** Set a buyer's balance below their bid, run a cycle, and show that the trade fails cleanly: no item transferred, no money moved, the seller's reservation released, the order book consistent. US-28 says *"neither funds nor items may be lost"* — this is how you prove it.

---

## 3. Festival Service (Day 7 morning)

**Database:** Postgres `festival` · **Port:** 8009 · **Route prefix:** `/api/v1/festival`

Covers **US-37, US-38, US-39**. Small service, high demo value.

### 3.1 Tables

```sql
festivals(
  id         UUID PRIMARY KEY,
  name       VARCHAR(150) NOT NULL,
  description TEXT,
  starts_at  TIMESTAMPTZ NOT NULL,
  ends_at    TIMESTAMPTZ NOT NULL,
  status     VARCHAR(12) NOT NULL DEFAULT 'DRAFT',   -- DRAFT|ACTIVE|ENDED
  created_by UUID        NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (ends_at > starts_at)
)

festival_entries(
  festival_id      UUID NOT NULL REFERENCES festivals(id),
  game_id          UUID NOT NULL,
  developer_id     UUID NOT NULL,
  discount_percent INT  NOT NULL CHECK (discount_percent BETWEEN 0 AND 100),
  status           VARCHAR(12) NOT NULL DEFAULT 'PENDING',  -- PENDING|APPROVED|REJECTED
  decided_at       TIMESTAMPTZ,
  PRIMARY KEY (festival_id, game_id)
)
-- plus: outbox
```

### 3.2 Endpoints

| Method | Path | Auth | Body | US |
|---|---|---|---|---|
| POST | `/festivals` | SUPPORT/ADMIN | `{name, description, startsAt, endsAt}` | US-37 |
| POST | `/festivals/{id}/entries` | SUPPORT/ADMIN | `{gameId, discountPercent}` | US-37 |
| GET | `/festivals` | public | `?status=ACTIVE` | US-39 |
| GET | `/festivals/{id}` | public | — | includes entries + statuses |
| GET | `/festivals/entries/pending` | DEVELOPER | — | the developer's approval inbox |
| POST | `/festivals/{id}/entries/{gameId}/approve` | DEVELOPER (owner) | — | **US-38** |
| POST | `/festivals/{id}/entries/{gameId}/reject` | DEVELOPER (owner) | — | US-38 |
| POST | `/internal/festivals/{id}/activate` | ADMIN | — | manual trigger for the demo |

**Rules:**
- `discount_percent` up to and including **100** — the requirement explicitly allows games to become free.
- Only the **owning developer** may approve (`developer_id` comes from Catalog's `GET /games/internal/{id}/summary`). This is the whole of US-38.
- A festival activates with **only its APPROVED entries**. Pending and rejected entries are excluded from the event.

### 3.3 Events and the scheduler

An APScheduler job every minute: activate festivals whose `starts_at` has passed and are still DRAFT; end festivals whose `ends_at` has passed.

```python
enqueue(db, "festival.started", {
    "festivalId": f.id,
    "startsAt": f.starts_at.isoformat(),
    "endsAt": f.ends_at.isoformat(),
    "entries": [{"gameId": e.game_id, "discountPercent": e.discount_percent}
                for e in approved_entries],
}, producer="festival")

enqueue(db, "festival.ended", {"festivalId": f.id}, producer="festival")
```

**A2 already wrote and tested Catalog's consumer for these two events** — see `services/catalog/README.md` for the exact payload it expects and the hand-testing procedure. Match it exactly. Then verify the round trip:

```bash
# before
curl -s $BASE/catalog/games/$GID/effective-price   # discountPercent: 0
# create festival, add entry, developer approves, activate
curl -s -X POST $BASE/festival/internal/festivals/$FID/activate -H "Authorization: Bearer $ADMIN"
sleep 3
# after
curl -s $BASE/catalog/games/$GID/effective-price   # discountPercent: 30, price reduced
# and now buy it — Order pays the discounted price with ZERO code changes anywhere
```

That last line is the point. **Say it out loud in the demo**: adding festivals required no change to Order, Wallet, or the purchase saga. That is NFR-08 demonstrated, not claimed.

---

## 4. Kubernetes (Day 7 afternoon — bonus, +0.4)

Only start this once Trading and Festival are green. Put everything in `deploy/k8s/`.

```
deploy/k8s/
├── namespace.yaml
├── configmap.yaml          # non-secret env shared by all services
├── secret.yaml             # JWT_SECRET, DB passwords (base64; note in README that
│                           #   production would use a real secret manager)
├── infra/                  # postgres, mongo, redis, rabbitmq, minio (StatefulSet or
│                           #   Deployment + PVC — Deployment + PVC is fine here)
├── services/               # one Deployment + one Service per microservice
├── ingress.yaml            # path-based routing mirroring the Traefik rules
└── hpa-catalog.yaml
```

Deployment template per service — 2 replicas, resource requests/limits, liveness on `/health`, readiness on `/ready`, env from ConfigMap + Secret.

**The HPA is the piece that earns the mark**, because it maps directly onto NFR-01:

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: catalog
spec:
  scaleTargetRef: { apiVersion: apps/v1, kind: Deployment, name: catalog }
  minReplicas: 2
  maxReplicas: 10
  metrics:
    - type: Resource
      resource: { name: cpu, target: { type: Utilization, averageUtilization: 70 } }
```

Write `deploy/k8s/README.md` explaining the mapping and, explicitly, **why Catalog gets the HPA**: NFR-01 says festivals cause traffic spikes on the store while the forum's load is steady, so read-heavy Catalog scales independently of write-heavy Wallet. That sentence is worth more than the YAML.

Validate with `kubectl apply --dry-run=client -f deploy/k8s/ -R` (works without a cluster). If you have `kind` or Docker Desktop Kubernetes, actually deploy it and screenshot `kubectl get pods` for the report.

---

## 5. Definition of done

- [ ] `pytest services/trading/tests/` green, matcher tests included
- [ ] All four grant modes work (explicit/random × fixed/random)
- [ ] Sell order without holdings → 409; reservation prevents double-selling
- [ ] Matching demonstrable via `POST /internal/run-match-cycle`
- [ ] Buyer at 150 vs seller at 100 settles at **100** — verify in the ledger
- [ ] Failed settlement leaves no item moved and no money moved
- [ ] `trading_match_cycle_duration_seconds` visible in Prometheus at :9090
- [ ] `GET /match-cycles` shows real cycle history
- [ ] Festival → Catalog discount → discounted purchase round trip works
- [ ] 100% discount makes a game free and it can still be purchased
- [ ] `services/trading/README.md` and `services/festival/README.md` written
- [ ] K8s manifests pass `--dry-run=client`
- [ ] Commits spread across Days 4–7

---

## 6. If you get blocked

| Symptom | Fix |
|---|---|
| Waiting on infrastructure | Work on `matching.py` and its tests — pure Python, no dependencies at all |
| Trades stuck at PENDING_PAYMENT | Wallet never replied. Check `q.wallet` bindings and that `wallet-worker` is running. Per `services/wallet/README.md`, Wallet always emits `trade.payment_settled`, success **or** failure |
| Item sold twice | You didn't reserve on sell-order placement, or didn't lock the holding row |
| Cycles overlap | Redis lock missing or the TTL exceeds the interval. TTL must be < 300s |
| Deadlocks during a cycle | Lock rows in a consistent order — sort book orders by id before `FOR UPDATE` |
| Matcher too slow with a big book | It's O(n·m) per match. For the demo scale it's fine; note the optimisation (sort + two pointers) in the README as future work and let the metric prove the current time |
| Can't test Festival → Catalog | Publish `festival.started` by hand from the RabbitMQ UI, using the payload in `services/catalog/README.md` |
| Out of time on Day 7 | Cut in this order: Kubernetes → festival scheduler (keep the manual `activate` endpoint) → `GET /match-cycles`. **Never cut the matching engine or the settlement saga.** |
