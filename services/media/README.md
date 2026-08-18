# media service

**Owner (Wave):** B3
**Status:** ✅ implemented (Phase 3 of B3)

## Purpose

A presigned-URL gateway to object storage (MinIO). Used by Forum posts, game assets
and profile avatars.

**File bytes never pass through this service.** The client asks for a short-lived URL,
PUTs the bytes straight to object storage, and later reads them back through a stable
link. Heavy binaries therefore never load the application tier (Phase 1 Report §5.1).

## Endpoints

Base: `http://localhost:8000/api/v1/media` (gateway) or `:8010` directly.

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/upload-url` | any | `{filename, contentType}` → presigned PUT URL |
| GET | `/objects/{objectKey}` | public | 307 redirect to a freshly signed GET |
| DELETE | `/objects/{objectKey}` | uploader / ADMIN | Remove the object |
| GET | `/health`, `/ping` | public | smoke checks |

### The upload handshake

```bash
# 1. ask for a URL
curl -X POST localhost:8010/api/v1/media/upload-url \
  -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"filename":"screenshot.png","contentType":"image/png"}'
# -> {"objectKey":"<userId>/<random>.png","uploadUrl":"http://localhost:9000/...","publicUrl":"/api/v1/media/objects/<key>",...}

# 2. PUT the bytes directly to MinIO (not through us)
curl -X PUT "$UPLOAD_URL" --data-binary @screenshot.png -H 'Content-Type: image/png'

# 3. store publicUrl in the forum post / game / profile
```

## Storage

MinIO bucket `media` (created on startup). Object keys are `<userId>/<random><ext>`.

## Events

None in either direction. This service is synchronous only.

## Decisions I made

1. **Two MinIO clients, on purpose.** An S3 v4 presigned URL signs the `Host` header. A
   URL signed for the in-network `minio:9000` is rejected the moment a browser on the
   host calls `localhost:9000`, and rewriting the host afterwards invalidates the
   signature. So the *admin* client uses `MINIO_ENDPOINT` (bucket ops, deletes) and a
   separate *public* client uses `MINIO_PUBLIC_ENDPOINT` purely to sign URLs. Change
   `MINIO_PUBLIC_ENDPOINT` when deploying anywhere real.

2. **The region is pinned (`MINIO_REGION`, default `us-east-1`).** Without it the SDK
   performs a live `GET <endpoint>/<bucket>?location=` before signing — and for the
   public client that endpoint resolves to the container itself, so every upload
   request failed with connection refused. Pinning it keeps signing a pure local
   computation, which is what it should be.

3. **`publicUrl` points at this service, not at MinIO.** Signatures expire; a URL
   pasted into a forum post should not. `/objects/{key}` redirects to a freshly signed
   GET on every request, so stored links keep working indefinitely.

4. **The extension comes from the validated content type, never the filename.** A file
   called `payload.php` declared as `image/png` is stored as `.png`. The original
   filename never appears in the object key at all.

5. **Allow-list, not block-list.** `image/svg+xml` is deliberately excluded — SVG can
   carry script.

6. **Ownership is derivable from the key.** Because keys are `<userId>/...`, a delete
   can be authorised without a database lookup — this service has no database.

7. **Virus scanning is a documented stub.** `domain.scan_for_malware` is an explicit
   seam, listed in the Phase 1 catalogue but not implemented in Phase 2. It is left
   visible in code rather than silently missing.

## Tests

```bash
cd services/media && pytest tests -q      # 28 domain tests, no Docker
docker compose exec media pytest -q

docker compose up -d minio media
python scripts/verify_b3.py               # includes a real byte round-trip
```

**Verified live:** 28/28 unit tests, and 11 integration checks — presigned upload,
direct-to-MinIO PUT, redirect round-trip with byte-for-byte comparison, content-type
rejection, and owner-only deletion.

## Known gaps

- Virus scanning and thumbnail generation are designed, not implemented; `media-worker`
  is idle by design and is where both belong.
- No object-size limit is enforced. MinIO accepts whatever the presigned PUT carries;
  a production deployment would set a bucket quota or use POST policies with a
  content-length range.
