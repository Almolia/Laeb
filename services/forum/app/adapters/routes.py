"""HTTP adapter for the Forum service (US-29 .. US-33)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query, Response

from shared_kernel.auth import CurrentUser, get_current_user, optional_user

from app.adapters.schemas import (
    BoardOut,
    CommentOut,
    CommentPageOut,
    CreateCommentIn,
    CreatePostIn,
    PostDetailOut,
    PostOut,
    PostPageOut,
    ReactionIn,
    UpdatePostIn,
)
from app.application import service as svc
from app.domain.model import Actor
from app.infrastructure.mongo import db

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/forum", tags=["forum"])


def _actor(user: CurrentUser) -> Actor:
    return Actor(user_id=user.user_id, roles=tuple(user.roles))


def _viewer_id(user: CurrentUser | None) -> str | None:
    return user.user_id if user else None


# --- US-29: boards -------------------------------------------------------------

@router.get("/boards", response_model=list[BoardOut])
def list_boards(limit: int | None = Query(default=None), offset: int | None = Query(default=None)):
    return svc.list_boards(db(), limit, offset)


@router.get("/boards/{game_id}", response_model=BoardOut)
def get_board(game_id: str):
    """US-29: every game has a dedicated forum page."""
    return svc.get_board(db(), game_id)


# --- US-30 / US-33: posts and search -------------------------------------------

@router.get("/boards/{game_id}/posts", response_model=PostPageOut)
def list_posts(
    game_id: str,
    q: str | None = Query(default=None, description="US-33: full-text search"),
    limit: int | None = Query(default=None),
    offset: int | None = Query(default=None),
    user: CurrentUser | None = Depends(optional_user),
):
    """US-30 browse and US-33 search, both scoped to this game's forum."""
    return svc.list_posts(db(), game_id, q=q, limit=limit, offset=offset,
                          viewer_id=_viewer_id(user))


@router.post("/boards/{game_id}/posts", response_model=PostOut, status_code=201)
def create_post(
    game_id: str,
    body: CreatePostIn,
    user: CurrentUser = Depends(get_current_user),
):
    """US-30: posts may carry images, video or other media (URLs from Media)."""
    return svc.create_post(
        db(), _actor(user), user.username, game_id, body.title, body.body, body.mediaUrls
    )


@router.get("/posts/{post_id}", response_model=PostDetailOut)
def get_post(post_id: str, user: CurrentUser | None = Depends(optional_user)):
    return svc.get_post(db(), post_id, viewer_id=_viewer_id(user))


@router.put("/posts/{post_id}", response_model=PostOut)
def update_post(
    post_id: str, body: UpdatePostIn, user: CurrentUser = Depends(get_current_user)
):
    return svc.update_post(db(), _actor(user), post_id, body.title, body.body)


@router.delete("/posts/{post_id}", status_code=204)
def delete_post(post_id: str, user: CurrentUser = Depends(get_current_user)):
    svc.delete_post(db(), _actor(user), post_id)
    return Response(status_code=204)


# --- US-31: comments -----------------------------------------------------------

@router.get("/posts/{post_id}/comments", response_model=CommentPageOut)
def list_comments(
    post_id: str,
    limit: int | None = Query(default=None),
    offset: int | None = Query(default=None),
):
    return svc.list_comments(db(), post_id, limit, offset)


@router.post("/posts/{post_id}/comments", response_model=CommentOut, status_code=201)
def add_comment(
    post_id: str, body: CreateCommentIn, user: CurrentUser = Depends(get_current_user)
):
    """US-31: comments drive discussion, and feed the post score used by US-07."""
    return svc.add_comment(db(), _actor(user), user.username, post_id, body.body)


# --- US-32: emoji feedback -----------------------------------------------------

@router.post("/posts/{post_id}/reactions", response_model=PostOut)
def react(post_id: str, body: ReactionIn, user: CurrentUser = Depends(get_current_user)):
    """US-32. One reaction per user: reacting again replaces the previous emoji."""
    return svc.react(db(), _actor(user), post_id, body.emoji)


@router.delete("/posts/{post_id}/reactions", response_model=PostOut)
def unreact(post_id: str, user: CurrentUser = Depends(get_current_user)):
    return svc.unreact(db(), _actor(user), post_id)
