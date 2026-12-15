"""Database session for web requests (overridden in tests)."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy.orm import Session, sessionmaker

from app.db import make_engine, make_session_factory
from app.settings import get_settings


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return make_session_factory(make_engine(get_settings().database_url))


def get_db() -> Iterator[Session]:
    with _session_factory()() as session:
        yield session
