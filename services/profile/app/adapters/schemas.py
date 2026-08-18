"""Request/response models for the Profile HTTP API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class UpdateProfileIn(BaseModel):
    displayName: str | None = Field(default=None, max_length=100)
    avatarUrl: str | None = Field(default=None, max_length=500)
    bio: str | None = Field(default=None, max_length=2000)


class BulkPresenceIn(BaseModel):
    userIds: list[str] = Field(default_factory=list, max_length=200)


class PurchasedGameOut(BaseModel):
    gameId: str
    title: str | None = None
    pricePaidMinor: int | None = None
    isGift: bool = False
    purchasedAt: str | None = None


class TopPostOut(BaseModel):
    postId: str
    gameId: str
    title: str
    reactionCount: int
    commentCount: int
    score: int


class AchievementOut(BaseModel):
    code: str
    title: str | None = None
    icon: str | None = None
    xp: int = 0
    unlockedAt: str | None = None


class AchievementsSummaryOut(BaseModel):
    level: int = 1
    totalXp: int = 0
    unlockedCount: int = 0
    recent: list[AchievementOut] = Field(default_factory=list)


class ProfileOut(BaseModel):
    userId: str
    username: str
    displayName: str
    avatarUrl: str | None = None
    bio: str | None = None
    online: bool = False
    purchasedGames: list[PurchasedGameOut] = Field(default_factory=list)
    topPosts: list[TopPostOut] = Field(default_factory=list)
    achievements: AchievementsSummaryOut = Field(default_factory=AchievementsSummaryOut)
    createdAt: str | None = None


class PresenceOut(BaseModel):
    userId: str
    online: bool


class HeartbeatOut(BaseModel):
    ok: bool
    ttlSeconds: int
