# A3 — Wallet & Payments

**Wave A · Days 1–2 · Branch `feat/a3-wallet`**

> You own the money. Every other financial rule in the project ultimately lands in your ledger: the 70/30 revenue split, the 12-hour refund reversal, gift surcharges, and marketplace trade settlement. This service has the strictest correctness requirement in the system (**NFR-03**) and the only one where a bug is not a bug but a lost payment.
>
> Two services call you synchronously and neither exists yet — **Order (B1, Day 4)** and **Trading (B2, Day 6)**. Your API contract and your README are how they integrate without you. Take that seriously.
>
> User stories: **US-14, US-28 (settlement half), US-34, US-35, US-36**.

---

## 0. Schedule

| When | Task |
|---|---|
| Day 1, 09:00–12:00 | Domain layer — **pure Python, no framework**. Not blocked by A1. |
| Day 1, 12:00–13:00 | A1 pushes the template. Wire your service up, `/health` green. |
| Day 1, 13:00–16:00 | Accounts, append-only ledger, internal debit/credit with idempotency |
| Day 1, 16:00–19:00 | 🔴 The 70/30 purchase split in one ACID transaction + tests |
| Day 2, 09:00–11:00 | Top-up via mock PSP (initiate + webhook) |
| Day 2, 11:00–13:00 | Gift cards (single-use, concurrency-safe) |
| Day 2, 13:00–15:00 | Reversal endpoint (refunds) + `trade.matched` consumer |
| Day 2, 15:00–17:00 | Tests: idempotency replay, double-spend, ledger balance invariant |
| Day 2, 17:00–19:00 | `services/wallet/README.md` — **the integration guide for B1 and B2** — PR, merge |

---

## 1. Day 1 morning — the domain layer (do this before A1's template lands)

### The three rules that make this service correct

**1. All money is an integer of minor units.** No floats, ever, anywhere. Use `shared_kernel.money`.

**2. The ledger is append-only.** You `INSERT` ledger rows. You never `UPDATE` and never `DELETE` one. A refund is not an edit — it is a new pair of reversing rows. This is NFR-07 and it is what makes the platform able to *prove* what happened in a dispute.

**3. Double-entry: every transaction group sums to zero.** A purchase of 500,000 writes three rows — buyer −500,000, developer +350,000, platform +150,000 — and they add up to 0. Make this a database-backed assertion in your tests.

`services/wallet/app/domain/model.py`:

```python
"""Pure domain. No framework imports in this file."""
from dataclasses import dataclass
from enum import StrEnum

DEVELOPER_SHARE_PERCENT = 70


class Direction(StrEnum):
    DEBIT = "DEBIT"      # money leaves the account  (negative)
    CREDIT = "CREDIT"    # money enters the account  (positive)


class DomainError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        self.code, self.message, self.status = code, message, status


@dataclass(frozen=True)
class Entry:
    account_id: str
    direction: Direction
    amount_minor: int

    def signed(self) -> int:
        return self.amount_minor if self.direction is Direction.CREDIT else -self.amount_minor


def assert_balanced(entries: list[Entry]) -> None:
    """Double-entry invariant. Call before persisting ANY transaction group."""
    total = sum(e.signed() for e in entries)
    if total != 0:
        raise DomainError("LEDGER_UNBALANCED",
                          f"Transaction group does not sum to zero (got {total})", 500)


def split_revenue(amount_minor: int) -> tuple[int, int]:
    """70% developer / 30% platform, summing to exactly amount_minor. US-14."""
    if amount_minor < 0:
        raise DomainError("NEGATIVE_AMOUNT", "Amount must be non-negative")
    developer = amount_minor * DEVELOPER_SHARE_PERCENT // 100
    platform = amount_minor - developer      # remainder goes to the platform, never lost
    return developer, platform


def purchase_entries(buyer_account: str, developer_account: str, platform_account: str,
                     amount_minor: int) -> list[Entry]:
    dev, plat = split_revenue(amount_minor)
    entries = [
        Entry(buyer_account,     Direction.DEBIT,  amount_minor),
        Entry(developer_account, Direction.CREDIT, dev),
        Entry(platform_account,  Direction.CREDIT, plat),
    ]
    assert_balanced(entries)
    return entries


def reverse(entries: list[Entry]) -> list[Entry]:
    """US-36: a refund reverses the original entries. Buyer P+, developer 0.7P-, platform 0.3P-."""
    flip = {Direction.DEBIT: Direction.CREDIT, Direction.CREDIT: Direction.DEBIT}
    return [Entry(e.account_id, flip[e.direction], e.amount_minor) for e in entries]


def ensure_sufficient(balance_minor: int, amount_minor: int) -> None:
    if balance_minor < amount_minor:
        raise DomainError("INSUFFICIENT_FUNDS",
                          f"Balance {balance_minor} is less than {amount_minor}", 409)
```

`services/wallet/tests/test_domain.py` — write these now, they run with no Docker:

```python
import pytest
from app.domain.model import (Direction, DomainError, assert_balanced,
                              purchase_entries, reverse, split_revenue)

@pytest.mark.parametrize("amount,dev,plat", [
    (1000, 700, 300),
    (100, 70, 30),
    (1, 0, 1),          # rounding: platform absorbs the remainder
    (999, 699, 300),    # 999*70//100 = 699, platform = 300
    (0, 0, 0),
])
def test_split_sums_exactly(amount, dev, plat):
    assert split_revenue(amount) == (dev, plat)
    assert dev + plat == amount          # 🔴 the invariant that matters

def test_purchase_is_balanced():
    assert_balanced(purchase_entries("b", "d", "p", 500_000))

def test_reversal_cancels_the_original():
    original = purchase_entries("b", "d", "p", 500_000)
    both = original + reverse(original)
    assert sum(e.signed() for e in both) == 0
    assert_balanced(both)

def test_unbalanced_is_rejected():
    from app.domain.model import Entry
    with pytest.raises(DomainError):
        assert_balanced([Entry("a", Direction.DEBIT, 100)])
```

---

## 2. Wallet Service — full specification

**Database:** Postgres `wallet` · **Port:** 8005 · **Route prefix:** `/api/v1/wallet`

### 2.1 Tables

```sql
accounts(
  id            UUID PRIMARY KEY,
  owner_type    VARCHAR(10) NOT NULL,          -- 'USER' | 'PLATFORM'
  owner_id      UUID        NOT NULL,
  balance_minor BIGINT      NOT NULL DEFAULT 0 CHECK (balance_minor >= 0),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (owner_type, owner_id)
)

ledger_entries(                                -- 🔴 APPEND ONLY. NEVER UPDATE OR DELETE.
  id             BIGSERIAL PRIMARY KEY,
  tx_group_id    UUID        NOT NULL,
  account_id     UUID        NOT NULL REFERENCES accounts(id),
  direction      VARCHAR(6)  NOT NULL,         -- DEBIT | CREDIT
  amount_minor   BIGINT      NOT NULL CHECK (amount_minor >= 0),
  reason         VARCHAR(40) NOT NULL,         -- PURCHASE | REFUND | TOPUP | GIFTCARD
                                               -- | TRADE_SETTLEMENT | GIFT_SURCHARGE
  ref_type       VARCHAR(20),                  -- ORDER | TRADE | TOPUP | GIFTCARD
  ref_id         VARCHAR(64),
  correlation_id VARCHAR(64),
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
)
CREATE INDEX ix_ledger_account ON ledger_entries(account_id, created_at DESC);
CREATE INDEX ix_ledger_group   ON ledger_entries(tx_group_id);

gift_cards(
  code         VARCHAR(32) PRIMARY KEY,
  amount_minor BIGINT      NOT NULL,
  redeemed_by  UUID,
  redeemed_at  TIMESTAMPTZ,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
)

topups(
  id           UUID PRIMARY KEY,
  user_id      UUID        NOT NULL,
  amount_minor BIGINT      NOT NULL,
  status       VARCHAR(15) NOT NULL DEFAULT 'PENDING',   -- PENDING|SUCCEEDED|FAILED
  psp_payment_id VARCHAR(64),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
)
-- plus: idempotency_keys, outbox, processed_events  (all from shared_kernel)
```

The platform's own account is seeded on startup with `owner_type='PLATFORM'`, `owner_id=$PLATFORM_ACCOUNT_ID`. **The platform account is exempt from the `balance_minor >= 0` check** — give it its own row created with a large float-free starting balance of 0 and allow it to go negative *only* if you drop the check; simpler: it only ever receives, so the check is fine. Note this in your README.

A user's account is created **lazily** on first access (`get_or_create_account(user_id)`), so you do not depend on consuming `user.registered`.

### 2.2 Endpoints

#### Public (user-facing)

| Method | Path | Auth | Body | Returns |
|---|---|---|---|---|
| GET | `/wallets/me` | any | — | `{userId, balanceMinor}` |
| GET | `/wallets/me/ledger` | any | `?limit=50&offset=0` | `[{txGroupId, direction, amountMinor, reason, refType, refId, createdAt}]` |
| POST | `/topups/initiate` | any | `{amountMinor}` | `{topupId, redirectUrl}` — US-34 |
| POST | `/topups/callback` | **public, no JWT** | `{paymentId, reference, status}` | webhook from mock-psp |
| POST | `/giftcards/redeem` | any | `{code}` | `{amountMinor, newBalanceMinor}` — US-35 |
| POST | `/giftcards` | ADMIN | `{amountMinor, count}` | `{codes: [...]}` — for seeding the demo |

#### Internal (service-to-service) — 🔴 this is B1's and B2's contract

| Method | Path | Headers | Body | Returns |
|---|---|---|---|---|
| POST | `/internal/purchase-split` | `Idempotency-Key` | `{buyerId, developerId, amountMinor, orderId}` | `{txGroupId, buyerBalanceMinor}` |
| POST | `/internal/debit` | `Idempotency-Key` | `{userId, amountMinor, reason, refType, refId}` | `{txGroupId, balanceMinor}` |
| POST | `/internal/credit` | `Idempotency-Key` | `{userId, amountMinor, reason, refType, refId}` | `{txGroupId, balanceMinor}` |
| POST | `/internal/reverse` | `Idempotency-Key` | `{txGroupId, reason}` | `{reversalTxGroupId}` |
| POST | `/internal/transfer` | `Idempotency-Key` | `{fromUserId, toUserId, amountMinor, reason, refType, refId}` | `{txGroupId}` |

**Errors these must return** (B1 and B2 will handle them by name — write them in your README exactly):
- `409 INSUFFICIENT_FUNDS`
- `409 IDEMPOTENCY_KEY_REUSED` (same key, different body)
- `404 TX_GROUP_NOT_FOUND` (reverse)
- `409 ALREADY_REVERSED`

### 2.3 🔴 `POST /internal/purchase-split` — US-14, the centrepiece

One ACID transaction. Three ledger rows. No partial state is ever visible.

```python
@router.post("/internal/purchase-split")
def purchase_split(body: PurchaseSplitIn, request: Request,
                   db: Session = Depends(get_session)):
    key = request.headers.get("Idempotency-Key")
    if not key:
        raise AppError("IDEMPOTENCY_KEY_REQUIRED",
                       "Idempotency-Key header is required", 400)

    payload = body.model_dump()
    cached = replay(db, key, payload)          # shared_kernel.idempotency
    if cached is not None:
        return cached                          # replay: identical response, no money moved

    buyer = get_or_create_account(db, body.buyerId, lock=True)
    developer = get_or_create_account(db, body.developerId, lock=True)
    platform = get_platform_account(db, lock=True)

    ensure_sufficient(buyer.balance_minor, body.amountMinor)
    entries = purchase_entries(buyer.id, developer.id, platform.id, body.amountMinor)

    tx_group = str(uuid.uuid4())
    for e in entries:
        db.add(LedgerEntry(tx_group_id=tx_group, account_id=e.account_id,
                           direction=e.direction, amount_minor=e.amount_minor,
                           reason="PURCHASE", ref_type="ORDER", ref_id=body.orderId,
                           correlation_id=correlation_id.get()))
        apply_to_balance(db, e)                # balance_minor += e.signed()

    response = {"txGroupId": tx_group, "buyerBalanceMinor": buyer.balance_minor}
    record(db, key, payload, response)         # inside the same transaction
    db.commit()                                # 🔴 ONE commit. All of it, or none of it.
    return response
```

Details that matter:
- **Lock accounts with `SELECT ... FOR UPDATE`** and always in a **fixed order** (sort the account ids) to prevent deadlocks between concurrent purchases.
- `record()` for the idempotency key must be inside the **same** transaction as the money movement. If it isn't, a crash between the two lets a retry double-charge.
- A zero-amount purchase (100% festival discount, US-37) must succeed and write three zero rows — do not special-case it away.

### 2.4 Top-up via the mock PSP (US-34, NFR-04)

```
client → POST /topups/initiate {amountMinor}
       → wallet creates topups row (PENDING), calls mock-psp POST /charge
                                    {amountMinor, callbackUrl, reference=topupId}
       → returns {topupId, redirectUrl}
mock-psp → POST /topups/callback {paymentId, reference, status}
       → wallet marks SUCCEEDED, CREDITs the user, emits wallet.topped_up
```

- The callback endpoint is **public** (no JWT — a bank cannot hold one). Guard it by verifying `reference` matches a PENDING topup row.
- Callback must be **idempotent**: if the topup is already SUCCEEDED, return 200 and do nothing. PSPs retry.
- **Card numbers never reach us.** Say this explicitly in the README and in the final report — it is NFR-04 evidence, not an omission.
- mock-psp lives at `http://mock-psp:8000` inside the compose network. If A1 hasn't built it by Day 2 morning, build it yourself from the spec in `A1-platform-foundation.md` §9 — it is 40 lines.

### 2.5 Gift cards (US-35)

```python
@router.post("/giftcards/redeem")
def redeem(body: RedeemIn, user = Depends(get_current_user), db = Depends(get_session)):
    card = db.execute(
        select(GiftCard).where(GiftCard.code == body.code).with_for_update()
    ).scalar_one_or_none()
    if card is None:
        raise AppError("GIFTCARD_NOT_FOUND", "No such gift card", 404)
    if card.redeemed_by is not None:
        raise AppError("GIFTCARD_ALREADY_REDEEMED", "This gift card was already used", 409)

    card.redeemed_by = user.user_id
    card.redeemed_at = datetime.now(timezone.utc)
    credit(db, user.user_id, card.amount_minor, reason="GIFTCARD",
           ref_type="GIFTCARD", ref_id=card.code)
    db.commit()
```

**`with_for_update()` is what makes this single-use under concurrency.** Write a test that fires two simultaneous redemptions of the same code and asserts exactly one succeeds.

Code generation: 16 uppercase alphanumeric characters, formatted `XXXX-XXXX-XXXX-XXXX`.

### 2.6 Refund reversal (US-36) and trade settlement (US-28)

**Reversal** — B1's refund saga calls `POST /internal/reverse {txGroupId}`. You:
1. Load all entries for that `tx_group_id`.
2. Reject with `ALREADY_REVERSED` if a reversal group already references it (track via `ref_type='REVERSAL'`, `ref_id=<original tx_group_id>`).
3. Write the flipped entries under a new `tx_group_id`. Buyer P+, developer 0.7P−, platform 0.3P−.
4. Apply to balances, commit once.

> A developer's balance can be pushed below zero by a refund if they have already spent the money. Decide the policy now, implement it, and write it in your README: **recommended — allow the developer account to go negative on reversal** (drop the `>= 0` check for reversals) so that accounting stays truthful, and note it as a documented trade-off. Silently failing the refund is worse.

**Trade settlement** — in `app/worker.py`, consume `trade.matched` on queue `q.wallet`:

```python
def handle_trade_matched(env):
    p = env.payload
    with session_factory()() as db:
        if not claim(db, env.eventId):
            return
        try:
            transfer(db, p["buyerId"], p["sellerId"],
                     p["priceMinor"] * p["quantity"],
                     reason="TRADE_SETTLEMENT", ref_type="TRADE", ref_id=p["tradeId"])
            enqueue(db, "trade.payment_settled",
                    {"tradeId": p["tradeId"], "ok": True, "reason": None}, producer="wallet")
        except DomainError as e:                  # e.g. buyer no longer has funds
            enqueue(db, "trade.payment_settled",
                    {"tradeId": p["tradeId"], "ok": False, "reason": e.code}, producer="wallet")
        db.commit()
```

> 🔴 **Always emit `trade.payment_settled`, success or failure.** B2's Trading saga waits on this event to either transfer the item or release the reservation. A silent failure strands the trade forever. Put this sentence in your README in bold.

### 2.7 Worker

`app/worker.py` runs, on separate threads: the outbox publisher, and the `q.wallet` consumer bound to `trade.matched`.

### 2.8 Acceptance — run all of these before you push

```bash
BASE=http://localhost:8000/api/v1/wallet
KEY=$(uuidgen)

# idempotency: run the SAME command twice, balance must change only once
curl -s -X POST $BASE/internal/purchase-split -H "Idempotency-Key: $KEY" \
  -H 'content-type: application/json' \
  -d '{"buyerId":"'$BUYER'","developerId":"'$DEV'","amountMinor":500000,"orderId":"o1"}'
curl -s -X POST $BASE/internal/purchase-split -H "Idempotency-Key: $KEY" \
  -H 'content-type: application/json' \
  -d '{"buyerId":"'$BUYER'","developerId":"'$DEV'","amountMinor":500000,"orderId":"o1"}'
```

- [ ] Two identical calls with the same `Idempotency-Key` → identical response, **one** set of ledger rows
- [ ] Same key with a different body → **409 IDEMPOTENCY_KEY_REUSED**
- [ ] Buying beyond balance → **409 INSUFFICIENT_FUNDS**, zero ledger rows written
- [ ] After a 500,000 purchase: buyer −500,000, developer +350,000, platform +150,000
- [ ] `SELECT tx_group_id, SUM(CASE WHEN direction='CREDIT' THEN amount_minor ELSE -amount_minor END) FROM ledger_entries GROUP BY tx_group_id HAVING SUM(...) <> 0;` → **zero rows**
- [ ] Reversal restores every balance exactly
- [ ] Same gift card redeemed twice → second gets **409**
- [ ] Top-up callback delivered twice → credited **once**
- [ ] Zero-amount purchase (100% discount) succeeds
- [ ] `pytest` green

That SQL invariant query is worth putting into `demo.sh` — it is a one-line, live proof of NFR-03 and NFR-07 in front of the examiner.

---

## 3. Day 2 evening — handoff (your highest-value hour)

Write `services/wallet/README.md`. **Two people will build against this file without being able to ask you a question.** It must contain:

1. **"For B1 — the Order service"** — the exact purchase flow: call `purchase-split` with an `Idempotency-Key` you generate per order attempt; how to interpret each error code; how to compensate (call `/internal/credit` with a *new* key, or `/internal/reverse` with the `txGroupId` you stored); a full worked curl example with real output.
2. **"For B2 — the Trading service"** — you consume `trade.matched` and always reply with `trade.payment_settled`; the exact payload of both; what `ok: false` means and what B2 should do about it.
3. Full endpoint table, error catalogue, DB schema, events in/out, env vars.
4. **"Decisions I made"** — negative developer balances on reversal, lazy account creation, platform account handling, gift-card format, anything else you chose.
5. **"Known gaps"** — anything unfinished, honestly.

Open your PR, get A1 or A2 to review, squash-merge, **verify `main` is green**.

---

## 4. If you get blocked

| Symptom | Fix |
|---|---|
| Blocked waiting for A1's template | Write domain + tests. They need no framework. |
| Deadlocks under concurrent purchases | Always `SELECT ... FOR UPDATE` accounts in a fixed order — sort by account id |
| Balance drifts from the ledger sum | You updated a balance outside the transaction that wrote the entry. One transaction, always. |
| Idempotency not working on retry | `record()` must be in the same transaction as the money movement, before `commit()` |
| mock-psp callback never arrives | Inside compose the callback URL must be `http://wallet:8000/api/v1/wallet/topups/callback`, not `localhost` |
| `CHECK (balance_minor >= 0)` blocks a legitimate reversal | Documented trade-off — see §2.6; relax it for reversal groups and write it down |
| Can't test without Order/Trading | Call `/internal/*` directly with curl, and hand-publish `trade.matched` from the RabbitMQ UI |

**Escalation rule:** when in doubt about a money rule, choose the option that **never loses or duplicates money**, even if it fails more often. A refused transaction is recoverable; a double-spend is not. Write the choice into your README.
