from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.connectors.base import RawListing
from app.http import FetchError
from app.ingest import refresh_all, refresh_store
from app.models import FetchRun, Listing, PriceReading, Store
from app.store_config import StoreConfig

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def cfg(slug="casaroyal"):
    return StoreConfig(slug=slug, name=slug.title(), platform="vtex", base_url=f"https://{slug}.example", categories=("/1/",))


def raw(external_id="1", price=11990, available=True, title="Mouse Logitech G305 Azul"):
    return RawListing(
        external_id=external_id, title=title, url=f"https://x.example/{external_id}/p",
        brand="LOGITECH", price_clp=price, available=available,
    )


class FakeConnector:
    def __init__(self, *runs):
        self.runs = list(runs)

    def fetch(self, store):
        result = self.runs.pop(0)
        if isinstance(result, Exception):
            raise result
        yield from result


def readings(session):
    return session.scalars(select(PriceReading).order_by(PriceReading.id)).all()


def test_saves_listings_and_integer_prices_with_utc_time(session_factory):
    result = refresh_store(session_factory, cfg(), FakeConnector([raw("1", 11990), raw("2", 52990)]), now=T0)
    assert result.ok and result.listings_seen == 2 and result.readings_saved == 2

    with session_factory() as s:
        prices = [(r.price_clp, r.read_at) for r in readings(s)]
        assert prices == [(11990, T0), (52990, T0)]
        assert all(r.read_at.utcoffset() == timedelta(0) for r in readings(s))
        store = s.scalar(select(Store))
        assert store.last_success_at == T0 and store.consecutive_failures == 0


def test_no_reading_when_out_of_stock_or_without_price(session_factory):
    connector = FakeConnector([raw("1", None, available=False), raw("2", None, available=True)])
    result = refresh_store(session_factory, cfg(), connector, now=T0)
    assert result.ok and result.readings_saved == 0
    with session_factory() as s:
        assert readings(s) == []
        assert all(not l.available for l in s.scalars(select(Listing)))


def test_second_run_updates_listing_and_marks_vanished_ones_unavailable(session_factory):
    connector = FakeConnector(
        [raw("1", 11990), raw("2", 20000)],
        [raw("1", 9990, title="Mouse Logitech G305 Azul Nuevo")],
    )
    refresh_store(session_factory, cfg(), connector, now=T0)
    refresh_store(session_factory, cfg(), connector, now=T0 + timedelta(hours=6))

    with session_factory() as s:
        listings = {l.external_id: l for l in s.scalars(select(Listing))}
        assert len(listings) == 2
        assert listings["1"].title == "Mouse Logitech G305 Azul Nuevo"
        assert listings["1"].first_seen_at == T0
        assert listings["2"].available is False
        assert [r.price_clp for r in readings(s)] == [11990, 20000, 9990]


def test_failures_are_counted_and_store_has_problems_after_three(session_factory):
    connector = FakeConnector(FetchError("HTTP 503"), FetchError("HTTP 503"), FetchError("HTTP 503"), [raw()])
    results = [refresh_store(session_factory, cfg(), connector, now=T0) for _ in range(3)]
    assert [r.has_problems for r in results] == [False, False, True]

    with session_factory() as s:
        store = s.scalar(select(Store))
        assert store.consecutive_failures == 3 and store.has_problems
        assert "HTTP 503" in store.last_error
        assert s.scalar(select(FetchRun).where(FetchRun.ok.is_(False))) is not None

    assert refresh_store(session_factory, cfg(), connector, now=T0).ok
    with session_factory() as s:
        store = s.scalar(select(Store))
        assert store.consecutive_failures == 0 and not store.has_problems and store.last_error is None


def test_empty_catalog_counts_as_failure_and_keeps_previous_data(session_factory):
    connector = FakeConnector([raw("1")], [])
    refresh_store(session_factory, cfg(), connector, now=T0)
    result = refresh_store(session_factory, cfg(), connector, now=T0 + timedelta(hours=6))
    assert not result.ok
    with session_factory() as s:
        # A failed run must not mark everything as unavailable.
        assert s.scalar(select(Listing)).available is True


def test_failure_mid_save_rolls_back_that_store_only(session_factory):
    bad = RawListing(external_id="x" * 101, title="t", url="https://x.example/p", price_clp=1000, available=True)
    result = refresh_store(session_factory, cfg(), FakeConnector([raw("1"), bad]), now=T0)
    assert not result.ok
    with session_factory() as s:
        assert s.scalars(select(Listing)).all() == []
        assert s.scalar(select(Store)).consecutive_failures == 1


def test_one_failing_store_does_not_stop_the_others(session_factory):
    class BrokenForOneStore:
        def fetch(self, store):
            if store.slug == "rota":
                raise RuntimeError("boom")
            return iter([raw("1")])

    configs = [cfg("rota"), cfg("sana"), StoreConfig("sinconector", "X", "shopify", "https://x.example")]
    results = refresh_all(session_factory, configs, {"vtex": BrokenForOneStore()})

    assert [(r.store_slug, r.ok) for r in results] == [("rota", False), ("sana", True), ("sinconector", False)]
    with session_factory() as s:
        assert len(readings(s)) == 1


def test_database_refuses_zero_price(session_factory):
    refresh_store(session_factory, cfg(), FakeConnector([raw("1")]), now=T0)
    with session_factory() as s:
        listing = s.scalar(select(Listing))
        s.add(PriceReading(listing_id=listing.id, price_clp=0, read_at=T0))
        with pytest.raises(IntegrityError):
            s.flush()
