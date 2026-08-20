# Presentation Guide — Laeb, Phase 2

Everything you need to present, in the order you will need it.

The TA named five criteria. This guide is organised so that each one gets answered
deliberately rather than by luck:

| Criterion | Where it is won |
|---|---|
| **کلیت پروژه** — the project as a whole | §1 opening, §3 the demo scenario |
| **مشارکت و تسلط فردی** — individual contribution and command | §2 who presents what, §7 per-person prep |
| **تطابق با داک فاز ۱** — conformance with the Phase 1 document | §4 traceability and documented deviations |
| **کیفیت اوورال** — overall quality | §5 evidence of quality |
| **معماری** — architecture and its problems | §6 the technical deep dive |

---

## 1. Before you start

### Set the room up (10 minutes before)

```bash
cd Laeb
make reset          # wipe, rebuild and seed in one command (~4 min)
make smoke          # 12/12, prove it is alive
```

`make reset` ends by printing **which account to sign in as and what to click on each
page** — the account names carry a random suffix, so read that block rather than
memorising names.

> ⚠️ **Sign in as a player, not `admin`.** The admin owns no games, has no badges and
> no notifications, so its Library, Profile and Badges pages are empty. The seed prints
> the player with the richest data — use that one for the walkthrough, and switch to
> `admin` only for the Support and Admin panels.

> ⚠️ **Run `make verify` BEFORE `make reset`, never after.** The acceptance suite
> creates real games through the API (`Gift Game …`, `Festival Game …`), which then sit
> in the store looking like clutter. Verify first, then reset for a clean store.

`make seed` builds its own `.venv` the first time it runs, so there is nothing to
install on a fresh machine. Do this **the day before**, not ten minutes before.

Open these tabs **in this order** so you never fumble:

1. `http://localhost:3001` — the app (main window)
2. `http://localhost:3001` — **a second window in private/incognito mode**, for the
   second user in the gift and review scenes
3. `http://localhost:15672` — RabbitMQ (guest/guest) → Queues tab
4. `http://localhost:8003/docs` — Catalog's OpenAPI, to show a real API
5. `http://localhost:9090` — Prometheus
6. Your editor on `docs/contracts.md`

Have a terminal ready in the repo folder.

### The one-sentence pitch

> "Laeb is a game distribution platform — a store, a wallet, a community and an item
> marketplace — built as twelve independent microservices that share nothing but
> contracts and events."

### Opening (60 seconds, one speaker)

Say exactly these four things:

1. **What it is** — the pitch above.
2. **How big** — 12 microservices, 34 containers, one command to start.
3. **How it is proven** — 39 user stories verified end-to-end by a script, 187 unit
   tests, all green.
4. **What you will see** — "a complete user journey, then the architecture behind it."

Do not open with architecture. Open with the working product, then explain why it is
built that way. Graders remember the demo.

---

## 2. Who presents what

Ownership from the git history. Everyone must speak about their own services — that
is the *تسلط فردی* criterion, and it is scored individually.

| Services | Git author | Presents in scene |
|---|---|---|
| Platform: shared kernel, Compose, gateway, observability | a.aminianfar | §6 architecture, act 0 |
| **identity**, **catalog** | amirrs82 | acts 1, 2 |
| **wallet** | Fazel | acts 3, 4, 9 |
| **order**, **review** | matadysa | acts 4, 6, 8, 9 |
| **trading**, **festival** | arshadis | acts 10, 11 |
| **profile**, **forum**, **media**, **notification**, **achievements** | Almolia | acts 5, 7, 12 |

**Rule for the demo:** the person who owns a service drives the mouse *and* the
explanation for that scene. Hand over explicitly — "now Fazel will show the wallet
ledger" — so the graders can attribute contribution.

> ⚠️ Several services were repaired late by someone other than their original author
> (see `docs/B3-DELIVERY.md`). If that touched your service, **read those commits
> before the presentation** — you will be asked about your own code, and "someone else
> fixed it" is a bad answer. `git log --oneline -- services/<yours>` takes two minutes.

---

## 3. The demo scenario — all 39 user stories

One continuous story. Roughly 15–18 minutes. Each act names the stories it proves —
**say the story IDs out loud**, it makes conformance auditable for the grader.

### Act 0 — Landing (30s)
Open `localhost:3001` signed out. The landing page shows real published games pulled
from the live Catalog API.

> "Everything on this page is real data from the running store — nothing is mocked."

---

### Act 1 — Accounts and roles · **US-01, US-02, US-03, US-04**

1. Click **Create account** → register `demo_dev`. *(US-01)*
   You are signed in automatically. *(US-02)*
2. Profile menu → request the **Developer** role. *(US-03)*
3. Sign out. Sign in as `admin` / `admin123` — **point out this account pre-exists**,
   as the requirements demand. *(US-04)*
4. **Admin** panel → approve the pending role request. *(US-03, US-04)*
5. Sign out, sign back in as `demo_dev` → the Developer tab has appeared.

> "The role lives in the JWT, so every service authorises locally without asking
> Identity. That is why the new role appears only after a fresh sign-in — a deliberate
> stateless-JWT trade-off documented in the Phase 1 report."

**Show a rejection too:** as a base user, try a Support action → **403**, not a crash.
*(US-04)*

---

### Act 2 — Publishing a game · **US-09 … US-13**

As `demo_dev` → **Developer** tab → **Submit a game**. Upload a cover image. *(US-09)*

Switch to `admin` → **Support** tab. Walk the state machine and narrate each step:

| Step | Who | Story |
|---|---|---|
| Start review | Support | US-10 |
| Approve + suggest a price | Support | US-11 |
| Developer sets **their own** final price | Developer | US-12 |
| Support publishes at the developer's price | Support | US-13 |

> "Support only *suggests*. The developer decides. The state machine refuses any other
> order — publishing straight from Submitted returns 409."

**Optional, strong:** ask someone to try publishing before review — show the 409.

---

### Act 3 — Wallet · **US-34, US-35**

Sign in as a seeded player. **Wallet** page.

1. **Top up** → redirected to the mock payment provider → balance rises. *(US-34)*
   > "Card details never reach us. We call the provider, it calls back a webhook. That
   > is the PCI-style boundary from NFR-04."
2. **Redeem a gift card** using a code `make seed` printed. *(US-35)*
3. Try the same code twice → **409**. Single-use, enforced with a row lock.

---

### Act 4 — Buying, and the 70/30 split · **US-15, US-14**

1. Note the developer's wallet balance first.
2. As the player, buy the game published in act 2. *(US-15)*
3. Open the **developer's** wallet → the balance rose by exactly **70%**. *(US-14)*
4. Show the **ledger**: buyer −P, developer +0.7P, platform +0.3P.

> "Three rows, one ACID transaction, in an append-only ledger. Nothing is ever
> updated or deleted — a refund is a new pair of reversing rows. That is NFR-07."

Try buying the same game again → **409 ALREADY_OWNED**.

---

### Act 5 — Profile and presence · **US-05, US-06, US-07, US-08**

Open the buyer's profile.

- Display name and avatar — the avatar was uploaded straight to object storage. *(US-05)*
- Purchased games appear. *(US-06)*
- Online indicator is green. *(US-08)*

> "This page shows data owned by four other services — Order, Catalog, Forum and
> Achievements — and it makes **zero** synchronous calls to any of them. Every piece is
> a local read model built from events. That is the CQRS argument the whole Phase 1
> architecture rests on."

**Presence:** it is a Redis key with a 60-second TTL. Stop sending heartbeats and the
user goes offline by themselves — no cleanup job.

---

### Act 6 — Reviews · **US-19, US-20, US-21, US-22**

1. In the **second (incognito) window**, sign in as a user who does *not* own the game
   and try to review → **403 NOT_GAME_OWNER**. *(US-20)*
2. As the owner, write a review. Try submitting with no verdict, then with a
   two-character text — both rejected. Both are mandatory. *(US-19)*
3. Anyone can read the reviews and the like/dislike summary. *(US-21)*
4. From the second window, react with an emoji. React again with a different one —
   the count stays **1**. *(US-22)*

> "Ownership is checked against a local projection built from `order.game_purchased`.
> The Review service never calls Order. If Order is down, reviews still work."

---

### Act 7 — Forum · **US-29 … US-33**, and **US-07**

1. Open the game's forum — it was created automatically when the game was published.
   *(US-29)*
2. Write a post with an image attached. *(US-30)*
3. Comment from the second window. *(US-31)*
4. React with emoji. *(US-32)*
5. Search for a word in the post body. *(US-33)*
6. **Now go back to the author's profile** — the post is in their *top 5 posts*
   widget. *(US-07)*

> "That last step crossed three services. The Forum wrote the reaction and enqueued an
> event in the same document write; RabbitMQ delivered it; Profile projected it into
> its own table. No service called another."

Show the RabbitMQ tab — `q.profile`, `q.forum`, `q.notification` with live consumers.

---

### Act 8 — Gifting · **US-16, US-17**

Buy a game **as a gift** for the second user, with a message attached.

- Point at the total: base price **+ 0.2%** surcharge. *(US-17)*
- The game lands in the **recipient's** library, not the sender's. *(US-16)*
- In the second window, open **Notifications** — the message is there. *(US-17)*

> "The sender paid 0.2% specifically so that message would be delivered. Note the
> figure: the project definition says **0.2 percent**. Our Phase 1 document said 200%
> in two places — we caught it and corrected the document."

That sentence wins conformance marks. Say it.

---

### Act 9 — Refund · **US-18, US-36**

1. **Library** → the order shows a refund button while inside the window.
2. Refund it. *(US-18)*
3. Money is back in the wallet, the game left the library, and the ledger shows the
   **reversing entries**. *(US-36)*
4. Try refunding again → **409**.

> "The 12-hour rule is a pure function with unit tests on the boundary — exactly 12
> hours is still refundable, one second later is not."

---

### Act 10 — Item marketplace · **US-23 … US-28**

As the developer:
1. Define an in-game item — **no default price**, per the requirement. *(US-23)*
2. Distribute it: choose **random players** and **random quantities**. *(US-24)*

As two players:
3. Player A places a **sell** order at 1000. *(US-26)*
4. Player B places a **buy** order at 1500. *(US-25)*
5. Click **Run matching cycle now**.
6. Open the trades table: it settled at **1000 — the seller's price**, not 1500. *(US-27)*
7. The item moved to player B; the money moved to player A. *(US-28)*

> "The cycle normally runs every five minutes on a scheduler, guarded by a Redis lock
> so two cycles can never overlap and process the same order twice. The button calls
> the same function so we do not have to wait five minutes in front of you."

**The rule in one line:** among all pairs where buy ≥ sell, take the smallest
difference and settle at the seller's price. Equal prices are just difference = 0.

---

### Act 11 — Festivals · **US-37, US-38, US-39**

1. As admin → **Create festival**, add a game at 50% off. *(US-37)*
2. As the developer → the invitation is waiting; **approve** it. *(US-38)*
   > "The platform cannot discount someone's game without their consent."
3. Back to the store → the price shows struck-through original and the discount. *(US-39)*
4. **Buy it** → you are charged the discounted price. *(US-39)*

> "The Order service has no idea festivals exist. It asks Catalog for the *effective*
> price, and the discount is already inside it. Adding festivals required no change to
> the purchase path at all — that is NFR-08, modifiability, demonstrated."

---

### Act 12 — Bonus feature and operations (2 min)

**Achievements** (bonus, Phase 1 §6.3) → the **Badges** page, and badges on the profile.

> "This service subscribes to nine events that already existed and required **zero
> changes to any other service** — no new endpoint, no new call, no schema change
> anywhere else. It is NFR-08 as working software rather than a claim."

Then, quickly:
- **RabbitMQ** — queues and consumers.
- **Prometheus** — `http://localhost:9090`, query `trading_match_cycle_duration_seconds`.
- **Kubernetes** — `deploy/k8s/`, Deployment + Service per microservice and an HPA on
  Catalog, justified by NFR-01: festivals spike the store, not the wallet.

---

## 4. Conformance with the Phase 1 document

This is graded explicitly. Prepare for it.

### The honest framing

> "We implemented the Phase 1 architecture. Where we deviated, we changed the document
> and recorded why — every deviation is written down, none are silent."

### The deviations, and the reason for each

| Phase 1 said | We did | Why |
|---|---|---|
| Elasticsearch for search | Postgres full-text + MongoDB text index | Same result for our scale; ES costs ~1 GB RAM and a day of tuning |
| gRPC for Order→Catalog / Order→Wallet | REST + JSON | The *boundary* is unchanged; only the transport. Proto tooling across 12 services was not worth it |
| Separate Publishing Workflow service | Merged into Catalog | Phase 1 §5.3 already anticipated this |
| Database instance per service | One Postgres and one Mongo, **a database and user per service** | Nothing is shared — no cross-schema access, no cross-database joins. Splitting into separate instances is a Compose change, not a code change |
| "Web / Mobile Client (SPA)" | Built it | Resolved rather than dropped |

### The document bug you should mention first

Phase 1 §3.2 and §5.1 said the gift message costs **200%** of the price. The project
definition says **0.2%**. US-17 in the same document already said 0.2%. **We found the
contradiction, implemented 0.2%, and corrected the document.**

Volunteering this makes every other conformance claim more credible.

### The traceability artefact

`scripts/verify_all_stories.py` prints a per-story pass/fail table. Offer to run it.
84 checks over 39 stories, all passing. That is your conformance evidence.

---

## 5. Evidence of quality

Keep these numbers on a slide:

| | |
|---|---|
| Unit tests | **187**, across 12 services, run inside the containers |
| User-story acceptance | **84 checks, 0 failures**, through the gateway |
| UI contract | **52 checks** — every endpoint *and field* the client reads |
| Cross-service integration | **26 checks** on the real platform |
| Smoke | 12/12 services routed and healthy |
| Cold start | `docker compose up` → 34 containers healthy |

**What to say about the tests that matters more than the count:**

> "Domain rules are tested without Docker at all — the domain layer imports no
> framework and no database, so the 70/30 split, the 12-hour window, the 0.2%
> surcharge and the matching algorithm are all unit-testable in milliseconds. The
> integration suites then prove the same rules hold across service boundaries."

**If asked "did you find bugs?"** — yes, and say so confidently. Integration testing
against the real platform found several that unit tests could never see: a shared error
handler that turned every coded error into a 500; a worker that died on a broker
hiccup and left its container healthy but deaf; a service whose events never left its
outbox. They are listed in `docs/B3-DELIVERY.md`. Finding them is the point of
integration testing — presenting them as findings is a strength, not an admission.

---

## 6. The architecture — technical deep dive

### 6.1 The landscape

**34 containers.** Twelve microservices, each running **twice** — an `api` container
and a `worker` container from the *same image*, different command:

- `api` — uvicorn, serves HTTP
- `worker` — RabbitMQ consumers, the outbox publisher, and any scheduler

Plus: Traefik (gateway), nginx (web client), PostgreSQL, MongoDB, Redis, RabbitMQ,
MinIO, a mock payment provider, Prometheus and Grafana.

### 6.2 Tech stack, and why

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.12 | One language across all services; least ceremony per endpoint |
| Web | FastAPI + Uvicorn | Request validation and OpenAPI docs come free from the type hints |
| Relational | PostgreSQL + SQLAlchemy 2.0 (**sync**) + Alembic | Sync deliberately: async sessions are a well-known source of subtle bugs, and FastAPI runs `def` handlers in a threadpool anyway |
| Document | MongoDB + PyMongo | Reviews and forum posts are nested documents with reactions; text indexes give search without a separate cluster |
| Cache / TTL | Redis | Presence keys, the matching-cycle lock |
| Broker | RabbitMQ (topic exchange) | Reliable delivery, per-consumer queues |
| Object storage | MinIO (S3 API) | Binaries never belong in a database |
| Gateway | Traefik | Routing, TLS termination, rate limiting from Compose labels — zero code |
| Client | Vanilla JS + nginx | No build step; nginx also proxies `/api`, so the browser is same-origin and **no service needs CORS** |
| Metrics | Prometheus + Grafana | `/metrics` on every service |

### 6.3 How a *request* flows

```
browser → nginx (:3001)         same-origin, proxies /api
        → Traefik (:8000)       PathPrefix routing, rate limit
        → service (:8000)       validates the JWT itself
        → its own database
```

Two things to stress:

1. **Every service validates the JWT independently.** The gateway is not trusted as
   the only checkpoint — defence in depth (NFR-04).
2. **Routing is by path prefix.** `/api/v1/catalog/*` → catalog. Traefik discovers
   services from Docker labels, so adding a service needs no gateway config file.

### 6.4 How an *event* flows — the important one

```
service writes state  ─┐
                       ├─ ONE local transaction   (Transactional Outbox)
writes an outbox row  ─┘
        ↓
outbox publisher (worker) polls, publishes to RabbitMQ, marks the row sent
        ↓
topic exchange `platform.events`, routing key = event name
        ↓
one durable queue per consuming service:  q.profile, q.forum, …
        ↓
consumer: claim(eventId) → handle → commit      (Inbox / idempotency)
```

**Why the outbox exists:** without it, you write to your database and then publish to
the broker as two separate operations. Crash in between and the state changed but
nobody was told — silently. With the outbox, the event is part of the same
transaction, so either both happened or neither did. **NFR-06.**

**Why the inbox exists:** delivery is at-least-once, so a consumer *will* see
duplicates. Every handler starts by claiming the event id in the same transaction as
its write. A redelivered event changes nothing.

**Be ready for this question — "what about MongoDB, which has no transactions?"**
Standalone MongoDB has no multi-document transactions, so a separate outbox collection
could not be written atomically with the post. MongoDB *does* guarantee single-document
atomicity, so in the Forum service pending events are embedded **inside the post
document** and pushed by the same `update_one` that changes the counters. That makes it
a real transactional outbox, not an approximation.

### 6.5 The event catalogue

Producers → consumers, as actually implemented:

| Event | Producer | Consumers |
|---|---|---|
| `user.registered` | identity | profile, notification |
| `user.role_granted` | identity | notification |
| `game.published` | catalog | forum, notification, achievements, profile |
| `game.price_changed` | catalog | — |
| `order.game_purchased` | order | profile, review, notification, achievements |
| `order.gift_sent` | order | notification, achievements |
| `order.refund_issued` | order | profile, review, notification, achievements |
| `trade.matched` | trading | wallet |
| `trade.payment_settled` | wallet | trading |
| `trade.settled` | trading | notification, achievements |
| `item.granted` | trading | notification, achievements |
| `forum.post_stats_changed` | forum | profile, achievements |
| `forum.post_deleted` | forum | profile, achievements |
| `festival.started` / `festival.ended` | festival | catalog, notification |
| `wallet.topped_up` | wallet | notification, achievements |
| `achievement.unlocked` | achievements | profile |

Queues: `q.profile`, `q.forum`, `q.notification`, `q.achievements`, `q.catalog`,
`q.wallet`, `q.trading`, `q.review`.

### 6.6 The patterns, and the problem each one solves

| Pattern | Where | The problem it solves |
|---|---|---|
| **Database per service** | everywhere | No service can reach into another's tables, so schemas evolve independently |
| **API Gateway** | Traefik | One entry point, one place for TLS and rate limiting |
| **Saga (orchestration)** | Order | A purchase spans Catalog, Wallet and Order. No distributed transaction — instead ordered steps with compensation |
| **Transactional Outbox** | every producer | State change and event announcement cannot diverge |
| **Inbox / idempotency keys** | every consumer, every money endpoint | At-least-once delivery and client retries must not double-charge |
| **CQRS read models** | Profile, Review, Achievements | A page that needs four services' data reads one local table instead |
| **Optimistic concurrency** | Forum reactions | Two simultaneous reactions must not lose one another |
| **Circuit breaker + timeouts** | Order's clients | A slow Wallet must fail fast, not hang the store |
| **Distributed lock** | Trading matcher | Two matching cycles must never overlap |

### 6.7 The purchase saga, step by step

Know this one cold — it is the most likely deep question.

```
1. Reject if an entitlement already exists                   → 409 ALREADY_OWNED
2. GET effective price from Catalog                          → 409 if not published
3. Create the order as PENDING and commit
       (so a crash leaves a visible record, not a mystery)
4. POST wallet /internal/purchase-split
       Idempotency-Key = the order id
       Wallet: buyer −P, developer +0.7P, platform +0.3P, ONE transaction
5. Create the entitlement, mark COMPLETED, write the outbox row
       — all in ONE local transaction
6. If step 5 fails → COMPENSATE: reverse the wallet transaction, mark FAILED
```

**Why the idempotency key is the order id:** it makes step 4 safe to retry. A network
timeout does not tell you whether the money moved. Retrying with the same key is safe
because Wallet recognises it and returns the original result instead of charging again.

### 6.8 The five hard problems, and the answers

Have one sentence ready for each:

1. **Money must never be lost or duplicated** → single ACID transaction for the split,
   append-only ledger, idempotency keys on every money endpoint, saga compensation.
2. **Events must not be lost** → transactional outbox; consumers deduplicate.
3. **A page needs four services' data** → CQRS projections, so the read path touches
   one database.
4. **Matching cycles must not overlap** → Redis lock with a TTL shorter than the
   interval, plus a duration metric that alerts before the SLA breaks.
5. **One service failing must not take down the store** → separate databases,
   asynchronous integration, timeouts and circuit breakers on the few synchronous calls.

### 6.9 Trade-offs — name them before you are asked

- **Eventual consistency** on projections. A purchase may take a second to appear on
  the profile. Accepted deliberately; money is strongly consistent, decorations are not.
- **Roles live in the JWT**, so a role change takes effect on the next sign-in.
- **Sagas instead of distributed transactions**: more code, but no cross-service locks.
- **One Postgres instance** hosting a database per service: honest about the
  compromise, and reversible in Compose alone.
- **Microservices cost more** than a monolith would for this feature set. Justified by
  NFR-01 and NFR-02, not by fashion.

---

## 7. Per-person preparation checklist

Each person, before the session:

- [ ] Run `git log --oneline -- services/<yours>` and be able to explain **every**
      commit on your service, including any made by someone else late in the project.
- [ ] Open your service's `README.md` — endpoints, events in/out, and the
      "Decisions I made" section. Those decisions are what you will be questioned on.
- [ ] Run your own tests: `docker compose exec <service> pytest -q`. Know what they
      assert and **why those specific rules**.
- [ ] Be able to draw your service's box: its database, who calls it, what it
      publishes, what it consumes.
- [ ] Have one sentence on the hardest problem in your service and how you solved it.

**Likely individual questions:**

| Service | Expect to be asked |
|---|---|
| identity | Why JWT and not sessions? What happens when a role changes? |
| catalog | Why a state machine? What stops a developer publishing their own game? |
| wallet | Why append-only? What happens if the debit succeeds and the next step fails? |
| order | Walk me through the saga. What exactly does compensation undo? |
| review | How do you know the user owns the game without calling Order? |
| trading | Why every 5 minutes? What if a cycle takes longer? Why the seller's price? |
| forum | How do you do a transactional outbox on MongoDB? |
| profile | How many services does the profile page call? (Answer: zero) |
| festival | How does a discount reach the store without changing Order? |
| achievements | What did you change in other services to add this? (Answer: nothing) |

---

## 8. Questions you will probably get, with answers

**"Why microservices and not a monolith?"**
> Honestly: for this feature set a monolith would be less work. We justify it on
> NFR-01 and NFR-02 — festivals spike store and payment traffic while forums generate
> steady read load, and a forum outage must not stop purchases. Independent scaling and
> fault isolation are the reasons; we say so rather than pretending it is free.

**"What happens if RabbitMQ goes down?"**
> Synchronous flows keep working — buying a game still succeeds, because the purchase
> path is REST. Events accumulate in each service's outbox table and are published when
> the broker returns; consumers reconnect automatically with backoff. Nothing is lost,
> projections just lag.

**"What if a service is down when another calls it?"**
> Synchronous calls have timeouts and a circuit breaker, so the caller fails fast with a
> clear error instead of hanging. If Wallet is down, the purchase returns 503 and no
> order is left half-created.

**"How do you avoid double-charging?"**
> Idempotency keys on every money endpoint, stored in the same transaction as the money
> movement. The key for a purchase is the order id, so a retry is provably the same
> request.

**"Is your data consistent?"**
> Where it must be, yes: the 70/30 split is one ACID transaction. Where it need not be,
> we chose eventual consistency deliberately — the profile widget can lag a second.
> That choice is written in the Phase 1 report, §5.3.

**"How would you scale this?"**
> The services are stateless, so more replicas. The Kubernetes manifests include an HPA
> on Catalog specifically, because NFR-01 says festival traffic hits the store hardest.
> Session state lives in the JWT and the caches, not in the app.

**"What would you do differently?"**
> Freeze the contracts harder and earlier. Most of the bugs we found late were contract
> mismatches between services — one side sending a field the other did not read. Contract
> tests between services would have caught them at build time instead of in integration.

---

## 9. Timing and failure plan

| Segment | Minutes |
|---|---|
| Opening + landing | 2 |
| Acts 1–2 (accounts, publishing) | 3 |
| Acts 3–5 (wallet, purchase, profile) | 4 |
| Acts 6–9 (reviews, forum, gift, refund) | 4 |
| Acts 10–11 (marketplace, festival) | 3 |
| Act 12 (bonus, ops) | 2 |
| Architecture + questions | remainder |

**If something breaks live:**

1. Do not debug in front of them. Say what should happen and move on.
2. Fall back to `make verify` — it proves the same flows from the terminal in about
   a minute.
3. `make fresh && make seed` is your reset, but it costs minutes. Only if you must.

**Have `make seed`'s printed accounts written down.** Fumbling for a password in front
of graders costs more than any bug.
