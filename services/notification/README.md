# notification service

**Owner (Wave):** B3
**Status:** ✅ implemented (Phase 3 of B3)

## Purpose

In-app notifications: gifts received (with the message the sender paid for), review
outcomes, sales, trades, refunds and festival announcements.

**This service is a pure consumer.** No service calls it; it calls no service. It was
added to the platform purely by subscribing to events that already existed, with zero
changes anywhere else — which is **NFR-08 (modifiability) demonstrated rather than
claimed**. It is worth saying exactly that in the demo.

## Endpoints

Base: `http://localhost:8000/api/v1/notification` (gateway) or `:8011` directly.

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/notifications/me` | any | `?unreadOnly=&limit=&offset=` |
| POST | `/notifications/{id}/read` | owner | Mark one read |
| POST | `/notifications/read-all` | any | Mark all read |
| GET | `/health`, `/ping` | public | smoke checks |

The HTTP surface is **read-only by design** — there is no endpoint that creates a
notification. The only way one comes into existence is a domain event.

## Database

MongoDB `notification`.

| Collection | Contents |
|---|---|
| `notifications` | userId, type, title, body, data, read, createdAt |
| `users` | ids seen via `user.registered`, used to fan out broadcasts |
| `processed_events` | inbox dedup (`_id = eventId`) |

## Events consumed — queue `q.notification`

| Event | Who is notified |
|---|---|
| `user.registered` | (no notification — builds the broadcast audience) |
| `user.role_granted` | the user |
| `game.published` | the developer |
| `order.game_purchased` | **both** the recipient and the developer |
| `order.gift_sent` | the recipient, **including the paid-for message (US-17)** |
| `order.refund_issued` | the user |
| `wallet.topped_up` | the user |
| `item.granted` | the receiver |
| `trade.settled` | **both** buyer and seller |
| `festival.started` | **broadcast** to every known user |

Publishes nothing.

## Decisions I made

1. **`build(event, payload) -> list[Notification]` is a pure function** in the domain
   layer, with no database or broker in sight. All 16 unit tests run with no
   infrastructure. Returning a *list* matters: a purchase legitimately notifies two
   different people.

2. **Unknown events return `[]` rather than raising.** A pure consumer must never
   become the reason another team cannot add an event. Verified by a test and by an
   integration check that fires a nonsense event and asserts the worker survives.

3. **Broadcasts use a sentinel recipient (`*`)** resolved by the worker into a fan-out
   over the `users` collection, so the domain function stays pure and the fan-out stays
   an infrastructure concern.

4. **Events are marked processed *after* delivery**, same reasoning as the forum
   worker: standalone MongoDB cannot make the two writes atomic, and a duplicate
   notification is far less harmful than one that is silently never sent.

5. **Ownership is enforced inside the query filter**, not by a separate check. A user
   marking someone else's notification read gets a 404 — they cannot even learn that it
   exists.

6. **Money is rendered only at the edge.** Amounts travel as integer minor units
   everywhere and become `4,500.00` only in the notification body.

## Tests

```bash
cd services/notification && pytest tests -q     # 16 domain tests, no Docker
docker compose exec notification pytest -q

docker compose up -d mongo rabbitmq notification notification-worker
python scripts/verify_b3.py
```

**Verified live:** 16/16 unit tests and 13 integration checks — two-sided purchase
notifications, the US-17 gift message arriving intact, currency rendering, broadcast
fan-out to multiple users, read-state isolation between users, and survival of an
unknown event.

## Known gaps

- **Email is out of scope for Phase 2.** The Phase 1 catalogue mentions an email
  provider; only in-app notifications are implemented. Nothing is silently dropped —
  there is simply no SMTP path.
- Broadcast fan-out writes one document per known user. Fine at course scale; a real
  deployment would store the announcement once and resolve it at read time.
