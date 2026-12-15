import os
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.db import make_session_factory
from app.http import PoliteClient

FIXTURES = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).parent.parent


def fixture_text(relative: str) -> str:
    return (FIXTURES / relative).read_text(encoding="utf-8")


class Recorder:
    """Collects the requests and sleeps a PoliteClient makes, without touching the network."""

    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]):
        self.handler = handler
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)

    def client(self, **kwargs) -> PoliteClient:
        kwargs.setdefault("pause_seconds", 2.0)
        return PoliteClient(
            "TestAgent/1.0 (tests)",
            transport=httpx.MockTransport(self._handle),
            sleep=self.sleeps.append,
            **kwargs,
        )

    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]


@pytest.fixture
def recorder_factory():
    return Recorder


@pytest.fixture(scope="session")
def engine():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL no está definido")
    if not (make_url(url).database or "").endswith("_test"):
        pytest.exit("TEST_DATABASE_URL debe apuntar a una base que termine en _test")
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(engine):
    yield make_session_factory(engine)
    with engine.begin() as conn:
        conn.execute(
            text("TRUNCATE stores, products, listings, price_readings, fetch_runs, favorites, alerts, demo_products RESTART IDENTITY CASCADE")
        )
