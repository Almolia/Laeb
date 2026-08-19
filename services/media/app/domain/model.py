"""Media domain layer.

Pure Python: no FastAPI, no MinIO, no I/O. Decides what may be uploaded and under what
object key, so those rules are testable without object storage running.

The service never handles file bytes. It issues a short-lived presigned URL and the
client uploads straight to object storage, which keeps large binaries off the
application tier entirely (Phase 1 Report section 5.1).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

# Deliberately an allow-list, not a block-list: anything unrecognised is refused.
ALLOWED_CONTENT_TYPES: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "application/pdf": ".pdf",
    "application/zip": ".zip",          # game builds submitted by developers
    "application/octet-stream": ".bin",
}

FILENAME_MAX_LENGTH = 255
UPLOAD_URL_TTL_MINUTES = 15
DOWNLOAD_URL_TTL_MINUTES = 60

# Object keys are always "<userId>/<uuid><ext>" -- see build_object_key.
_OBJECT_KEY_RE = re.compile(r"^[0-9a-fA-F-]{36}/[0-9a-f]{32}\.[a-z0-9]{1,8}$")
_EXTENSION_RE = re.compile(r"\.([A-Za-z0-9]{1,8})$")


class DomainError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class UploadTarget:
    object_key: str
    content_type: str


def validate_content_type(raw: str | None) -> str:
    candidate = (raw or "").strip().lower()
    # "image/png; charset=binary" -> "image/png"
    candidate = candidate.split(";")[0].strip()
    if not candidate:
        raise DomainError("CONTENT_TYPE_REQUIRED", "A contentType is required")
    if candidate not in ALLOWED_CONTENT_TYPES:
        raise DomainError(
            "CONTENT_TYPE_NOT_ALLOWED",
            f"'{candidate}' is not an accepted media type. Allowed: "
            + ", ".join(sorted(ALLOWED_CONTENT_TYPES)),
        )
    return candidate


def extension_for(filename: str | None, content_type: str) -> str:
    """Trust the declared content type over the filename.

    A filename is attacker-controlled and its extension is only a hint; the content
    type is what we validated. The filename extension is used solely to preserve a
    sensible suffix when it agrees with the content type.
    """
    default = ALLOWED_CONTENT_TYPES[content_type]
    match = _EXTENSION_RE.search((filename or "").strip())
    if not match:
        return default
    candidate = "." + match.group(1).lower()
    return candidate if candidate == default else default


def validate_filename(raw: str | None) -> str:
    """The original name is metadata only; it never becomes part of the object key.

    Rejecting path separators and traversal here is belt-and-braces -- build_object_key
    discards the name entirely -- but it stops a hostile name from ever being echoed
    back or logged as if it were safe.
    """
    candidate = (raw or "").strip()
    if not candidate:
        raise DomainError("FILENAME_REQUIRED", "A filename is required")
    if len(candidate) > FILENAME_MAX_LENGTH:
        raise DomainError("FILENAME_TOO_LONG", "Filename is too long")
    if "/" in candidate or "\\" in candidate or ".." in candidate or "\x00" in candidate:
        raise DomainError("FILENAME_INVALID", "Filename contains illegal characters")
    return candidate


def build_object_key(user_id: str, filename: str | None, content_type: str) -> str:
    """`<userId>/<random>.<ext>`.

    The uploader's id prefixes the key so ownership is derivable from the key alone --
    no database lookup is needed to authorise a delete. The random component means a
    user cannot overwrite their own or anyone else's existing object by re-uploading
    the same filename.
    """
    if not user_id:
        raise DomainError("USER_REQUIRED", "An authenticated user is required")
    validate_filename(filename)
    ext = extension_for(filename, content_type)
    return f"{user_id}/{uuid.uuid4().hex}{ext}"


def owner_of(object_key: str) -> str:
    if "/" not in object_key:
        raise DomainError("OBJECT_KEY_INVALID", "Malformed object key", 400)
    return object_key.split("/", 1)[0]


def validate_object_key(raw: str | None) -> str:
    """Guards the read/delete paths against traversal and probing."""
    candidate = (raw or "").strip()
    if not candidate:
        raise DomainError("OBJECT_KEY_REQUIRED", "An object key is required")
    if ".." in candidate or candidate.startswith("/") or "\x00" in candidate:
        raise DomainError("OBJECT_KEY_INVALID", "Malformed object key")
    if not _OBJECT_KEY_RE.match(candidate):
        raise DomainError("OBJECT_KEY_INVALID", "Malformed object key")
    return candidate


def assert_can_delete(actor_id: str, actor_roles: tuple[str, ...], object_key: str) -> None:
    if actor_id != owner_of(object_key) and "ADMIN" not in actor_roles:
        raise DomainError("NOT_OBJECT_OWNER", "Only the uploader can delete this", 403)


def scan_for_malware(object_key: str) -> None:
    """Virus-scanning hook from the Phase 1 service catalogue.

    DESIGNED, NOT IMPLEMENTED. Wiring a real scanner (ClamAV sidecar, or an
    object-storage notification triggering an async scan) is out of scope for Phase 2.
    The seam is kept explicit so the omission is visible in the code rather than
    silently missing, and so the async scan can be added without touching callers.
    """
    return None
