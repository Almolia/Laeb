# Phase 2 — Task Assignments (7-day plan, two waves)

## The situation

- **Deadline:** end of Day 7.
- **Wave A — 3 people, available Days 1–2 only.** They build the foundation and the three services everything else calls. Then they are gone.
- **Day 3:** buffer. Nobody is required to work.
- **Wave B — 3 people, joining Day 4 (or Day 5), working to Day 7.** They build the remaining eight services, integrate everything, harden the NFRs, and ship the submission.

Person-days: Wave A = 3 × 2 = 6. Wave B = 3 × 4 = 12. Total 18 — the same budget as the original 6 × 3 plan, just sequenced.

## The governing constraint

**Wave A may not be reachable after Day 2.** So Wave A's job is not just "write three services" — it is to leave behind a repository that a person who has never seen the project can clone, run, and extend on Day 4 *without asking anyone a question*. Every hour Wave A spends on `docs/HANDOFF.md` and on service stubs saves Wave B two.

Everything Wave A owns is chosen on one rule: **if Wave B would be blocked by it, or would have to make a decision about it, Wave A does it.**

## Wave A — Days 1 and 2

| Doc | Person | Owns |
|---|---|---|
| [A1-platform-foundation.md](A1-platform-foundation.md) | A1 | Repo skeleton, service template, shared kernel, Docker Compose, Traefik gateway, observability, stubs for all 11 services, frozen contracts, HANDOFF.md |
| [A2-identity-catalog.md](A2-identity-catalog.md) | A2 | **Identity Service** (auth, JWT, 4 roles, role requests) + **Catalog Service** (publishing state machine, effective price, store search) |
| [A3-wallet-payments.md](A3-wallet-payments.md) | A3 | **Wallet Service** (append-only ledger, 70/30 split, idempotency, top-up, gift cards) + mock payment gateway |

Why these three services: Identity blocks *everyone* (nothing can be tested without a JWT). Catalog and Wallet are the only two services that others call **synchronously** — Order calls both, Trading calls Wallet. They also hold the deepest domain logic in the project, so they deserve the people who start fresh rather than the people racing a deadline.

## Wave B — Days 4 to 7

| Doc | Person | Owns |
|---|---|---|
| [B1-order-reviews-release.md](B1-order-reviews-release.md) | B1 | **Order Service** (purchase / gift / refund sagas, entitlements) + **Review Service** + owns the **final submission package** |
| [B2-marketplace-festivals.md](B2-marketplace-festivals.md) | B2 | **Trading Service** (items, grants, order book, 5-minute matching engine, settlement saga) + **Festival Service** + Kubernetes manifests |
| [B3-social-profile-media.md](B3-social-profile-media.md) | B3 | **Profile Service** (presence, CQRS projections) + **Forum Service** + **Media Service** + **Notification Service** + the bonus **Achievements Service** |

Every Wave B service is either a leaf or an event consumer, so the three of you can work in parallel with almost no coordination. The only synchronous cross-calls in Wave B are B1 → Catalog and B1 → Wallet, both of which already exist and are documented by Day 2.

## Milestones

| When | Milestone |
|---|---|
| End of Day 1 | `docker compose up` runs; all 12 containers healthy; Identity issues valid JWTs |
| **End of Day 2 (Wave A hard gate)** | Identity + Catalog + Wallet feature-complete with tests; every other service exists as a healthy stub; `docs/contracts.md` and `docs/HANDOFF.md` complete |
| End of Day 5 | Purchase saga end-to-end: Order → Catalog price → Wallet 70/30 → entitlement → event → projection |
| End of Day 6 | All 39 user stories demonstrable through the API |
| End of Day 7 | Clean clone → `docker compose up` → `demo.sh` passes → docs match code → tagged and submitted |

## Rules that apply to everyone

1. **Commit under your own name, every day you work.** The project definition states Phase 2 participation is verified from version-control history. Wave A: that means real commits on Days 1 and 2. Wave B: Days 4–7.
2. **Branch per person** (`feat/a1-platform`, `feat/b2-trading`), PR into `main`, squash-merge. Never push to `main` directly.
3. **Small commits with conventional messages** — `feat(wallet): 70/30 split in single transaction`.
4. **Never break `main`.** If `docker compose up` is red on `main`, fixing it outranks everything else you are doing.
5. **`docs/contracts.md` is law.** If you need to change a contract, change that file first, then the code, and note it in the PR description.
6. **All money is integer minor units.** Never a float, anywhere, in any service. See `docs/contracts.md` §Money.

## Stack (locked — ADR-01)

Python 3.12 · FastAPI · SQLAlchemy 2.0 (sync) + Alembic · PyMongo · redis-py · pika · Traefik · Docker Compose. Do not introduce a second language or a second framework.
