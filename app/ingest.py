"""Read each store and save its listings and prices. One failing store never stops the rest."""

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.categories import Rule
from app.connectors.base import Connector, RawListing
from app.db import utcnow
from app.models import FetchRun, Listing, PriceReading, Store
from app.products import assign_products, classify_listings
from app.store_config import StoreConfig

log = logging.getLogger(__name__)


@dataclass
class RefreshResult:
    store_slug: str
    ok: bool
    listings_seen: int = 0
    readings_saved: int = 0
    error: str | None = None
    has_problems: bool = False


def sync_store(session: Session, cfg: StoreConfig) -> Store:
    store = session.scalar(select(Store).where(Store.slug == cfg.slug))
    if store is None:
        store = Store(slug=cfg.slug, consecutive_failures=0)
        session.add(store)
    store.name = cfg.name
    store.platform = cfg.platform
    store.base_url = cfg.base_url
    store.is_demo = cfg.is_demo
    session.flush()
    return store


def refresh_store(
    session_factory: sessionmaker[Session],
    cfg: StoreConfig,
    connector: Connector,
    rules: Sequence[Rule] = (),
    now: datetime | None = None,
) -> RefreshResult:
    started = now or utcnow()
    with session_factory() as session:
        store_id = sync_store(session, cfg).id
        session.commit()
        try:
            raws = list(connector.fetch(cfg))
            if not raws:
                raise RuntimeError("la tienda no devolvió productos")
            seen, saved = _save_listings(session, store_id, raws, started)
            store_listings = session.scalars(select(Listing).where(Listing.store_id == store_id)).all()
            classify_listings(session, list(rules), store_listings)
            assign_products(session, store_listings, started)
            store = session.get(Store, store_id)
            store.consecutive_failures = 0
            store.last_error = None
            store.last_success_at = started
            session.add(
                FetchRun(
                    store_id=store_id, started_at=started, finished_at=utcnow(), ok=True,
                    listings_seen=seen, readings_saved=saved,
                )
            )
            session.commit()
            return RefreshResult(cfg.slug, ok=True, listings_seen=seen, readings_saved=saved)
        except Exception as exc:  # any failure is contained to this store
            session.rollback()
            message = f"{type(exc).__name__}: {exc}"[:500]
            log.warning("Falló %s: %s", cfg.slug, message)
            store = session.get(Store, store_id)
            store.consecutive_failures += 1
            store.last_error = message
            session.add(
                FetchRun(
                    store_id=store_id, started_at=started, finished_at=utcnow(), ok=False,
                    error=message,
                )
            )
            session.commit()
            return RefreshResult(cfg.slug, ok=False, error=message, has_problems=store.has_problems)


def refresh_all(
    session_factory: sessionmaker[Session],
    configs: Iterable[StoreConfig],
    connectors: Mapping[str, Connector],
    rules: Sequence[Rule] = (),
) -> list[RefreshResult]:
    results = []
    for cfg in configs:
        # A store may have its own connector (the demo store); otherwise its platform's.
        connector = connectors.get(cfg.slug) or (None if cfg.is_demo else connectors.get(cfg.platform))
        if connector is None:
            results.append(RefreshResult(cfg.slug, ok=False, error=f"sin conector para {cfg.platform}"))
            continue
        try:
            results.append(refresh_store(session_factory, cfg, connector, rules))
        except Exception as exc:  # e.g. the database was briefly unreachable
            log.exception("No se pudo registrar %s", cfg.slug)
            results.append(RefreshResult(cfg.slug, ok=False, error=f"{type(exc).__name__}: {exc}"[:500]))
    return results


def _save_listings(
    session: Session, store_id: int, raws: list[RawListing], now: datetime
) -> tuple[int, int]:
    existing = {
        listing.external_id: listing
        for listing in session.scalars(select(Listing).where(Listing.store_id == store_id))
    }
    seen_ids = set()
    readings = 0
    for raw in raws:
        seen_ids.add(raw.external_id)
        listing = existing.get(raw.external_id)
        if listing is None:
            listing = Listing(store_id=store_id, external_id=raw.external_id, first_seen_at=now)
            session.add(listing)
            existing[raw.external_id] = listing
        listing.title = raw.title
        listing.brand = raw.brand
        listing.model_hint = raw.model_hint
        listing.url = raw.url
        listing.image_url = raw.image_url
        listing.store_category = raw.store_category
        listing.available = raw.available and raw.price_clp is not None
        listing.last_seen_at = now
        if listing.available:
            session.flush()
            session.add(PriceReading(listing_id=listing.id, price_clp=raw.price_clp, read_at=now))
            readings += 1
    # Listings that vanished from the catalog are no longer for sale.
    for external_id, listing in existing.items():
        if external_id not in seen_ids:
            listing.available = False
    session.flush()
    return len(seen_ids), readings


def reclassify_all(session_factory: sessionmaker[Session], rules: Sequence[Rule]) -> int:
    """Apply the current rules and grouping to every saved listing, without reading stores."""
    with session_factory() as session:
        listings = session.scalars(select(Listing).order_by(Listing.id)).all()
        classify_listings(session, list(rules), listings)
        assign_products(session, listings, utcnow())
        session.commit()
        return len(listings)
