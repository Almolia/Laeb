"""HTTP adapter for the Media service."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from shared_kernel.auth import CurrentUser, get_current_user

from app.application import service as svc

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/media", tags=["media"])


class UploadUrlIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    contentType: str = Field(min_length=1, max_length=100)


class UploadUrlOut(BaseModel):
    objectKey: str
    uploadUrl: str
    publicUrl: str
    contentType: str
    expiresInSeconds: int


@router.post("/upload-url", response_model=UploadUrlOut, status_code=201)
def create_upload_url(body: UploadUrlIn, user: CurrentUser = Depends(get_current_user)):
    """Step 1 of an upload: get a short-lived URL, then PUT the bytes straight to
    object storage. The file never passes through this service."""
    return svc.create_upload_url(user.user_id, body.filename, body.contentType)


@router.get("/objects/{object_key:path}")
def get_object(object_key: str):
    """Stable public link. Redirects to a freshly signed GET, so a URL embedded in a
    forum post keeps working long after any individual signature has expired."""
    return RedirectResponse(url=svc.create_download_url(object_key), status_code=307)


@router.delete("/objects/{object_key:path}", status_code=204)
def delete_object(object_key: str, user: CurrentUser = Depends(get_current_user)):
    svc.delete_object(user.user_id, tuple(user.roles), object_key)
    return Response(status_code=204)
