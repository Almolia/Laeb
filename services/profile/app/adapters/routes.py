"""HTTP adapter for the Profile service.

Route prefix is /api/v1/profile so Traefik's PathPrefix rule routes here unchanged.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from shared_kernel.auth import CurrentUser, get_current_user
from shared_kernel.db import get_session

from app.adapters.schemas import (
    BulkPresenceIn,
    HeartbeatOut,
    PresenceOut,
    ProfileOut,
    UpdateProfileIn,
)
from app.application import service as svc

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/profile", tags=["profile"])


# --- profile (US-05 .. US-08) --------------------------------------------------

@router.get("/profiles/me", response_model=ProfileOut)
def get_my_profile(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_session),
):
    """Reads (and lazily creates) the caller's own profile."""
    svc.get_or_create_profile(db, user.user_id, user.username)
    db.commit()
    return svc.get_profile(db, user.user_id)


@router.put("/profiles/me", response_model=ProfileOut)
def update_my_profile(
    body: UpdateProfileIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_session),
):
    """US-05: every user has a name and a picture."""
    svc.update_profile(
        db,
        user_id=user.user_id,
        username=user.username,
        display_name=body.displayName,
        avatar_url=body.avatarUrl,
        bio=body.bio,
    )
    db.commit()
    return svc.get_profile(db, user.user_id)


@router.get("/profiles/{user_id}", response_model=ProfileOut)
def get_profile(user_id: str, db: Session = Depends(get_session)):
    """US-05..US-08. Public: "as any user, I want to see another user's profile".

    Served entirely from this service's own database plus one Redis lookup.
    """
    return svc.get_profile(db, user_id)


# --- presence (US-08) ----------------------------------------------------------

@router.post("/presence/heartbeat", response_model=HeartbeatOut)
def heartbeat(user: CurrentUser = Depends(get_current_user)):
    """Client calls this every ~30s while the user is in the platform."""
    return svc.record_heartbeat(user.user_id)


@router.get("/presence/{user_id}", response_model=PresenceOut)
def get_presence(user_id: str):
    return svc.get_presence(user_id)


@router.post("/internal/presence/bulk")
def bulk_presence(body: BulkPresenceIn):
    """One round trip for a page of users (forum thread, leaderboard, ...)."""
    return svc.get_bulk_presence(body.userIds)
