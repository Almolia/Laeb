"""HTTP adapter for the Achievements service.

Read-only: achievements are unlocked exclusively by consuming domain events.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from shared_kernel.auth import CurrentUser, get_current_user
from shared_kernel.db import get_session

from app.application import service as svc

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/achievements", tags=["achievements"])


@router.get("/definitions")
def list_definitions():
    """The full badge catalogue. Public so a client can render locked badges."""
    return svc.definitions()


@router.get("/leaderboard")
def leaderboard(limit: int = Query(default=10), db: Session = Depends(get_session)):
    return svc.leaderboard(db, limit)


@router.get("/me")
def my_achievements(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_session),
):
    return svc.get_user_achievements(db, user.user_id)


@router.get("/{user_id}")
def user_achievements(user_id: str, db: Session = Depends(get_session)):
    """Public: badges are a profile decoration, meant to be seen by others."""
    return svc.get_user_achievements(db, user_id)
