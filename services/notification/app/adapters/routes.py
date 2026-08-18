"""HTTP adapter for the Notification service.

Read-only from the outside: notifications are created exclusively by consuming domain
events. There is deliberately no POST that creates one.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from shared_kernel.auth import CurrentUser, get_current_user

from app.application import service as svc
from app.infrastructure.mongo import db

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/notification", tags=["notification"])


class NotificationOut(BaseModel):
    notificationId: str
    type: str
    title: str
    body: str
    data: dict = Field(default_factory=dict)
    read: bool = False
    createdAt: str | None = None


class NotificationPageOut(BaseModel):
    items: list[NotificationOut] = Field(default_factory=list)
    total: int = 0
    unread: int = 0
    limit: int = 50
    offset: int = 0


@router.get("/notifications/me", response_model=NotificationPageOut)
def list_mine(
    unreadOnly: bool = Query(default=False),
    limit: int = Query(default=50),
    offset: int = Query(default=0),
    user: CurrentUser = Depends(get_current_user),
):
    return svc.list_for_user(db(), user.user_id, unreadOnly, limit, offset)


@router.post("/notifications/{notification_id}/read")
def mark_read(notification_id: str, user: CurrentUser = Depends(get_current_user)):
    """Ownership is enforced in the query filter, so one user can never mark
    another user's notification as read (or discover that it exists)."""
    return svc.mark_read(db(), user.user_id, notification_id)


@router.post("/notifications/read-all")
def mark_all_read(user: CurrentUser = Depends(get_current_user)):
    return svc.mark_all_read(db(), user.user_id)
