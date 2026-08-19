import logging
import time
from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

log = logging.getLogger(__name__)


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


def init_schema(attempts: int = 30, delay: float = 2.0) -> None:
    """Create tables, tolerating both a database that is not up yet and a concurrent
    creator.

    Every service runs as two containers (api + worker) that start together and BOTH
    call create_all(). Postgres raises DuplicateTable when two sessions issue the same
    CREATE concurrently, so whichever loses the race crashes -- and a dead worker means
    no outbox publisher, so that service's domain events silently never leave its
    database. That failure is intermittent, which makes it much worse than a
    consistent one.

    Losing the race is success, not failure: the table exists either way.
    """
    for attempt in range(1, attempts + 1):
        try:
            Base.metadata.create_all(bind=engine())
            return
        except Exception as exc:
            message = str(exc).lower()
            if "already exists" in message or "duplicatetable" in message:
                log.info("schema created concurrently by another container; continuing")
                return
            log.warning("schema not ready (attempt %d/%d): %s", attempt, attempts, exc)
            time.sleep(delay)
    raise RuntimeError("database schema could not be initialised")
