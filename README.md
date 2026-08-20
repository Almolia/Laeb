<div align="center">
<img src="./web/laeb-mark.png" width="100">

  # Laeb

**A game distribution platform built as microservices**

Group 3 · Microservice Systems Design · Phase 2

</div>

---

## Run it

Requires Docker Desktop with ~6 GB of memory available.

```bash
git clone <repo> && cd Laeb
cp .env.example .env
make up          # build and start everything
make seed        # populate a realistic demo dataset
make open        # http://localhost:3001
```

`make seed` and `make verify` create a local `.venv` on first use and install the few
packages the helper scripts need — nothing to install by hand.

First build takes a few minutes; afterwards `make up` is seconds. `make fresh` wipes
all data and starts clean.

### Sign in

`make seed` prints the accounts it created. There is always an administrator:

| Account | Username | Password |
|---|---|---|
| Administrator | `admin` | `admin123` |
| Developer / Support / Players | printed by `make seed` | `pass1234` |

### Where things are

| | URL |
|---|---|
| **Web client** | <http://localhost:3001> |
| API gateway | <http://localhost:8000> |
| API docs (any service) | <http://localhost:8003/docs> — swap the port |
| RabbitMQ | <http://localhost:15672> · guest / guest |
| MinIO console | <http://localhost:9001> · minioadmin / minioadmin |
| Prometheus · Grafana | <http://localhost:9090> · <http://localhost:3000> |
| Traefik dashboard | <http://localhost:8080> |

Service ports: identity 8001 · profile 8002 · catalog 8003 · order 8004 · wallet 8005 ·
review 8006 · trading 8007 · forum 8008 · festival 8009 · media 8010 · notification 8011 ·
achievements 8012.

---

## Verify it

```bash
make smoke     # every service answers through the gateway
make test      # 187 unit tests across 12 services
make verify    # all 39 user stories + the UI contract
```

| Suite | What it proves | Result |
|---|---|---|
| `scripts/smoke.sh` | all 12 services routed and healthy | 12/12 |
| `make test` | domain rules, in every container | **187 passed** |
| `scripts/verify_all_stories.py` | every user story, through the gateway | **84 checks, 0 failed** |
| `scripts/verify_ui.py` | every endpoint *and field* the client reads | **52/52** |
| `scripts/verify_b3_integration.py` | cross-service event flow on the real platform | **26/26** |
| `scripts/verify_b3.py` | Profile/Forum/Media/Notification/Achievements in isolation | **77/77** |

`make verify` handles its own dependencies. To run a suite directly, use the
virtualenv make created: `.venv/bin/python scripts/verify_all_stories.py`.

---

## What it does

Thirteen services behind an API gateway, each owning its own database, integrating
only through REST and RabbitMQ domain events.

| Service | Responsibility | Store |
|---|---|---|
| **identity** | Registration, JWT, four roles, role requests | PostgreSQL |
| **profile** | Name, avatar, purchased games, top-5 posts, presence | PostgreSQL + Redis |
| **catalog** | Game metadata, publishing state machine, effective price | PostgreSQL |
| **order** | Purchase / gift / refund sagas, entitlements | PostgreSQL |
| **wallet** | Append-only ledger, 70/30 split, top-ups, gift cards | PostgreSQL |
| **review** | Owner-only reviews, emoji reactions | MongoDB |
| **trading** | Items, order book, 5-minute matching engine | PostgreSQL + Redis |
| **forum** | Per-game boards, posts, comments, full-text search | MongoDB |
| **festival** | Discount campaigns with developer approval | PostgreSQL |
| **media** | Presigned upload URLs | MinIO |
| **notification** | Pure event consumer | MongoDB |
| **achievements** | Badges and XP — **bonus feature** | PostgreSQL |
| **web** | Single-page client | nginx |

### Worth looking at during a demo

- **70/30 revenue share** — one ACID transaction in the wallet, visible in the ledger.
- **The 5-minute matching engine** — a buy above an ask settles at the *seller's* price.
  Trigger it on demand from the Marketplace page rather than waiting.
- **Festivals change prices with no code path through Order.** Order asks Catalog for
  the effective price; the discount is already in it.
- **The profile page** renders data owned by four other services with **zero**
  synchronous cross-service calls — everything is a local CQRS projection.
- **Achievements** were added as a pure event consumer, with no change to any existing
  service.

---

## Documentation

| | |
|---|---|
| [Phase 1 Report.md](Phase%201%20Report.md) | Architecture and requirements |
| [Phase 2 Plan.md](Phase%202%20Plan.md) | Delivery plan |
| [docs/contracts.md](docs/contracts.md) | JWT, headers, error envelope, event catalogue |
| [docs/B3-DELIVERY.md](docs/B3-DELIVERY.md) | Delivery report and platform findings |
| `services/*/README.md` | Per-service endpoints and design decisions |

---

## Notes

- **All money is an integer of minor units.** No floats anywhere.
- **Card details never reach the platform** — top-ups go through a mock PSP that calls
  back a webhook.
- Events use the **Transactional Outbox** pattern; consumers deduplicate by event id,
  so redelivery is safe.
- One PostgreSQL and one MongoDB container host a **separate database per service** with
  separate credentials. Nothing is shared; splitting them into separate instances is a
  Compose change, not a code change.
