"""MinIO / S3 adapter.

Two clients, deliberately:

  * the ADMIN client talks to the in-network endpoint (`minio:9000`) and is used for
    bucket creation and deletes -- server-to-server calls that never leave the compose
    network;
  * the PUBLIC client is configured with the endpoint a *browser* will use
    (`localhost:9000` by default) and is used only to sign URLs.

Why they cannot be the same client: an S3 v4 presigned URL signs the Host header. A
URL signed for `minio:9000` is rejected the moment a browser on the host requests it
against `localhost:9000`, and rewriting the host afterwards invalidates the signature.
Signing with the public endpoint from the start is the only version that works from
both sides. `MINIO_PUBLIC_ENDPOINT` is what you change when deploying somewhere real.
"""

from __future__ import annotations

import logging
import os
from datetime import timedelta

from minio import Minio
from minio.error import S3Error

log = logging.getLogger(__name__)

_admin: Minio | None = None
_public: Minio | None = None


def bucket() -> str:
    return os.getenv("MINIO_BUCKET", "media")


def _secure() -> bool:
    return os.getenv("MINIO_SECURE", "false").lower() == "true"


def _region() -> str:
    """Set explicitly and deliberately.

    Without a region the MinIO SDK performs a live GET <endpoint>/<bucket>?location=
    before signing anything. For the PUBLIC client that endpoint is `localhost:9000`,
    which resolves to the *container itself* -- so presigning would fail with
    connection refused. Pinning the region keeps signing a pure local computation,
    which is what it should be anyway.
    """
    return os.getenv("MINIO_REGION", "us-east-1")


def _credentials() -> tuple[str, str]:
    return (
        os.getenv("MINIO_ACCESS_KEY", "minioadmin"),
        os.getenv("MINIO_SECRET_KEY", "minioadmin"),
    )


def admin_client() -> Minio:
    """In-network client for bucket administration and deletes."""
    global _admin
    if _admin is None:
        access, secret = _credentials()
        _admin = Minio(
            os.getenv("MINIO_ENDPOINT", "minio:9000"),
            access_key=access,
            secret_key=secret,
            secure=_secure(),
            region=_region(),
        )
    return _admin


def public_client() -> Minio:
    """Client used ONLY to sign URLs that a browser outside the network will call."""
    global _public
    if _public is None:
        access, secret = _credentials()
        _public = Minio(
            os.getenv("MINIO_PUBLIC_ENDPOINT", "localhost:9000"),
            access_key=access,
            secret_key=secret,
            secure=_secure(),
            region=_region(),
        )
    return _public


def ensure_bucket() -> None:
    client = admin_client()
    name = bucket()
    if not client.bucket_exists(name):
        client.make_bucket(name, location=_region())
        log.info("created object storage bucket=%s", name)
    else:
        log.info("object storage bucket ready bucket=%s", name)


def presign_put(object_key: str, ttl_minutes: int) -> str:
    return public_client().presigned_put_object(
        bucket(), object_key, expires=timedelta(minutes=ttl_minutes)
    )


def presign_get(object_key: str, ttl_minutes: int) -> str:
    return public_client().presigned_get_object(
        bucket(), object_key, expires=timedelta(minutes=ttl_minutes)
    )


def exists(object_key: str) -> bool:
    try:
        admin_client().stat_object(bucket(), object_key)
        return True
    except S3Error as exc:
        if exc.code in ("NoSuchKey", "NoSuchObject", "NotFound"):
            return False
        raise


def remove(object_key: str) -> None:
    admin_client().remove_object(bucket(), object_key)


def ping() -> None:
    """Readiness probe hook. Raises when object storage is unreachable."""
    admin_client().bucket_exists(bucket())
