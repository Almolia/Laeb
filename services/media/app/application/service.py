"""Media use cases.

The service issues short-lived presigned URLs and never touches file bytes: the client
PUTs directly to object storage and later GETs directly from it. Heavy binaries
therefore never pass through the application tier (Phase 1 Report section 5.1).
"""

from __future__ import annotations

import logging

from app.domain.model import (
    DOWNLOAD_URL_TTL_MINUTES,
    UPLOAD_URL_TTL_MINUTES,
    DomainError,
    assert_can_delete,
    build_object_key,
    scan_for_malware,
    validate_content_type,
    validate_object_key,
)
from app.infrastructure import storage

log = logging.getLogger(__name__)


def create_upload_url(user_id: str, filename: str | None, content_type: str | None) -> dict:
    """Hand the client a one-shot URL to PUT its bytes to."""
    validated_type = validate_content_type(content_type)
    object_key = build_object_key(user_id, filename, validated_type)

    upload_url = storage.presign_put(object_key, UPLOAD_URL_TTL_MINUTES)

    # Designed-but-not-implemented seam; see domain.scan_for_malware.
    scan_for_malware(object_key)

    log.info("issued upload url user=%s key=%s type=%s", user_id, object_key, validated_type)
    return {
        "objectKey": object_key,
        "uploadUrl": upload_url,
        "contentType": validated_type,
        # Stable, shareable link. Resolves through this service, which redirects to a
        # freshly signed GET -- so a URL stored in a forum post never expires, even
        # though every underlying signature does.
        "publicUrl": f"/api/v1/media/objects/{object_key}",
        "expiresInSeconds": UPLOAD_URL_TTL_MINUTES * 60,
    }


def create_download_url(object_key: str) -> str:
    key = validate_object_key(object_key)
    if not storage.exists(key):
        raise DomainError("OBJECT_NOT_FOUND", "No such object", 404)
    return storage.presign_get(key, DOWNLOAD_URL_TTL_MINUTES)


def delete_object(actor_id: str, actor_roles: tuple[str, ...], object_key: str) -> None:
    key = validate_object_key(object_key)
    assert_can_delete(actor_id, actor_roles, key)
    if not storage.exists(key):
        raise DomainError("OBJECT_NOT_FOUND", "No such object", 404)
    storage.remove(key)
    log.info("deleted object key=%s by=%s", key, actor_id)
