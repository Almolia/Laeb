# A1 — Platform & Foundation Lead

**Wave A · Days 1–2 · Branch `feat/a1-platform`**

> You are the most important person in the first two days. Nobody else can start until you push the service template, and Wave B cannot start at all unless you leave behind a repository that runs and a handoff document that explains it. Optimise for **unblocking others**, not for elegance.

---

## 0. What "done" means for you

By 19:00 on Day 2:

- [ ] `git clone && cp .env.example .env && make up` brings up 12 healthy containers on a machine that has never seen this project
- [ ] `curl http://localhost:8000/api/v1/identity/health` returns 200 through the gateway
- [ ] All 11 services exist — 3 real (A2/A3's), 8 as healthy stubs with a README listing exactly what the Wave B owner must build
- [ ] `docs/contracts.md` is complete and frozen
- [ ] `docs/HANDOFF.md` lets a stranger start work in 20 minutes
- [ ] Prometheus is scraping every service; Grafana has one dashboard

**If you fall behind, cut in this order:** GitHub Actions CI → Grafana dashboards (keep `/metrics`) → mock-psp (tell A3 to inline it) → Prometheus.
**Never cut:** service template, shared kernel, docker-compose, Traefik routing, `contracts.md`, `HANDOFF.md`.

---

## 1. Day 1, 09:00–09:30 — Repository skeleton

```bash
cd "/Users/ali/Documents/Lessons/Micro Service/Project/Laeb"
git checkout -b feat/a1-platform

mkdir -p libs/shared_kernel/shared_kernel services gateway/traefik infra/postgres infra/grafana \
         mock-psp scripts docs/adr
```

Create `.gitignore`:

```gitignore
__pycache__/
*.py[cod]
.venv/
venv/
.env
.pytest_cache/
.DS_Store
data/
*.egg-info/
```

Create `.env.example` (this is the file every teammate copies to `.env`):

```dotenv
ENV=dev
LOG_LEVEL=INFO

JWT_SECRET=dev-secret-change-me-in-production
JWT_ALG=HS256
JWT_EXPIRE_MINUTES=60

POSTGRES_HOST=postgres
POSTGRES_PORT=5432
POSTGRES_SUPER_USER=postgres
POSTGRES_SUPER_PASSWORD=postgres
SERVICE_DB_PASSWORD=servicepass

MONGO_URL=mongodb://mongo:27017
REDIS_URL=redis://redis:6379

RABBITMQ_URL=amqp://guest:guest@rabbitmq:5672/
EVENT_EXCHANGE=platform.events

MINIO_ENDPOINT=minio:9000
MINIO_ACCESS_KEY=minioadmin
MINIO_SECRET_KEY=minioadmin
MINIO_BUCKET=media

PLATFORM_ACCOUNT_ID=00000000-0000-0000-0000-000000000001
ADMIN_USERNAME=admin
ADMIN_PASSWORD=admin123
```

Commit: `chore: repository skeleton and environment template`.

---

## 2. Day 1, 09:30–12:00 — 🔴 THE CRITICAL BLOCK

**A2 and A3 cannot start until this is pushed. Target: 12:00. Do not do anything else first. Do not gold-plate.**

### 2.1 `libs/shared_kernel/pyproject.toml`

```toml
[project]
name = "shared-kernel"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
  "fastapi==0.115.0",
  "uvicorn[standard]==0.30.6",
  "pydantic==2.9.2",
  "pydantic-settings==2.5.2",
  "pyjwt==2.9.0",
  "passlib[bcrypt]==1.7.4",
  "sqlalchemy==2.0.35",
  "psycopg[binary]==3.2.2",
  "alembic==1.13.3",
  "pika==1.3.2",
  "redis==5.1.1",
  "pymongo==4.9.1",
  "httpx==0.27.2",
  "tenacity==9.0.0",
  "prometheus-fastapi-instrumentator==7.0.0",
  "apscheduler==3.10.4",
  "minio==7.2.9",
  "python-multipart==0.0.12",
]

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"
```

> One dependency list for the whole project. Every service inherits it. This is deliberate — it makes Docker layer caching work across all 11 images and removes 11 separate dependency decisions.

### 2.2 `libs/shared_kernel/shared_kernel/config.py`

```python
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "unknown"
    env: str = "dev"
    log_level: str = "INFO"

    jwt_secret: str = "dev-secret-change-me-in-production"
    jwt_alg: str = "HS256"
    jwt_expire_minutes: int = 60

    database_url: str | None = None
    mongo_url: str | None = None
    mongo_db: str | None = None
    redis_url: str | None = None

    rabbitmq_url: str = "amqp://guest:guest@rabbitmq:5672/"
    event_exchange: str = "platform.events"

    platform_account_id: str = "00000000-0000-0000-0000-000000000001"


settings = Settings()
```

### 2.3 `libs/shared_kernel/shared_kernel/logging.py`

```python
import json
import logging
import sys
from contextvars import ContextVar

correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "service": getattr(record, "service", "-"),
            "correlationId": correlation_id.get(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(service_name: str, level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)
    old_factory = logging.getLogRecordFactory()

    def factory(*args, **kwargs):
        record = old_factory(*args, **kwargs)
        record.service = service_name
        return record

    logging.setLogRecordFactory(factory)
```

### 2.4 `libs/shared_kernel/shared_kernel/errors.py`

```python
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .logging import correlation_id


class AppError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400):
        self.code = code
        self.message = message
        self.status_code = status_code


def _envelope(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message,
                      "correlationId": correlation_id.get()}}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        return JSONResponse(exc.status_code, _envelope(exc.code, exc.message))

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        return JSONResponse(422, _envelope("VALIDATION_ERROR", str(exc.errors())))

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        return JSONResponse(500, _envelope("INTERNAL_ERROR", "Internal server error"))
```

### 2.5 `libs/shared_kernel/shared_kernel/auth.py`

```python
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Request
from pydantic import BaseModel

from .config import settings
from .errors import AppError

ROLE_BASE_USER = "BASE_USER"
ROLE_DEVELOPER = "DEVELOPER"
ROLE_SUPPORT = "SUPPORT"
ROLE_ADMIN = "ADMIN"
ALL_ROLES = [ROLE_BASE_USER, ROLE_DEVELOPER, ROLE_SUPPORT, ROLE_ADMIN]


class CurrentUser(BaseModel):
    user_id: str
    username: str
    roles: list[str]

    def has(self, *roles: str) -> bool:
        return ROLE_ADMIN in self.roles or any(r in self.roles for r in roles)


def issue_token(user_id: str, username: str, roles: list[str]) -> tuple[str, int]:
    """Only the Identity service calls this."""
    expires = settings.jwt_expire_minutes * 60
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "username": username,
        "roles": roles,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_alg), expires


def _decode(token: str) -> CurrentUser:
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_alg])
    except jwt.ExpiredSignatureError:
        raise AppError("TOKEN_EXPIRED", "Access token has expired", 401)
    except jwt.PyJWTError:
        raise AppError("INVALID_TOKEN", "Access token is invalid", 401)
    return CurrentUser(user_id=claims["sub"], username=claims["username"],
                       roles=claims.get("roles", []))


def get_current_user(request: Request) -> CurrentUser:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        raise AppError("UNAUTHENTICATED", "Missing bearer token", 401)
    return _decode(header[7:])


def optional_user(request: Request) -> CurrentUser | None:
    try:
        return get_current_user(request)
    except AppError:
        return None


def requires_role(*roles: str):
    """Usage:  @router.post(..., dependencies=[Depends(requires_role(ROLE_SUPPORT))])"""
    def dependency(request: Request) -> CurrentUser:
        user = get_current_user(request)
        if not user.has(*roles):
            raise AppError("FORBIDDEN", f"Requires one of: {', '.join(roles)}", 403)
        return user
    return dependency
```

### 2.6 `libs/shared_kernel/shared_kernel/health.py`

```python
from fastapi import APIRouter

router = APIRouter(tags=["ops"])
_readiness_checks: list = []


def register_readiness_check(fn) -> None:
    _readiness_checks.append(fn)


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/ready")
def ready():
    failures = []
    for fn in _readiness_checks:
        try:
            fn()
        except Exception as exc:
            failures.append(f"{fn.__name__}: {exc}")
    if failures:
        return {"status": "degraded", "failures": failures}
    return {"status": "ready"}
```

### 2.7 `libs/shared_kernel/shared_kernel/app.py`

```python
import uuid

from fastapi import FastAPI, Request
from prometheus_fastapi_instrumentator import Instrumentator

from . import health
from .config import settings
from .errors import register_error_handlers
from .logging import correlation_id, setup_logging

CORRELATION_HEADER = "X-Correlation-Id"


def create_app(service_name: str, version: str = "1.0.0") -> FastAPI:
    settings.service_name = service_name
    setup_logging(service_name, settings.log_level)

    app = FastAPI(title=f"{service_name} service", version=version,
                  docs_url="/docs", openapi_url="/openapi.json")

    @app.middleware("http")
    async def _correlation(request: Request, call_next):
        cid = request.headers.get(CORRELATION_HEADER) or str(uuid.uuid4())
        correlation_id.set(cid)
        response = await call_next(request)
        response.headers[CORRELATION_HEADER] = cid
        return response

    register_error_handlers(app)
    app.include_router(health.router)
    Instrumentator().instrument(app).expose(app, endpoint="/metrics")
    return app
```

### 2.8 `libs/shared_kernel/shared_kernel/db.py`

```python
from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal = None


def engine():
    global _engine
    if _engine is None:
        if not settings.database_url:
            raise RuntimeError("DATABASE_URL is not set for this service")
        _engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)
    return _engine


def session_factory():
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=engine(), expire_on_commit=False, future=True)
    return _SessionLocal


def get_session() -> Iterator[Session]:
    """FastAPI dependency."""
    db = session_factory()()
    try:
        yield db
    finally:
        db.close()
```

> **Sync SQLAlchemy on purpose.** FastAPI runs `def` endpoints in a threadpool, which is more than enough here. Async SQLAlchemy sessions are a well-known source of greenlet and lazy-loading bugs. Do not switch.

### 2.9 The service template — `services/_template/`

`services/_template/app/main.py`:

```python
from fastapi import APIRouter

from shared_kernel.app import create_app

app = create_app("_template")
router = APIRouter(prefix="/api/v1/_template")


@router.get("/ping")
def ping():
    return {"pong": True}


app.include_router(router)
```

`services/_template/app/worker.py`:

```python
"""Background process: RabbitMQ consumers + outbox publisher + schedulers."""
import logging
import time

from shared_kernel.config import settings
from shared_kernel.logging import setup_logging

setup_logging("_template-worker", settings.log_level)
log = logging.getLogger(__name__)

if __name__ == "__main__":
    log.info("worker started")
    while True:
        time.sleep(5)
```

`services/_template/Dockerfile` — **note the paths: this builds from the repo root**:

```dockerfile
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# Shared deps first so all 11 images share these layers
COPY libs/shared_kernel /libs/shared_kernel
RUN pip install --no-cache-dir -e /libs/shared_kernel

COPY services/_template/app /app/app
COPY services/_template/migrations /app/migrations
COPY services/_template/alembic.ini /app/alembic.ini

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

> 🔴 **The single most common Day-1 failure in this repo.** The build context is the **repository root**, not the service folder, because every image needs `libs/`. In `docker-compose.yml` that means:
> ```yaml
> build:
>   context: .
>   dockerfile: services/wallet/Dockerfile
> ```
> If you get `ERROR: failed to compute cache key: "/libs/shared_kernel" not found`, this is why.

### 2.10 Verify, push, announce

```bash
docker build -f services/_template/Dockerfile -t template-test .
docker run --rm -p 8099:8000 template-test &
curl -s localhost:8099/health          # {"status":"ok"}
curl -s localhost:8099/api/v1/_template/ping
```

```bash
git add -A && git commit -m "feat(platform): shared kernel and service template"
git push -u origin feat/a1-platform
```

**Then message the team: "Template is on `feat/a1-platform`. A2/A3 branch from it and start."** This message is a deliverable.

---

## 3. Day 1, 12:00–14:00 — Infrastructure in Docker Compose

### 3.1 `infra/postgres/init.sql`

One Postgres container, one database + one user per service. No shared schemas, no cross-database access — the database-per-service pattern is satisfied logically (ADR-02).

```sql
-- Runs once, on first container start, as the superuser.
DO $$
DECLARE svc TEXT;
BEGIN
  FOREACH svc IN ARRAY ARRAY['identity','profile','catalog','orders','wallet','trading','festival','achievements']
  LOOP
    EXECUTE format('CREATE USER %I WITH PASSWORD %L', svc || '_user', 'servicepass');
    EXECUTE format('CREATE DATABASE %I OWNER %I', svc, svc || '_user');
  END LOOP;
END $$;
```

> `orders` not `order` — `order` is a reserved SQL keyword and will bite you.

### 3.2 `docker-compose.yml` — infrastructure block

```yaml
name: laeb

x-service-env: &service-env
  ENV: ${ENV}
  LOG_LEVEL: ${LOG_LEVEL}
  JWT_SECRET: ${JWT_SECRET}
  JWT_ALG: ${JWT_ALG}
  JWT_EXPIRE_MINUTES: ${JWT_EXPIRE_MINUTES}
  RABBITMQ_URL: ${RABBITMQ_URL}
  EVENT_EXCHANGE: ${EVENT_EXCHANGE}
  REDIS_URL: ${REDIS_URL}
  MONGO_URL: ${MONGO_URL}
  PLATFORM_ACCOUNT_ID: ${PLATFORM_ACCOUNT_ID}

services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: ${POSTGRES_SUPER_USER}
      POSTGRES_PASSWORD: ${POSTGRES_SUPER_PASSWORD}
    volumes:
      - pgdata:/var/lib/postgresql/data
      - ./infra/postgres/init.sql:/docker-entrypoint-initdb.d/init.sql:ro
    ports: ["5432:5432"]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_SUPER_USER}"]
      interval: 5s
      retries: 10

  mongo:
    image: mongo:7
    volumes: [mongodata:/data/db]
    ports: ["27017:27017"]
    healthcheck:
      test: ["CMD", "mongosh", "--quiet", "--eval", "db.adminCommand('ping')"]
      interval: 5s
      retries: 10

  redis:
    image: redis:7-alpine
    ports: ["6379:6379"]
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      retries: 10

  rabbitmq:
    image: rabbitmq:3.13-management-alpine
    ports: ["5672:5672", "15672:15672"]
    healthcheck:
      test: ["CMD", "rabbitmq-diagnostics", "-q", "ping"]
      interval: 10s
      retries: 10

  minio:
    image: minio/minio:latest
    command: server /data --console-address ":9001"
    environment:
      MINIO_ROOT_USER: ${MINIO_ACCESS_KEY}
      MINIO_ROOT_PASSWORD: ${MINIO_SECRET_KEY}
    volumes: [miniodata:/data]
    ports: ["9000:9000", "9001:9001"]
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:9000/minio/health/live"]
      interval: 5s
      retries: 10

  gateway:
    image: traefik:v3.1
    command:
      - --api.insecure=true
      - --providers.docker=true
      - --providers.docker.exposedbydefault=false
      - --entrypoints.web.address=:80
      - --accesslog=true
    ports: ["8000:80", "8080:8080"]
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro

volumes:
  pgdata:
  mongodata:
  miniodata:
```

Verify: `docker compose up -d postgres mongo redis rabbitmq minio gateway` then `docker compose ps` — all healthy. RabbitMQ UI at http://localhost:15672 (guest/guest), Traefik UI at http://localhost:8080.

---

## 4. Day 1, 14:00–16:00 — Shared kernel, part 2 (messaging)

### 4.1 `shared_kernel/events.py`

```python
import json
import logging
import uuid
from datetime import datetime, timezone

import pika
from pydantic import BaseModel, Field

from .config import settings
from .logging import correlation_id

log = logging.getLogger(__name__)


class EventEnvelope(BaseModel):
    eventId: str = Field(default_factory=lambda: str(uuid.uuid4()))
    eventName: str
    occurredAt: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    correlationId: str = Field(default_factory=lambda: correlation_id.get())
    producer: str = ""
    version: int = 1
    payload: dict


def _connection():
    return pika.BlockingConnection(pika.URLParameters(settings.rabbitmq_url))


def declare_topology(channel) -> None:
    channel.exchange_declare(exchange=settings.event_exchange,
                             exchange_type="topic", durable=True)


def publish(envelope: EventEnvelope) -> None:
    conn = _connection()
    try:
        ch = conn.channel()
        declare_topology(ch)
        ch.basic_publish(
            exchange=settings.event_exchange,
            routing_key=envelope.eventName,
            body=envelope.model_dump_json().encode(),
            properties=pika.BasicProperties(delivery_mode=2, content_type="application/json"),
        )
    finally:
        conn.close()


def consume(queue: str, routing_keys: list[str], handler) -> None:
    """Blocking consumer loop. Call from worker.py. handler(EventEnvelope) -> None.
    Raising from the handler nacks WITHOUT requeue -> message is dropped after logging.
    Idempotency is the handler's job (see inbox.py)."""
    conn = _connection()
    ch = conn.channel()
    declare_topology(ch)
    ch.queue_declare(queue=queue, durable=True)
    for rk in routing_keys:
        ch.queue_bind(queue=queue, exchange=settings.event_exchange, routing_key=rk)
    ch.basic_qos(prefetch_count=10)

    def _on_message(chan, method, _props, body):
        try:
            env = EventEnvelope(**json.loads(body))
            correlation_id.set(env.correlationId)
            handler(env)
            chan.basic_ack(method.delivery_tag)
        except Exception:
            log.exception("event handling failed; dropping message")
            chan.basic_nack(method.delivery_tag, requeue=False)

    ch.basic_consume(queue=queue, on_message_callback=_on_message)
    log.info("consuming queue=%s keys=%s", queue, routing_keys)
    ch.start_consuming()
```

### 4.2 `shared_kernel/outbox.py` — Transactional Outbox (NFR-06)

```python
import logging
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, String, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base, session_factory
from .events import EventEnvelope, publish
from .logging import correlation_id

log = logging.getLogger(__name__)


class OutboxMessage(Base):
    __tablename__ = "outbox"
    id: Mapped[str] = mapped_column(String(36), primary_key=True,
                                    default=lambda: str(uuid.uuid4()))
    event_name: Mapped[str] = mapped_column(String(100))
    payload: Mapped[dict] = mapped_column(JSONB)
    correlation_id: Mapped[str] = mapped_column(String(64), default="-")
    producer: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def enqueue(session: Session, event_name: str, payload: dict, producer: str) -> None:
    """Call INSIDE the same transaction as your state change. Do not commit here."""
    session.add(OutboxMessage(event_name=event_name, payload=payload,
                              producer=producer, correlation_id=correlation_id.get()))


def run_publisher(poll_seconds: float = 1.0) -> None:
    """Runs forever in worker.py."""
    factory = session_factory()
    while True:
        try:
            with factory() as db:
                rows = db.execute(
                    select(OutboxMessage)
                    .where(OutboxMessage.published_at.is_(None))
                    .order_by(OutboxMessage.created_at)
                    .limit(100)
                    .with_for_update(skip_locked=True)
                ).scalars().all()
                for row in rows:
                    publish(EventEnvelope(
                        eventId=row.id, eventName=row.event_name, payload=row.payload,
                        correlationId=row.correlation_id, producer=row.producer,
                    ))
                    row.published_at = datetime.now(timezone.utc)
                db.commit()
                if rows:
                    log.info("published %d outbox messages", len(rows))
        except Exception:
            log.exception("outbox publisher cycle failed")
        time.sleep(poll_seconds)
```

### 4.3 `shared_kernel/inbox.py` — idempotent consumers (NFR-06)

```python
from datetime import datetime, timezone

from sqlalchemy import DateTime, String
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base


class ProcessedEvent(Base):
    __tablename__ = "processed_events"
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


def claim(session: Session, event_id: str) -> bool:
    """True = first time, go handle it. False = already processed, skip.
    Call at the START of your handler, inside the handler's transaction."""
    try:
        session.add(ProcessedEvent(event_id=event_id))
        session.flush()
        return True
    except IntegrityError:
        session.rollback()
        return False
```

### 4.4 `shared_kernel/idempotency.py` — money endpoints (NFR-03)

```python
import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import DateTime, String, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base
from .errors import AppError


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


def _hash(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def replay(session: Session, key: str, body: dict) -> dict | None:
    """Returns the stored response if this key was already used. Raises on key reuse
    with a different body (a real client bug you want to surface loudly)."""
    row = session.get(IdempotencyKey, key)
    if row is None:
        return None
    if row.request_hash != _hash(body):
        raise AppError("IDEMPOTENCY_KEY_REUSED",
                       "This Idempotency-Key was used with a different request body", 409)
    return row.response


def record(session: Session, key: str, body: dict, response: dict) -> None:
    """Call inside the same transaction as the money movement."""
    session.add(IdempotencyKey(key=key, request_hash=_hash(body), response=response))
```

### 4.5 `shared_kernel/money.py` — 🔴 read this, everyone

```python
"""All money in this system is an INTEGER number of minor units (e.g. rial/cents).
There is no float anywhere. Ever."""

DEVELOPER_SHARE_PERCENT = 70
GIFT_MESSAGE_SURCHARGE_PER_MILLE = 2   # 0.2% == 2 per 1000


def split_revenue(amount_minor: int) -> tuple[int, int]:
    """70/30 split that always sums back to exactly amount_minor (no lost units)."""
    developer = amount_minor * DEVELOPER_SHARE_PERCENT // 100
    platform = amount_minor - developer
    return developer, platform


def gift_message_surcharge(price_minor: int) -> int:
    """0.2% of the game price, rounded half up."""
    return (price_minor * GIFT_MESSAGE_SURCHARGE_PER_MILLE + 500) // 1000


def apply_discount(price_minor: int, discount_percent: int) -> int:
    """discount_percent is 0..100; 100 means free."""
    if not 0 <= discount_percent <= 100:
        raise ValueError("discount_percent must be between 0 and 100")
    return price_minor - (price_minor * discount_percent // 100)
```

Commit: `feat(platform): messaging, outbox, inbox, idempotency and money primitives`.

---

## 5. Day 1, 16:00–18:00 — Scaffold all 11 services

Write `scripts/scaffold.sh` and run it, so every service exists and Compose is complete on Day 1:

```bash
#!/usr/bin/env bash
set -euo pipefail
SERVICES="identity profile catalog order wallet review trading forum festival media notification"
for s in $SERVICES; do
  mkdir -p "services/$s/app"/{domain,application,adapters,infrastructure} "services/$s/tests"
  for d in domain application adapters infrastructure; do touch "services/$s/app/$d/__init__.py"; done
  touch "services/$s/app/__init__.py"
  sed "s/_template/$s/g" services/_template/app/main.py   > "services/$s/app/main.py"
  sed "s/_template/$s/g" services/_template/app/worker.py > "services/$s/app/worker.py"
  sed "s/_template/$s/g" services/_template/Dockerfile    > "services/$s/Dockerfile"
done
echo "scaffolded: $SERVICES"
```

Remove the `COPY ... migrations` / `alembic.ini` lines from any Dockerfile whose service has no migrations yet, or create empty placeholders — either way, **every image must build**.

### Compose entry per service (Traefik labels included)

Add all eleven, following this exact shape. Ports: identity 8001, profile 8002, catalog 8003, order 8004, wallet 8005, review 8006, trading 8007, forum 8008, festival 8009, media 8010, notification 8011.

```yaml
  identity:
    build: { context: ., dockerfile: services/identity/Dockerfile }
    environment:
      <<: *service-env
      SERVICE_NAME: identity
      DATABASE_URL: postgresql+psycopg://identity_user:${SERVICE_DB_PASSWORD}@postgres:5432/identity
    ports: ["8001:8000"]
    depends_on:
      postgres: { condition: service_healthy }
      rabbitmq: { condition: service_healthy }
    labels:
      - traefik.enable=true
      - traefik.http.routers.identity.rule=PathPrefix(`/api/v1/identity`)
      - traefik.http.services.identity.loadbalancer.server.port=8000
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/health"]
      interval: 10s
      retries: 5

  identity-worker:
    build: { context: ., dockerfile: services/identity/Dockerfile }
    command: ["python", "-m", "app.worker"]
    environment:
      <<: *service-env
      SERVICE_NAME: identity-worker
      DATABASE_URL: postgresql+psycopg://identity_user:${SERVICE_DB_PASSWORD}@postgres:5432/identity
    depends_on:
      postgres: { condition: service_healthy }
      rabbitmq: { condition: service_healthy }
```

> **One image, two commands.** The `api` container runs uvicorn; the `-worker` container runs consumers, the outbox publisher, and any scheduler. Same code, same build, no duplication. Every service gets both.

Mongo-backed services (`review`, `forum`, `notification`) take `MONGO_DB: review` instead of `DATABASE_URL`. Redis users (`profile`, `trading`) already get `REDIS_URL` from the anchor.

### `Makefile`

```makefile
.PHONY: up down logs ps build rebuild seed demo test fresh
up:      ; docker compose up -d --build
down:    ; docker compose down
fresh:   ; docker compose down -v && docker compose up -d --build
logs:    ; docker compose logs -f $(S)
ps:      ; docker compose ps
seed:    ; docker compose exec identity python -m app.seed || python scripts/seed.py
demo:    ; bash scripts/demo.sh
test:    ; docker compose exec $(S) pytest -q
```

**Gate: `make fresh` must end with every container healthy.** Do not leave Day 1 until it does.

---

## 6. Day 1, 18:00–19:00 — `docs/contracts.md` (freeze it)

This file is law for the rest of the project. Write it completely, then announce it.

### Money
Integer minor units everywhere. Field names end in `Minor` (`priceMinor`, `amountMinor`). No floats. Use `shared_kernel.money`.

### JWT
HS256, `JWT_SECRET` shared via env. Claims: `sub` (userId, UUID string), `username`, `roles` (array from `BASE_USER` / `DEVELOPER` / `SUPPORT` / `ADMIN`), `iat`, `exp`. Issued only by Identity. Validated by Traefik? **No** — validated independently by every service via `shared_kernel.auth`. Defence in depth (NFR-04).

### Headers
| Header | Meaning |
|---|---|
| `Authorization: Bearer <jwt>` | Auth on every protected route |
| `X-Correlation-Id` | Generated by the first service if absent; propagate on every outbound call and into every event |
| `Idempotency-Key` | **Required** on every endpoint that moves money |

### Error envelope
```json
{ "error": { "code": "INSUFFICIENT_FUNDS", "message": "...", "correlationId": "..." } }
```

### Routing
`/api/v1/<service>/...` — Traefik matches the prefix and passes the full path through. Your FastAPI router must therefore declare `prefix="/api/v1/<service>"`.

### Ports
gateway 8000 · traefik-ui 8080 · identity 8001 · profile 8002 · catalog 8003 · order 8004 · wallet 8005 · review 8006 · trading 8007 · forum 8008 · festival 8009 · media 8010 · notification 8011 · mock-psp 8020

### Event catalog
Exchange `platform.events`, type `topic`, durable. Routing key = `eventName`. One durable queue per consuming service, named `q.<service>`.

| eventName | producer | payload | consumed by |
|---|---|---|---|
| `user.registered` | identity | `userId, username, email` | profile |
| `user.role_granted` | identity | `userId, role, grantedBy` | notification |
| `game.published` | catalog | `gameId, developerId, title, priceMinor` | forum, notification |
| `game.price_changed` | catalog | `gameId, priceMinor` | — |
| `order.game_purchased` | order | `orderId, gameId, buyerId, recipientId, developerId, pricePaidMinor, isGift` | profile, review, notification, achievements |
| `order.gift_sent` | order | `orderId, gameId, senderId, recipientId, message` | notification |
| `order.refund_issued` | order | `orderId, gameId, userId, amountMinor` | profile, review, notification |
| `trade.matched` | trading | `tradeId, itemId, buyerId, sellerId, priceMinor, quantity` | wallet |
| `trade.payment_settled` | wallet | `tradeId, ok, reason` | trading |
| `trade.settled` | trading | `tradeId, itemId, buyerId, sellerId, priceMinor, quantity` | notification, achievements |
| `item.granted` | trading | `itemId, gameId, userId, quantity` | notification |
| `forum.post_stats_changed` | forum | `postId, authorId, gameId, title, reactionCount, commentCount` | profile, achievements |
| `festival.started` | festival | `festivalId, entries:[{gameId, discountPercent}], startsAt, endsAt` | catalog, notification |
| `festival.ended` | festival | `festivalId` | catalog |
| `wallet.topped_up` | wallet | `userId, amountMinor, source` | notification |

### Envelope
```json
{ "eventId": "uuid", "eventName": "order.game_purchased", "occurredAt": "ISO8601",
  "correlationId": "uuid", "producer": "order", "version": 1, "payload": { } }
```

Commit and **announce that contracts are frozen**.

---

## 7. Day 2, 09:00–11:00 — Gateway routing verified end to end

For every one of the 11 services:

```bash
curl -s http://localhost:8000/api/v1/identity/health
curl -s http://localhost:8000/api/v1/catalog/health
# ... all eleven
```

Write this as `scripts/smoke.sh` that loops the list and exits non-zero on any failure. Wave B will use it every morning.

Add rate limiting on the gateway (NFR-04) as a Traefik middleware:

```yaml
      - traefik.http.middlewares.ratelimit.ratelimit.average=100
      - traefik.http.middlewares.ratelimit.ratelimit.burst=50
      - traefik.http.routers.identity.middlewares=ratelimit
```

---

## 8. Day 2, 11:00–13:00 — Observability (NFR-10)

`infra/prometheus.yml`:

```yaml
global: { scrape_interval: 15s }
scrape_configs:
  - job_name: services
    static_configs:
      - targets:
        - identity:8000
        - profile:8000
        - catalog:8000
        - order:8000
        - wallet:8000
        - review:8000
        - trading:8000
        - forum:8000
        - festival:8000
        - media:8000
        - notification:8000
```

Add to Compose:

```yaml
  prometheus:
    image: prom/prometheus:latest
    volumes: ["./infra/prometheus.yml:/etc/prometheus/prometheus.yml:ro"]
    ports: ["9090:9090"]

  grafana:
    image: grafana/grafana:latest
    environment:
      GF_SECURITY_ADMIN_PASSWORD: admin
      GF_AUTH_ANONYMOUS_ENABLED: "true"
    volumes: ["./infra/grafana:/etc/grafana/provisioning:ro"]
    ports: ["3000:3000"]
    depends_on: [prometheus]
```

Provision a Prometheus datasource and one dashboard with: request rate and p95 latency per service, error rate, and a panel for `trading_match_cycle_duration_seconds` (B2 emits this; the panel can be empty until Day 6 — leave it in place with a note).

**Document the alert rule** even if you don't wire Alertmanager: *"alert when `trading_match_cycle_duration_seconds > 240`"*. This is NFR-05 and it is explicitly called out in the Phase 1 report — a documented rule with a working metric is enough.

---

## 9. Day 2, 13:00–15:00 — mock PSP, seed and demo skeletons

### `mock-psp/app.py` — the fake payment gateway (NFR-04)

```python
"""Stands in for a real bank gateway. Card data never reaches our services:
the client posts to the PSP, the PSP calls our webhook back with a reference."""
import uuid

import httpx
from fastapi import BackgroundTasks, FastAPI
from pydantic import BaseModel

app = FastAPI(title="mock-psp")
PAYMENTS: dict[str, dict] = {}


class ChargeRequest(BaseModel):
    amountMinor: int
    callbackUrl: str
    reference: str


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/charge")
def charge(req: ChargeRequest, bg: BackgroundTasks):
    payment_id = str(uuid.uuid4())
    PAYMENTS[payment_id] = {"status": "PENDING", **req.model_dump()}

    def callback():
        with httpx.Client(timeout=10) as c:
            c.post(req.callbackUrl, json={"paymentId": payment_id,
                                          "reference": req.reference, "status": "SUCCEEDED"})
        PAYMENTS[payment_id]["status"] = "SUCCEEDED"

    bg.add_task(callback)
    return {"paymentId": payment_id, "status": "PENDING",
            "redirectUrl": f"http://localhost:8020/pay/{payment_id}"}
```

Give it its own tiny Dockerfile and add it to Compose on port 8020. Tell A3 the contract.

### `scripts/seed.py`

Idempotent — safe to run repeatedly. It should create, via HTTP through the gateway:
admin login → 2 developers, 1 support, 4 base users → wallets topped up → 3 games walked to `Published` → items defined and granted → a couple of forum posts. Wave B extends it; you write the users-and-games part and leave clearly-marked `# TODO(B1/B2/B3)` sections.

### `scripts/demo.sh`

`set -euo pipefail`, `curl` + `jq` against `http://localhost:8000`, one clearly-labelled section per user-story group, each asserting the response. Write the section headers for **all 39 stories** as comments now, implement the ones covered by Identity/Catalog/Wallet, and leave the rest as `# TODO(B1)` etc. This turns the demo script into Wave B's checklist.

---

## 10. Day 2, 15:00–17:00 — CI and clean-clone verification

`.github/workflows/ci.yml`:

```yaml
name: ci
on: [push, pull_request]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: cp .env.example .env
      - run: docker compose build
      - run: docker compose up -d
      - run: sleep 45 && bash scripts/smoke.sh
      - run: docker compose down -v
```

Then, the verification that actually matters:

```bash
cd /tmp && rm -rf laeb-verify
git clone <repo-url> laeb-verify && cd laeb-verify
cp .env.example .env && make up
sleep 45 && bash scripts/smoke.sh
```

**If this fails, nothing else you did on Day 2 matters.** Do it with time to spare.

---

## 11. Day 2, 17:00–19:00 — 🔴 The handoff (your most important deliverable)

### `docs/HANDOFF.md`

Write it for someone who has never opened this repository:

1. **Run it in 5 minutes** — clone, `cp .env.example .env`, `make up`, `bash scripts/smoke.sh`, seed, get a token with curl, call an authenticated endpoint. Exact commands, real output shown.
2. **What exists** — table of all 11 services: status (done / stub), owner in Wave B, port, database, link to its README.
3. **How to build a service** — a walkthrough of one real service (use Catalog): where the domain layer lives, how a router is wired, how to add a migration, how to publish an event via the outbox, how to consume one idempotently. Point at real files and line ranges.
4. **Where things live** — repo map with one line per directory.
5. **Gotchas we hit** — build context is the repo root; `orders` not `order`; sync SQLAlchemy on purpose; money is integer minor units; `make fresh` wipes volumes.
6. **Known gaps and TODOs** — everything you did not finish, honestly, with who should pick it up.
7. **Useful URLs** — gateway 8000, Traefik 8080, RabbitMQ 15672, MinIO console 9001, Prometheus 9090, Grafana 3000, plus every service's `/docs`.

### Per-service README

In each of the 8 stub services, write `services/<name>/README.md` containing: purpose, the user stories it must satisfy (by ID), its full endpoint list, its DB schema, events in/out, and a checkbox TODO list. Copy the relevant section from the Wave B task docs. **This is what makes Wave B able to start without you.**

### Record a walkthrough

10–15 minutes, screen recorded: repo tour, `make up`, one request traced through gateway → service → database → event → consumer. Commit the link into `HANDOFF.md`. If a Wave B member gets stuck on Day 4 and you are unreachable, this video is the difference between an hour lost and a day lost.

### Final commits

```bash
git add -A
git commit -m "docs: handoff guide, per-service READMEs and contracts"
git push
# open the PR, get A2 or A3 to approve, squash-merge into main
```

**`main` must be green when you walk away.**

---

## 12. If you get blocked

| Symptom | Fix |
|---|---|
| `failed to compute cache key: /libs/shared_kernel not found` | Build context must be `.` (repo root) with `dockerfile: services/x/Dockerfile` |
| Service can't reach Postgres | Use the service name `postgres` as host, not `localhost`. Check `depends_on: condition: service_healthy` |
| Traefik 404 | `traefik.enable=true` missing, or the router rule prefix doesn't match the FastAPI router prefix |
| `pika` connection refused at startup | RabbitMQ takes ~15s. Wrap the worker's connect in `tenacity` retry |
| Alembic can't see models | Import every model module in `migrations/env.py` before `target_metadata = Base.metadata` |
| Everything is slow / OOM | Docker Desktop → Resources → give it 8 GB. Check `docker stats` |

**Escalation rule:** if you are stuck for more than 30 minutes on infrastructure, ship the simplest thing that works and write it in `HANDOFF.md` as a known gap. A documented shortcut is worth far more than an undocumented perfect solution you didn't finish.
