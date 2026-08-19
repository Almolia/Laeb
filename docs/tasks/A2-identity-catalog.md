# A2 — Identity & Catalog

**Wave A · Days 1–2 · Branch `feat/a2-identity-catalog`**

> You own the two services with the most dependents. **Identity blocks literally everyone** — no other service can be tested without a token. **Catalog blocks the Order service**, which is the centrepiece of the demo. Day 1 is Identity. Day 2 is Catalog. Do not reorder.
>
> User stories you are responsible for: **US-01…US-05, US-09…US-13, US-33 (store search), US-39 (discounted browsing)**.

---

## 0. Schedule

| When | Task |
|---|---|
| Day 1, 09:00–12:00 | Domain layer for Identity — **pure Python, no framework**. You are not blocked by A1 for this. |
| Day 1, 12:00–13:00 | A1 pushes the template. Pull it, wire up your service, get `/health` green. |
| Day 1, 13:00–17:00 | Identity: register, login, roles, role requests, admin grant/revoke |
| Day 1, 17:00–19:00 | Identity: admin seeding, events, tests, **push and announce** |
| Day 2, 09:00–12:00 | Catalog: schema, state machine, submit/review/price/publish |
| Day 2, 12:00–15:00 | Catalog: effective price, festival discount consumer, store search |
| Day 2, 15:00–17:00 | Tests + events + seed data |
| Day 2, 17:00–19:00 | `services/identity/README.md`, `services/catalog/README.md`, PR, merge |

**🔴 Hard deadline: a working `POST /auth/login` returning a valid JWT, pushed by 17:00 on Day 1.** A3 needs it to test Wallet, and Wave B needs it to exist at all.

---

## 1. Day 1 morning — write the domain layer while you wait

Clean Architecture means the domain layer imports nothing from FastAPI, SQLAlchemy, or any library. So you can write it before A1's template lands. Create `services/identity/app/domain/model.py`:

```python
"""Pure domain. No framework imports allowed in this file."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum


class Role(StrEnum):
    BASE_USER = "BASE_USER"
    DEVELOPER = "DEVELOPER"
    SUPPORT = "SUPPORT"
    ADMIN = "ADMIN"


REQUESTABLE_ROLES = {Role.DEVELOPER, Role.SUPPORT}   # US-03: cannot request ADMIN


class RequestStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class DomainError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        self.code, self.message, self.status = code, message, status


@dataclass
class User:
    id: str
    username: str
    email: str
    roles: set[Role] = field(default_factory=lambda: {Role.BASE_USER})

    def grant(self, role: Role) -> None:
        if role in self.roles:
            raise DomainError("ROLE_ALREADY_GRANTED", f"User already has {role}", 409)
        self.roles.add(role)

    def revoke(self, role: Role) -> None:
        if role is Role.BASE_USER:
            raise DomainError("CANNOT_REVOKE_BASE", "BASE_USER cannot be revoked", 400)
        self.roles.discard(role)


@dataclass
class RoleRequest:
    id: str
    user_id: str
    requested_role: Role
    status: RequestStatus = RequestStatus.PENDING
    decided_by: str | None = None
    decided_at: datetime | None = None

    def __post_init__(self):
        if self.requested_role not in REQUESTABLE_ROLES:
            raise DomainError("ROLE_NOT_REQUESTABLE",
                              "Only DEVELOPER and SUPPORT can be requested", 400)

    def _decide(self, status: RequestStatus, admin_id: str) -> None:
        if self.status is not RequestStatus.PENDING:
            raise DomainError("REQUEST_ALREADY_DECIDED",
                              f"Request is already {self.status}", 409)
        self.status = status
        self.decided_by = admin_id
        self.decided_at = datetime.now(timezone.utc)

    def approve(self, admin_id: str) -> None:
        self._decide(RequestStatus.APPROVED, admin_id)

    def reject(self, admin_id: str) -> None:
        self._decide(RequestStatus.REJECTED, admin_id)
```

Write `services/identity/tests/test_domain.py` for it right now — it runs without Docker, without a database, without A1. That is the point of Clean Architecture and it is worth saying so in the report.

```python
import pytest
from app.domain.model import Role, RoleRequest, User, DomainError

def test_cannot_request_admin():
    with pytest.raises(DomainError):
        RoleRequest(id="1", user_id="u", requested_role=Role.ADMIN)

def test_double_decision_rejected():
    r = RoleRequest(id="1", user_id="u", requested_role=Role.DEVELOPER)
    r.approve("admin")
    with pytest.raises(DomainError):
        r.reject("admin")

def test_base_user_cannot_be_revoked():
    u = User(id="1", username="a", email="a@b.c")
    with pytest.raises(DomainError):
        u.revoke(Role.BASE_USER)
```

---

## 2. Identity Service — full specification

**Database:** Postgres `identity` · **Port:** 8001 · **Route prefix:** `/api/v1/identity`

### 2.1 Tables

```sql
users(
  id            UUID PRIMARY KEY,
  username      VARCHAR(50)  UNIQUE NOT NULL,
  email         VARCHAR(255) UNIQUE NOT NULL,
  password_hash VARCHAR(255) NOT NULL,
  created_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
)

user_roles(
  user_id    UUID NOT NULL REFERENCES users(id),
  role       VARCHAR(20) NOT NULL,
  granted_by UUID,
  granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, role)
)

role_requests(
  id             UUID PRIMARY KEY,
  user_id        UUID NOT NULL REFERENCES users(id),
  requested_role VARCHAR(20) NOT NULL,
  status         VARCHAR(20) NOT NULL DEFAULT 'PENDING',
  decided_by     UUID,
  decided_at     TIMESTAMPTZ,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
)
-- plus: outbox  (from shared_kernel.outbox)
```

Add a partial unique index so a user cannot spam pending requests:
```sql
CREATE UNIQUE INDEX uq_pending_request ON role_requests(user_id, requested_role)
  WHERE status = 'PENDING';
```

### 2.2 Endpoints

| Method | Path | Auth | Body | Returns |
|---|---|---|---|---|
| POST | `/auth/register` | public | `{username, email, password}` | 201 `{userId, username, email, roles}` |
| POST | `/auth/login` | public | `{username, password}` | 200 `{accessToken, tokenType:"Bearer", expiresIn, userId, roles}` |
| GET | `/auth/me` | any | — | 200 `{userId, username, email, roles}` |
| POST | `/role-requests` | BASE_USER | `{role}` | 201 `{requestId, status}` |
| GET | `/role-requests/me` | any | — | 200 `[{...}]` |
| GET | `/role-requests` | ADMIN | `?status=PENDING` | 200 `[{...}]` |
| POST | `/role-requests/{id}/approve` | ADMIN | — | 200 `{requestId, status, userId, role}` |
| POST | `/role-requests/{id}/reject` | ADMIN | — | 200 `{requestId, status}` |
| POST | `/users/{userId}/roles` | ADMIN | `{role}` | 200 `{userId, roles}` |
| DELETE | `/users/{userId}/roles/{role}` | ADMIN | — | 200 `{userId, roles}` |
| GET | `/users/{userId}` | any | — | 200 `{userId, username, roles}` |
| GET | `/users?ids=a,b,c` | any | — | 200 `[{userId, username}]` — **B2 needs this for random item grants** |

**Rules to enforce:**
- Passwords hashed with bcrypt via `passlib`. Never logged, never returned. (NFR-04)
- Duplicate username/email → 409 `USERNAME_TAKEN` / `EMAIL_TAKEN`.
- Wrong credentials → 401 `INVALID_CREDENTIALS`. Never reveal *which* field was wrong.
- Approving a role request **grants the role in the same transaction** and writes both outbox events.
- Role changes take effect on the user's **next login** (new token). Document this — it is a legitimate stateless-JWT trade-off and the Phase 1 report already claims it (§5.1).

### 2.3 Events published (via outbox, in the same transaction)

```python
enqueue(db, "user.registered",
        {"userId": u.id, "username": u.username, "email": u.email}, producer="identity")

enqueue(db, "user.role_granted",
        {"userId": u.id, "role": role, "grantedBy": admin_id}, producer="identity")
```

### 2.4 Admin seeding — US-04 requires a pre-existing admin

In `app/main.py`, on startup:

```python
@app.on_event("startup")
def seed_admin():
    from app.infrastructure.seed import ensure_admin
    ensure_admin(os.getenv("ADMIN_USERNAME", "admin"),
                 os.getenv("ADMIN_PASSWORD", "admin123"))
```

`ensure_admin` must be idempotent: if the username exists, do nothing. Log `admin account ready` either way.

### 2.5 Worker

`app/worker.py` runs the outbox publisher only — Identity consumes no events:

```python
from shared_kernel.outbox import run_publisher
from app.infrastructure import models  # noqa: F401 — registers tables

if __name__ == "__main__":
    run_publisher()
```

### 2.6 Acceptance — run these before you push

```bash
BASE=http://localhost:8000/api/v1/identity

curl -s -X POST $BASE/auth/register -H 'content-type: application/json' \
  -d '{"username":"dev1","email":"dev1@test.com","password":"pass1234"}'

TOKEN=$(curl -s -X POST $BASE/auth/login -H 'content-type: application/json' \
  -d '{"username":"admin","password":"admin123"}' | jq -r .accessToken)

curl -s $BASE/auth/me -H "Authorization: Bearer $TOKEN"

# grant DEVELOPER and confirm the new token carries it
curl -s -X POST $BASE/users/<dev1-id>/roles -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"role":"DEVELOPER"}'
```

- [ ] A non-admin calling an ADMIN endpoint gets **403**, not 500
- [ ] An expired/garbage token gets **401** with the error envelope
- [ ] `user.registered` visible in the RabbitMQ UI (http://localhost:15672)
- [ ] `pytest` green

**Push, then message the team: "Identity is live. Get a token with: `curl -X POST localhost:8000/api/v1/identity/auth/login -d '{...}'`."**

---

## 3. Catalog Service — full specification

**Database:** Postgres `catalog` · **Port:** 8003 · **Route prefix:** `/api/v1/catalog`

Covers **US-09…US-13** (the publishing negotiation), plus store browsing and the festival price overlay.

### 3.1 Tables

```sql
games(
  id              UUID PRIMARY KEY,
  developer_id    UUID        NOT NULL,
  title           VARCHAR(200) NOT NULL,
  description     TEXT         NOT NULL DEFAULT '',
  genre           VARCHAR(50),
  media_urls      JSONB        NOT NULL DEFAULT '[]',
  executable_url  VARCHAR(500),
  base_price_minor BIGINT,                     -- NULL until the developer sets it
  suggested_price_minor BIGINT,                -- what support proposed
  state           VARCHAR(20)  NOT NULL,
  search_vector   TSVECTOR,
  created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
)
CREATE INDEX ix_games_search ON games USING GIN(search_vector);
CREATE INDEX ix_games_state  ON games(state);

game_state_history(
  id         UUID PRIMARY KEY,
  game_id    UUID NOT NULL REFERENCES games(id),
  from_state VARCHAR(20),
  to_state   VARCHAR(20) NOT NULL,
  actor_id   UUID        NOT NULL,
  note       TEXT,
  at         TIMESTAMPTZ NOT NULL DEFAULT now()
)   -- append-only audit trail, NFR-07

active_discounts(
  game_id          UUID PRIMARY KEY,
  festival_id      UUID        NOT NULL,
  discount_percent INT         NOT NULL CHECK (discount_percent BETWEEN 0 AND 100),
  starts_at        TIMESTAMPTZ NOT NULL,
  ends_at          TIMESTAMPTZ NOT NULL
)
-- plus: outbox, processed_events
```

Keep `search_vector` updated with a trigger or in the repository on write:
```sql
UPDATE games SET search_vector =
  to_tsvector('english', coalesce(title,'') || ' ' || coalesce(description,''));
```

### 3.2 🔴 The state machine (US-09 → US-13) — implement this in the domain layer

```
                 ┌──────────────────────────────────────────┐
                 ▼                                          │
[*] ──submit──> Submitted ──pick up──> UnderReview ──reject──> Rejected
   (DEVELOPER)              (SUPPORT)      │        (SUPPORT)     │
                                           │ approve+suggestPrice │ resubmit
                                           ▼        (SUPPORT)     │ (DEVELOPER)
                                    PriceSuggested                │
                                           │                      │
                                           │ setPrice (DEVELOPER, owner only)
                                           ▼                      │
                                    PriceProposed                 │
                                           │                      │
                                           │ publish (SUPPORT)    │
                                           ▼                      │
                                     Published                    │
                                                                  │
                    Submitted <─────────────────────────────────--┘
```

```python
"""services/catalog/app/domain/state_machine.py — pure domain, no imports."""
from enum import StrEnum


class GameState(StrEnum):
    SUBMITTED = "Submitted"
    UNDER_REVIEW = "UnderReview"
    REJECTED = "Rejected"
    PRICE_SUGGESTED = "PriceSuggested"
    PRICE_PROPOSED = "PriceProposed"
    PUBLISHED = "Published"


# transition -> (from_state, to_state, required_role, owner_only)
TRANSITIONS = {
    "start_review":  (GameState.SUBMITTED,       GameState.UNDER_REVIEW,    "SUPPORT",    False),
    "reject":        (GameState.UNDER_REVIEW,    GameState.REJECTED,        "SUPPORT",    False),
    "approve":       (GameState.UNDER_REVIEW,    GameState.PRICE_SUGGESTED, "SUPPORT",    False),
    "set_price":     (GameState.PRICE_SUGGESTED, GameState.PRICE_PROPOSED,  "DEVELOPER",  True),
    "publish":       (GameState.PRICE_PROPOSED,  GameState.PUBLISHED,       "SUPPORT",    False),
    "resubmit":      (GameState.REJECTED,        GameState.SUBMITTED,       "DEVELOPER",  True),
}


def check(transition: str, current: GameState, actor_roles: list[str],
          actor_id: str, developer_id: str) -> GameState:
    if transition not in TRANSITIONS:
        raise DomainError("UNKNOWN_TRANSITION", transition, 400)
    src, dst, role, owner_only = TRANSITIONS[transition]
    if current is not src:
        raise DomainError("ILLEGAL_TRANSITION",
                          f"Cannot {transition} from {current}; expected {src}", 409)
    if role not in actor_roles and "ADMIN" not in actor_roles:
        raise DomainError("FORBIDDEN", f"{transition} requires {role}", 403)
    if owner_only and actor_id != developer_id:
        raise DomainError("NOT_GAME_OWNER", "Only the owning developer may do this", 403)
    return dst
```

Unit-test every legal path and at least four illegal ones (publish from Submitted, set price as a non-owner developer, approve as a BASE_USER, double publish). **This table is the single most direct piece of traceability to US-09…US-13 in the whole project** — mention it by name in the final report.

### 3.3 Endpoints

| Method | Path | Auth | Body / Query | Notes |
|---|---|---|---|---|
| POST | `/games` | DEVELOPER | `{title, description, genre, mediaUrls[], executableUrl}` | → `Submitted`. US-09 |
| GET | `/games` | public | `?q=&genre=&state=Published&page=&size=` | Postgres FTS. Defaults to Published only |
| GET | `/games/{id}` | public | — | Full detail + current state |
| GET | `/games/{id}/history` | SUPPORT/owner | — | Audit trail |
| GET | `/games/mine` | DEVELOPER | — | Developer's own games, any state |
| POST | `/games/{id}/review/start` | SUPPORT | — | US-10 |
| POST | `/games/{id}/review/reject` | SUPPORT | `{note}` | US-10 |
| POST | `/games/{id}/review/approve` | SUPPORT | `{suggestedPriceMinor, note}` | US-11 |
| POST | `/games/{id}/price` | DEVELOPER (owner) | `{priceMinor}` | US-12 |
| POST | `/games/{id}/publish` | SUPPORT | — | US-13 → emits `game.published` |
| POST | `/games/{id}/resubmit` | DEVELOPER (owner) | — | |
| **GET** | **`/games/{id}/effective-price`** | **public** | — | **🔴 see below** |
| GET | `/games/internal/{id}/summary` | any | — | `{gameId, developerId, title, state}` for other services |

### 3.4 🔴 `GET /games/{id}/effective-price` — the most-called endpoint in the system

Order calls this on **every** purchase. It is the single source of truth for price, and it is why festivals require zero changes in Order (NFR-08).

```json
{
  "gameId": "...",
  "basePriceMinor": 500000,
  "discountPercent": 20,
  "effectivePriceMinor": 400000,
  "festivalId": "...",
  "isPublished": true
}
```

Rules:
- 404 if the game does not exist.
- `isPublished: false` if state ≠ Published — Order must refuse to sell it.
- Discount applies only if `active_discounts` has a row **and** `now` is within `[starts_at, ends_at]`.
- Use `shared_kernel.money.apply_discount`. **100% discount → `effectivePriceMinor: 0` is legal** (US-37 explicitly allows free).
- Never a float. Never rounding drift.

### 3.5 Events

**Publishes** (via outbox):
```python
enqueue(db, "game.published",
        {"gameId": g.id, "developerId": g.developer_id,
         "title": g.title, "priceMinor": g.base_price_minor}, producer="catalog")

enqueue(db, "game.price_changed",
        {"gameId": g.id, "priceMinor": g.base_price_minor}, producer="catalog")
```

**Consumes** — in `app/worker.py`, queue `q.catalog`, routing keys `festival.started`, `festival.ended`:

```python
def handle(env):
    with session_factory()() as db:
        if not claim(db, env.eventId):     # shared_kernel.inbox — idempotency
            return
        if env.eventName == "festival.started":
            for entry in env.payload["entries"]:
                upsert_discount(db, entry["gameId"], env.payload["festivalId"],
                                entry["discountPercent"],
                                env.payload["startsAt"], env.payload["endsAt"])
        elif env.eventName == "festival.ended":
            delete_discounts_for(db, env.payload["festivalId"])
        db.commit()
```

Run the outbox publisher and this consumer in the same worker process, on separate threads.

> ⚠️ **B2 owns the Festival service and will not exist until Day 6.** Your consumer must work when tested by hand: publish a `festival.started` message from the RabbitMQ management UI (Exchanges → `platform.events` → Publish message, routing key `festival.started`) and confirm the discount lands. Write that exact test into your README so B2 can verify against it.

### 3.6 Acceptance

Walk a game the whole way through and assert the state at each step:

```bash
BASE=http://localhost:8000/api/v1/catalog
# as DEVELOPER
GID=$(curl -s -X POST $BASE/games -H "Authorization: Bearer $DEV" \
  -d '{"title":"Space Rogue","description":"roguelike","genre":"action"}' | jq -r .gameId)
# as SUPPORT
curl -X POST $BASE/games/$GID/review/start   -H "Authorization: Bearer $SUP"
curl -X POST $BASE/games/$GID/review/approve -H "Authorization: Bearer $SUP" \
     -d '{"suggestedPriceMinor":500000}'
# as DEVELOPER (owner)
curl -X POST $BASE/games/$GID/price -H "Authorization: Bearer $DEV" \
     -d '{"priceMinor":450000}'
# as SUPPORT
curl -X POST $BASE/games/$GID/publish -H "Authorization: Bearer $SUP"
curl -s $BASE/games/$GID/effective-price | jq
```

- [ ] Every illegal transition returns **409**, every wrong role **403**, non-owner price-setting **403**
- [ ] `game.published` appears in RabbitMQ
- [ ] `GET /games?q=rogue` finds the game
- [ ] Hand-published `festival.started` changes `effective-price`, `festival.ended` restores it
- [ ] `pytest` green — state machine tests included

---

## 4. Day 2 evening — handoff

Write `services/identity/README.md` and `services/catalog/README.md`, each containing: purpose · user stories covered · full endpoint table · DB schema · events in/out · env vars · how to run its tests · **known gaps**.

In `services/catalog/README.md`, add a section titled **"For B1 (Order service)"** with a copy-pasteable example of calling `GET /games/{id}/effective-price` and the exact response shape, plus the note: *"if `isPublished` is false, refuse the purchase with `GAME_NOT_PUBLISHED`."* B1 will read this on Day 4 and you will not be there to explain it.

Open your PR, get A1 or A3 to review, squash-merge. **Verify `main` is green after merging.**

---

## 5. If you get blocked

| Symptom | Fix |
|---|---|
| Blocked waiting for A1's template | Keep writing domain + tests. They need no framework at all. |
| `bcrypt` errors on install | Pin `passlib[bcrypt]==1.7.4` and `bcrypt==4.0.1`; newer bcrypt breaks passlib |
| Token works in one service, 401 in another | `JWT_SECRET` differs — it must come from the same `.env` for every container |
| Alembic sees no tables | Import your model modules in `migrations/env.py` before `target_metadata` |
| FTS returns nothing | You forgot to populate `search_vector` on insert/update |
| Can't test the festival consumer | Publish the message by hand from the RabbitMQ UI, routing key `festival.started` |

**Escalation rule:** if a decision is not covered here or in `docs/contracts.md`, pick the simplest option, write it down in your service README under "Decisions I made", and move on. Do not block, and do not wait for a reply — Wave B will read your README, not your messages.
