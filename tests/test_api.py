from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.connectors.base import RawListing
from app.ingest import refresh_store
from app.main import app, get_db
from app.store_config import StoreConfig


def test_health_and_store_status(session_factory):
    def override():
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_db] = override
    try:
        cfg = StoreConfig("casaroyal", "Casa Royal", "vtex", "https://www.casaroyal.cl", ("/1/",))

        class OneListing:
            def fetch(self, store):
                yield RawListing("1", "Mouse", "https://www.casaroyal.cl/m/p", price_clp=9990, available=True)

        refresh_store(session_factory, cfg, OneListing(), now=datetime(2026, 12, 15, tzinfo=timezone.utc))

        client = TestClient(app)
        assert client.get("/health").json() == {"status": "ok"}
        [store] = client.get("/api/stores").json()
        assert store["slug"] == "casaroyal"
        assert store["available_listings"] == 1
        assert store["has_problems"] is False
    finally:
        app.dependency_overrides.clear()
