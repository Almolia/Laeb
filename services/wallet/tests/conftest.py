"""Test bootstrap for the wallet service.

Two jobs:
  * put the service root on sys.path so `import app...` resolves under
    `docker compose exec wallet pytest`;
  * create the schema in TEST_DATABASE_URL, so the opt-in concurrency and
    idempotency suites run against a real Postgres instead of skipping.

TEST_DATABASE_URL points at a dedicated `wallet_test` database (see
infra/postgres/init.sql), never at live wallet data.
"""

import os
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent.parent
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))


def pytest_configure(config):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        return
    from sqlalchemy import create_engine

    from shared_kernel.db import Base
    # Importing each module is what registers its tables on Base.metadata; the
    # shared-kernel tables are not pulled in by the service's own models.
    from shared_kernel.idempotency import IdempotencyKey  # noqa: F401
    from shared_kernel.inbox import ProcessedEvent  # noqa: F401
    from shared_kernel.outbox import OutboxMessage  # noqa: F401
    from app.infrastructure import models  # noqa: F401

    engine = create_engine(url, pool_pre_ping=True)
    Base.metadata.create_all(bind=engine)
    engine.dispose()
