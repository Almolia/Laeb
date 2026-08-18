"""Request/response models for the Forum HTTP API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CreatePostIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=20_000)
    mediaUrls: list[str] = Field(default_factory=list, max_length=10)


class UpdatePostIn(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    body: str | None = Field(default=None, max_length=20_000)


class CreateCommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=5_000)


class ReactionIn(BaseModel):
    emoji: str = Field(min_length=1, max_length=8)


class CommentOut(BaseModel):
    commentId: str
    postId: str
    authorId: str
    authorUsername: str | None = None
    body: str
    createdAt: str | None = None


class PostOut(BaseModel):
    postId: str
    gameId: str
    authorId: str
    authorUsername: str | None = None
    title: str
    body: str
    mediaUrls: list[str] = Field(default_factory=list)
    reactions: dict[str, int] = Field(default_factory=dict)
    reactionCount: int = 0
    commentCount: int = 0
    myReaction: str | None = None
    createdAt: str | None = None
    updatedAt: str | None = None


class PostDetailOut(PostOut):
    comments: list[CommentOut] = Field(default_factory=list)


class PostPageOut(BaseModel):
    items: list[PostOut] = Field(default_factory=list)
    total: int = 0
    limit: int = 20
    offset: int = 0
    query: str | None = None


class CommentPageOut(BaseModel):
    items: list[CommentOut] = Field(default_factory=list)
    total: int = 0


class BoardOut(BaseModel):
    gameId: str
    title: str | None = None
    postCount: int | None = None
    createdAt: str | None = None
