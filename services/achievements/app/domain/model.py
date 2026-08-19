"""Achievements domain layer (bonus feature, Phase 1 Report section 6.3).

Pure Python: no FastAPI, no SQLAlchemy, no broker. Two decisions live here --
which counters an event moves, and which badges a set of counters earns -- and both
are fully unit-testable without infrastructure.

Why this feature is the right bonus to build: it is a PURE EVENT CONSUMER. It reads
events that already existed and required no change to any other service. That is
NFR-08 (a new domain must not require changes to unrelated services) demonstrated as
working software rather than asserted in a document.
"""

from __future__ import annotations

from dataclasses import dataclass

XP_PER_LEVEL = 500

# Counter names. Kept as constants so the event mapping and the rules cannot drift.
GAMES_OWNED = "games_owned"
GIFTS_SENT = "gifts_sent"
TRADES_COMPLETED = "trades_completed"
TOTAL_SPENT_MINOR = "total_spent_minor"
TOPUPS = "topups"
ITEMS_RECEIVED = "items_received"
GAMES_PUBLISHED = "games_published"
# Derived from the user_posts table rather than an incrementing counter, because a
# post's stats change many times and a counter would over-count.
POSTS_AUTHORED = "posts_authored"
MAX_POST_REACTIONS = "max_post_reactions"


class DomainError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class AchievementDef:
    code: str
    title: str
    description: str
    icon: str
    xp: int
    counter: str
    threshold: int

    def progress(self, stats: dict[str, int]) -> tuple[int, int]:
        return min(stats.get(self.counter, 0), self.threshold), self.threshold

    def earned_by(self, stats: dict[str, int]) -> bool:
        return stats.get(self.counter, 0) >= self.threshold


DEFINITIONS: tuple[AchievementDef, ...] = (
    AchievementDef("FIRST_PURCHASE", "First Purchase",
                   "Buy your first game.", "🎮", 50, GAMES_OWNED, 1),
    AchievementDef("COLLECTOR_5", "Collector",
                   "Own five games at once.", "📚", 100, GAMES_OWNED, 5),
    AchievementDef("LIBRARIAN_20", "Librarian",
                   "Own twenty games at once.", "🏛️", 250, GAMES_OWNED, 20),
    AchievementDef("GENEROUS", "Generous",
                   "Send a game as a gift.", "🎁", 75, GIFTS_SENT, 1),
    AchievementDef("SANTA", "Secret Santa",
                   "Send five gifts.", "🎅", 200, GIFTS_SENT, 5),
    AchievementDef("TRADER", "Trader",
                   "Complete a marketplace trade.", "📈", 100, TRADES_COMPLETED, 1),
    AchievementDef("MARKET_MAKER", "Market Maker",
                   "Complete ten trades.", "💹", 300, TRADES_COMPLETED, 10),
    AchievementDef("BIG_SPENDER", "Big Spender",
                   "Spend 10,000 in total.", "💎", 200, TOTAL_SPENT_MINOR, 1_000_000),
    AchievementDef("WELL_FUNDED", "Well Funded",
                   "Top up your wallet.", "💰", 25, TOPUPS, 1),
    AchievementDef("COMMUNITY_VOICE", "Community Voice",
                   "Write ten forum posts.", "💬", 100, POSTS_AUTHORED, 10),
    AchievementDef("POPULAR_POST", "Crowd Pleaser",
                   "Get ten reactions on a single post.", "🔥", 150, MAX_POST_REACTIONS, 10),
    AchievementDef("CREATOR", "Creator",
                   "Publish a game on the platform.", "🛠️", 150, GAMES_PUBLISHED, 1),
    AchievementDef("COLLECTOR_ITEMS", "Hoarder",
                   "Receive ten in-game items.", "🎒", 75, ITEMS_RECEIVED, 10),
)

BY_CODE: dict[str, AchievementDef] = {d.code: d for d in DEFINITIONS}


def level_for_xp(total_xp: int) -> int:
    """Level 1 at 0 XP, then one level per XP_PER_LEVEL."""
    if total_xp < 0:
        raise DomainError("INVALID_XP", "XP cannot be negative")
    return 1 + total_xp // XP_PER_LEVEL


def xp_to_next_level(total_xp: int) -> int:
    return XP_PER_LEVEL - (total_xp % XP_PER_LEVEL)


def evaluate(stats: dict[str, int], already_unlocked: set[str]) -> list[AchievementDef]:
    """Which achievements are newly earned by these counters?

    Only ever returns badges NOT already held, so re-evaluating after every event is
    cheap and cannot award the same badge (or its XP) twice. Achievements are never
    revoked -- a refund can drop `games_owned` below the threshold again, but taking a
    badge back once earned would be hostile, so `already_unlocked` short-circuits it.
    """
    return [
        d for d in DEFINITIONS
        if d.code not in already_unlocked and d.earned_by(stats)
    ]


@dataclass(frozen=True)
class CounterDelta:
    user_id: str
    counter: str
    delta: int


def counter_deltas(event_name: str, payload: dict) -> list[CounterDelta]:
    """Which counters does this event move, and for whom?

    Pure: returns intentions, applies nothing. Unknown events yield [] so that another
    team adding an event can never break this service.
    """
    p = payload or {}
    out: list[CounterDelta] = []

    if event_name == "order.game_purchased":
        owner = p.get("recipientId") or p.get("buyerId")
        if owner:
            out.append(CounterDelta(owner, GAMES_OWNED, 1))
        buyer = p.get("buyerId")
        price = int(p.get("pricePaidMinor") or 0)
        if buyer and price:
            out.append(CounterDelta(buyer, TOTAL_SPENT_MINOR, price))

    elif event_name == "order.refund_issued":
        # The library shrinks again; the badge, once earned, stays.
        if p.get("userId"):
            out.append(CounterDelta(p["userId"], GAMES_OWNED, -1))

    elif event_name == "order.gift_sent":
        if p.get("senderId"):
            out.append(CounterDelta(p["senderId"], GIFTS_SENT, 1))

    elif event_name == "trade.settled":
        for side in ("buyerId", "sellerId"):
            if p.get(side):
                out.append(CounterDelta(p[side], TRADES_COMPLETED, 1))

    elif event_name == "wallet.topped_up":
        if p.get("userId"):
            out.append(CounterDelta(p["userId"], TOPUPS, 1))

    elif event_name == "item.granted":
        if p.get("userId"):
            out.append(CounterDelta(p["userId"], ITEMS_RECEIVED, int(p.get("quantity") or 1)))

    elif event_name == "game.published":
        if p.get("developerId"):
            out.append(CounterDelta(p["developerId"], GAMES_PUBLISHED, 1))

    return out


def clamp_counter(value: int) -> int:
    """Counters are never negative: a refund on an empty library must not make
    `games_owned` go to -1 and then require two purchases to earn the first badge."""
    return max(0, value)
