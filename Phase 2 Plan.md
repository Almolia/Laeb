# Phase 2 — 7-Day Implementation Plan (two waves)

**Group 3 · Game Distribution Platform · Microservice Systems Design**
Methodology: Disciplined Agile Delivery — run as **daily iterations** with a stand-up, a board, and a Definition of Done.

> **Per-person task guides live in [`docs/tasks/`](docs/tasks/README.md).** Each of the six people has a step-by-step document covering everything they need to do, in order, with acceptance criteria. Read your own guide plus §2, §3 and §7 of this file.

---

## 0. The rules we are actually graded on

Straight from `Project Definition.pdf` (§2.2 and the preamble). These constrain every decision below:

| Rule | Consequence for us |
|---|---|
| Phase 2 = **5 points** (Phase 1 = 3, total 8 mandatory + 1 bonus) | This is the biggest single deliverable of the course |
| **"Implementation must be done exactly per your Phase 1 document; conformance will definitely be checked"** | Every deviation must be back-ported into `Phase 1 Report.md` before we submit |
| "You may update the Phase 1 document if needed" | Deviating is *allowed* — silently deviating is not |
| **"Participation of all members is mandatory and in Phase 2 will be verified from the version-control history"** | Every person needs their own real, spread-out commits. One person merging everything = lost marks |
| "After Phase 1 grades, you must fix the issues raised against your design" | **Open item:** we need the Phase 1 feedback. Whatever the TA flagged gets fixed in the doc *and* in the code |
| Dockerizing is **mandatory**; correct Docker Compose use required | `git clone && docker compose up` must work on a clean machine |
| **+0.4** for Kubernetes | Stretch goal, Day 7 (B2) |
| **+0.6** for the competitive-advantage feature (TA-approved) | **Open item:** which of our three Phase 1 proposals did the TA approve? |

**Two things to confirm with the TA before Day 1 ends** (Ali, today) — the Phase 1 feedback, and which bonus feature was approved.

---

## 1. Scope: 39 user stories → 11 services + gateway

Nothing in the requirements gets cut. What we *do* control is how much ceremony each service carries.

**Real domain complexity is concentrated in 5 places.** Everything else is CRUD:
1. Publishing state machine (US-09…US-13)
2. Purchase / gift / refund sagas + 70/30 split (US-14…US-18, US-36)
3. Append-only wallet ledger with idempotency (US-34…US-36)
4. The 5-minute matching engine (US-27, US-28)
5. CQRS projections + presence (US-06…US-08)

Protect those five. Everything else is a means of demonstrating them.

### Frontend

**We are not building an SPA.** The project definition never asks for one; this is an architecture course. We deliver:
- Swagger/OpenAPI per service, aggregated behind the gateway
- A Postman collection covering all 39 stories
- A `scripts/demo.sh` that drives the full happy path end-to-end with real HTTP calls

⚠️ Our Phase 1 container diagram shows a "Web / Mobile Client (SPA)". Either mark it explicitly as *out of scope for Phase 2 / consumer of the public API*, or build a single static HTML page on Day 7. **Pick one — do not leave the mismatch.**

---

## 2. Six decisions to lock in the first hour

These are cheap now and enormously expensive on Day 2. Write each one as a short ADR in `docs/adr/`.

**ADR-01 — One language, one framework, one service template.**
Recommendation: **Python + FastAPI**. Fastest to write, ~80 MB per container (we will run ~18 containers), Pydantic gives us free request validation and OpenAPI, and Clean Architecture maps onto it without ceremony.
*If your team is genuinely stronger in Java/TypeScript, use that instead* — but pick **one**. Six people debugging six toolchains — across two waves that barely overlap — is how this project fails. Note: Spring Boot × 11 services will likely exhaust a laptop's RAM; if you go Java, plan for it.

**ADR-02 — Database-per-service, logically.**
One Postgres container with **one database + one user per service** (no cross-service schema access, no shared tables, no cross-database joins). Same for one MongoDB container with a database per service. This satisfies the pattern exactly — nothing is shared — while saving ~5 containers of RAM. Document that scaling to separate instances is a Compose change, not a code change.

**ADR-03 — Drop Elasticsearch.**
Postgres full-text search for the store, MongoDB text indexes for forum search. Both give us US-33 and store search in a few lines. ES costs ~1 GB of RAM and a day of tuning for zero extra marks. Update §3.2 and §5.2 of the Phase 1 report.

**ADR-04 — REST + JSON internally, not gRPC.**
Our Phase 1 doc specifies gRPC for `Order → Catalog` and `Order → Wallet`. Proto tooling across 11 services is not worth it here. Go REST-internal, document the reasoning (and note that the synchronous-call boundary is unchanged — only the transport). *Optional Day-7 stretch:* add gRPC for the single `Wallet.debit` call as a showcase.

**ADR-05 — RabbitMQ topology.**
One topic exchange `platform.events`. Routing key = event name. One durable queue per consuming service. Transactional Outbox table in every producing service + a polling publisher in the shared kernel. Every consumer keeps a `processed_events(event_id UNIQUE)` table for idempotency.

**ADR-06 — Payment gateway is mocked.**
A tiny `mock-psp` container that accepts a charge request and calls back a webhook. **We never receive, log, or store card numbers** — that is NFR-04 and it is a talking point in the demo, not an omission.

---

## 3. Contracts to freeze before anyone writes business logic

A1 publishes these to `docs/contracts.md` on Day 1. Nobody waits for anybody else once these exist — you code against the contract and stub the other side.

**JWT (HS256, shared secret via env; Identity signs, gateway + every service validate):**
```json
{ "sub": "<userId>", "username": "...", "roles": ["BASE_USER","DEVELOPER","SUPPORT","ADMIN"], "iat": 0, "exp": 0 }
```

**Headers:** `X-Correlation-Id` (gateway generates if absent, propagate everywhere, log it) · `Idempotency-Key` (required on every money-moving endpoint).

**Error envelope:** `{"error": {"code": "...", "message": "...", "correlationId": "..."}}`

**Routing:** `/api/v1/<service>/...` at the gateway.

**Ports:** gateway 8000 · identity 8001 · profile 8002 · catalog 8003 · order 8004 · wallet 8005 · review 8006 · trading 8007 · forum 8008 · festival 8009 · media 8010 · notification 8011

**Event catalog** (name → payload → consumers):

| Event | Payload | Consumed by |
|---|---|---|
| `user.registered` | userId, username, email | Profile |
| `user.role_granted` | userId, role, grantedBy | Notification |
| `game.published` | gameId, developerId, title, price | Forum (create board), Notification |
| `game.price_changed` | gameId, price | — |
| `order.game_purchased` | orderId, gameId, buyerId, recipientId, developerId, pricePaid, isGift | Profile, Review, Notification |
| `order.gift_sent` | orderId, gameId, senderId, recipientId, message | Notification |
| `order.refund_issued` | orderId, gameId, userId, amount | Profile, Notification |
| `trade.matched` | tradeId, itemId, buyerId, sellerId, price, qty | Wallet |
| `trade.payment_settled` | tradeId, ok | Trading |
| `trade.settled` | tradeId, … | Notification |
| `item.granted` | itemId, userId, qty | Notification |
| `forum.post_stats_changed` | postId, authorId, gameId, reactionCount, commentCount | Profile |
| `festival.started` / `festival.ended` | festivalId, entries[{gameId, discountPercent}], startsAt, endsAt | Catalog |
| `wallet.topped_up` | userId, amount, source | Notification |

**Repo layout:**
```
/services/<name>/app/{domain,application,adapters,infrastructure}   # Clean Architecture, per Phase 1 §3.1
/libs/shared-kernel/        # JWT middleware, RBAC, correlation ID, outbox, idempotency, event envelope
/gateway/
/deploy/{docker-compose.yml, .env.example, k8s/}
/docs/{adr/, contracts.md, traceability.md}
/scripts/{seed.py, demo.sh}
```

---

## 4. Who does what — two waves

Three people are available on **Days 1–2** only. Three more join on **Day 4** and work to **Day 7**. Wave A therefore owns the foundation and the three services that everything else depends on; Wave B owns the eight remaining services, integration, and the submission.

**Full step-by-step guides: [`docs/tasks/`](docs/tasks/README.md)** — one document per person.

### Wave A — Days 1–2

| Guide | Owns |
|---|---|
| [A1 — Platform & Foundation](docs/tasks/A1-platform-foundation.md) | Repo skeleton, service template, shared kernel, Docker Compose, Traefik, observability, stubs for all 11 services, frozen contracts, `HANDOFF.md` |
| [A2 — Identity & Catalog](docs/tasks/A2-identity-catalog.md) | **Identity** (auth, JWT, 4 roles, role requests) + **Catalog** (publishing state machine, effective price, store search) |
| [A3 — Wallet & Payments](docs/tasks/A3-wallet-payments.md) | **Wallet** (append-only ledger, 70/30 split, idempotency, top-up, gift cards) + mock PSP |

Why these three services: Identity blocks everyone — nothing is testable without a token. Catalog and Wallet are the only two services others call **synchronously**, and they hold the deepest domain logic in the project.

### Wave B — Days 4–7

| Guide | Owns |
|---|---|
| [B1 — Order, Reviews & Release](docs/tasks/B1-order-reviews-release.md) | **Order** (purchase / gift / refund sagas, entitlements) + **Review** + the **submission package** |
| [B2 — Marketplace & Festivals](docs/tasks/B2-marketplace-festivals.md) | **Trading** (items, grants, order book, 5-minute matching engine, settlement saga) + **Festival** + Kubernetes |
| [B3 — Social, Profile & Media](docs/tasks/B3-social-profile-media.md) | **Profile** (presence, CQRS projections) + **Forum** + **Media** + **Notification** + bonus **Achievements** |

Every Wave B service is a leaf or an event consumer, so all three can work in parallel with almost no coordination. The only synchronous cross-calls are B1 → Catalog and B1 → Wallet, both of which exist and are documented by end of Day 2.

### The governing constraint

**Wave A may be unreachable after Day 2.** Their real deliverable is a repository a stranger can clone, run, and extend on Day 4 without asking a question. Every hour Wave A spends on `docs/HANDOFF.md` and per-service READMEs saves Wave B two.

---

## 5. Seven-day schedule

| Day | Who | Focus | Gate |
|---|---|---|---|
| **1** | A1, A2, A3 | A1 pushes the template by 12:00 (everyone is blocked until then). A2 ships Identity by 17:00. A3 builds the ledger and the 70/30 split. | **M1:** `docker compose up` green, all services healthy, Identity issues valid JWTs |
| **2** | A1, A2, A3 | A2 completes Catalog. A3 completes top-up, gift cards, reversal, trade settlement. A1 completes gateway routing, observability, all 11 stubs, contracts, **handoff**. | **M2 (hard gate):** three services feature-complete with tests; every other service a healthy stub; `contracts.md` and `HANDOFF.md` complete; `main` green |
| **3** | — | Buffer. Nobody required. | |
| **4** | B1, B2, B3 | Onboard from the handoff (90 min), then start. B1: purchase saga. B2: the matching algorithm as a tested pure function. B3: Profile + presence. | Everyone has the stack running and a commit |
| **5** | B1, B2, B3 | B1: gift (+0.2%) and refund. B2: items, grants, order book. B3: projections, Notification, Media. | **M3:** purchase saga end-to-end — Order → Catalog price → Wallet 70/30 → entitlement → event → projection |
| **6** | B1, B2, B3 | B1: Review. B2: scheduler, Redis lock, settlement saga. B3: Forum + search + top-5 widget. **Afternoon: all three integrate together.** | **M4:** all 39 user stories demonstrable through the API |
| **7** | B1, B2, B3 | Morning: hardening — idempotency, compensation, circuit breakers, metrics. Afternoon: B1 owns the release; B2 does Kubernetes; B3 does Achievements. | **M5:** clean clone → one command → `demo.sh` passes → docs match code → tagged |

If Wave B joins on Day 5 rather than Day 4, compress Days 4 and 5 into one and cut from each person's cut list (at the end of every task guide), not from the critical path.

## 6. Definition of Done (per service — no exceptions)

- [ ] `/health`, `/ready`, `/metrics`, `/docs` (OpenAPI)
- [ ] Dockerfile; in Compose; starts clean from an empty volume; migrations run on boot
- [ ] JWT validated + RBAC enforced on every protected route
- [ ] Structured JSON logs carrying `X-Correlation-Id`
- [ ] Outbox row written **in the same transaction** as any state change others care about
- [ ] Consumers idempotent (`processed_events` unique constraint)
- [ ] ≥1 unit test on the domain rule it owns (70/30 · 12-hour window · 0.2% surcharge · matcher · state machine)
- [ ] README section: endpoints, events in/out, env vars
- [ ] Its user stories are in `demo.sh`

---

## 7. Phase 1 document fixes (do this before implementing)

**🔴 Blocking contradiction — the gift surcharge.** The project definition says **0.2%** of the game price (`۰.۲ درصد`). Our report says 0.2% in US-17, but §3.2 (Order Service row) and §5.1 both say **"200% surcharge = 3× total"**. Those cannot both ship.
**The correct value is 0.2%.** Fix §3.2 and §5.1 before P4 writes the gift flow, or we implement the wrong requirement and lose marks on both conformance *and* correctness.

**Also to update in `Phase 1 Report.md`:**
- §3.2 / §5.2 — remove Elasticsearch (ADR-03), remove gRPC (ADR-04)
- §3.2 — Publishing Workflow merged into Catalog (§5.3 already anticipates this; state it as done)
- §4.2 — resolve the SPA question (§1 above)
- §3.3 — note the logical database-per-service arrangement (ADR-02)
- §6 — mark which bonus feature the TA approved and that it is implemented
- **Whatever the Phase 1 grading feedback raised** — mandatory per the project definition

Add a short changelog section listing each change and its reason. That is exactly what "conformance checking" looks for, and it turns deviations from a liability into evidence of engineering judgement.

---

## 8. Process rules — these carry marks

1. **Everyone commits under their own identity, every day.** The definition says participation is verified from version-control history. Six contributors with commits spread across all three days. No "final merge by one person."
2. **Branch per person** (`feat/wallet`, `feat/trading`, …), PR into `main`, one teammate reviews. PRs are also your DAD evidence.
3. **Small, frequent, conventional commits** (`feat(wallet): 70/30 split in single tx`). A single 5,000-line commit on your last day looks exactly like what it looks like.
4. **Never break `main`.** If `docker compose up` is red on `main`, that is the whole team's top priority.
5. **Daily stand-up, 15 minutes.** Blockers only. Record the notes — they go in the report as methodology evidence.
6. **Contracts change only by announcement.** Change `docs/contracts.md` first, tell the affected owner, then code.

---

## 9. Bonus points (+1.0)

- **+0.4 Kubernetes** — one Deployment + Service per microservice, ConfigMaps/Secrets for env, one HPA (Catalog or Order, justified by NFR-01: "scale the store independently during festivals"). Day 7 PM, owned by B2. Only start once M4 is safe.
- **+0.6 Competitive-advantage feature** — must be the TA-approved one. If the choice is still open, **§6.3 Achievements** is the cheapest by a wide margin: a pure event consumer + Postgres, zero changes to existing services, and it *demonstrates* NFR-08 (a new service plugs into the event stream and touches nothing else). §6.2 MarketAnalytics is the natural second choice and pairs with P6's `trade.matched` stream.

---

## 10. Risks and the cut list

| Risk | Mitigation |
|---|---|
| **A1's template slips past Day 1 noon → A2 and A3 idle** | A1 does nothing else first. A2/A3 write pure domain code + tests meanwhile — no framework needed |
| **Wave A leaves an undocumented repo → Wave B loses a day** | `HANDOFF.md` + per-service READMEs are a Day-2 gate, not a nice-to-have. This is the single biggest risk in the plan |
| Identity late → nothing testable | Hard 17:00 Day 1 deadline; ship auth first, Catalog second |
| Wave B blocked by a Wave A bug they can't ask about | A2/A3 write "For B1" / "For B2" integration sections with worked curl examples |
| RAM exhaustion (~18 containers) | ADR-02 + ADR-03; set container memory limits; test on the weakest laptop on Day 1 |
| Matching engine overruns the 5-min window | Redis lock from the start; cycle-duration metric from the start |
| Wave B joins Day 5 not Day 4 | Compress B's Days 4–5; cut from each guide's cut list, never from the critical path |
| Docs drift from code | A1 writes ADRs *as decisions are made*; B1 back-ports them on Day 7 |

**If we fall behind, cut in this order** — and record each cut in the report:
1. Kubernetes manifests
2. Grafana dashboards (keep `/metrics` — the endpoint is what proves NFR-10)
3. Media service (store URLs / a shared volume instead)
4. Notification service (log-only sink)
5. Emoji reactions on *reviews* (keep them on forum posts)
6. Festival folded into Catalog (update the doc if so)

**Never cut, at any cost:** purchase + 70/30 split + 12-hour refund · the 5-minute matching engine · RBAC across all four roles · `docker compose up` · document ↔ implementation conformance.

---

## 11. Do this in the next 90 minutes

1. **Ali** → ask the TA for two things: the **Phase 1 grading feedback** (fixing it is mandatory) and **which bonus feature was approved**.
2. **Whole team** → 20-minute call. Assign A1/A2/A3 and B1/B2/B3, confirm ADR-01…ADR-06, everyone reads their guide in [`docs/tasks/`](docs/tasks/README.md).
3. **A1** → start immediately. The shared kernel and service template must be pushed by **12:00 on Day 1**.
4. **A2 and A3** → do not wait for A1. Write your domain layer and its unit tests now — pure Python, no framework, no database. Section 1 of each of your guides is exactly this.
5. **Everyone in Wave A** → **make your first commit today.** Participation is graded from git history and the repo currently has one commit by one author.

**Wave B:** your guides are already written. Read them before Day 4 so you arrive knowing what you own — an hour of reading now buys you half a day.
