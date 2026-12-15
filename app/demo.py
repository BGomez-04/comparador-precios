"""Demo store: fictitious products whose prices can be changed from the site.

It is read exactly like a real store: the ShopifyConnector asks a PoliteClient for
robots.txt and /products.json. The only difference is the transport: requests to the
demo host are answered in-process from the demo_products table. The host uses the
reserved .invalid domain, so a demo request can never reach the internet.

Everything from the demo is marked as demo (is_demo store, DEMO badges, alert text).
"""

import json
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from urllib.parse import parse_qs

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.alerts import _state, _store_state, start_state
from app.catalog import product_offers
from app.categories import Rule
from app.connectors.base import Connector
from app.connectors.shopify import PAGE_SIZE, ShopifyConnector
from app.cycle import CycleResult, run_alerts
from app.http import PoliteClient
from app.ingest import refresh_store
from app.models import DemoProduct, Favorite, Listing, Store
from app.store_config import StoreConfig

DEMO_HOST = "demo.preciostech.invalid"
MAX_PRICE = 100_000_000

# Fictitious brand and models: never grouped with real products.
SEED = [
    (9_000_001, "demotech-audifonos-dt200", "Audífonos Inalámbricos DemoTech DT200 Negro", "DT200", "audio", 39_990),
    (9_000_002, "demotech-mouse-dm305", "Mouse Gamer DemoTech DM305 Negro", "DM305", "mouse", 24_990),
    (9_000_003, "demotech-teclado-dk87", "Teclado Mecánico DemoTech DK87 Negro", "DK87", "teclados", 49_990),
    (9_000_004, "demotech-monitor-dv27q", "Monitor DemoTech DV27Q 27 pulgadas", "DV27Q", "monitores", 189_990),
]


def ensure_seed(session: Session) -> None:
    if session.scalar(select(DemoProduct.id).limit(1)) is not None:
        return
    for variant_id, handle, title, model, tag, price in SEED:
        session.add(DemoProduct(variant_id=variant_id, handle=handle, title=title, product_type=model,
                                tags=tag, base_price=price, price=price, available=True))
    session.flush()


def products_json(session: Session, page: int) -> dict:
    """The demo catalog in Shopify's /products.json format."""
    rows = session.scalars(select(DemoProduct).order_by(DemoProduct.id)).all()
    chunk = rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE] if page >= 1 else []
    return {
        "products": [
            {
                "id": p.variant_id,
                "handle": p.handle,
                "title": p.title,
                "vendor": "DemoTech",
                "product_type": p.product_type,
                "tags": [t for t in p.tags.split(",") if t],
                "images": [],
                "variants": [
                    {"id": p.variant_id, "title": "Default Title", "price": f"{p.price}.00", "available": p.available}
                ],
            }
            for p in chunk
        ]
    }


class DemoTransport(httpx.BaseTransport):
    """Answers requests to the demo host from the database. Anything else is refused."""

    def __init__(self, session_factory: sessionmaker[Session]):
        self.session_factory = session_factory

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != DEMO_HOST:
            return httpx.Response(404, request=request)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n", request=request)
        if request.url.path == "/products.json":
            query = parse_qs(request.url.query.decode())
            try:
                page = int(query.get("page", ["1"])[0])
            except ValueError:
                page = 1
            with self.session_factory() as session:
                ensure_seed(session)
                session.commit()
                body = products_json(session, page)
            return httpx.Response(200, text=json.dumps(body), request=request,
                                  headers={"content-type": "application/json"})
        return httpx.Response(404, request=request)


def demo_connectors(
    configs: Iterable[StoreConfig], session_factory: sessionmaker[Session], user_agent: str
) -> dict[str, Connector]:
    """One connector per demo store (keyed by slug), reading through the in-process transport."""
    connectors: dict[str, Connector] = {}
    for cfg in configs:
        if cfg.is_demo:
            if cfg.host != DEMO_HOST:
                raise ValueError(f"{cfg.slug}: una tienda demo debe usar https://{DEMO_HOST}")
            client = PoliteClient(user_agent, pause_seconds=0, transport=DemoTransport(session_factory))
            connectors[cfg.slug] = ShopifyConnector(client)
    return connectors


def with_demo(
    connectors: Mapping[str, Connector], configs: Iterable[StoreConfig],
    session_factory: sessionmaker[Session], user_agent: str,
) -> dict[str, Connector]:
    return {**connectors, **demo_connectors(configs, session_factory, user_agent)}


# --- actions from the /demo page ------------------------------------------------------


def set_price(session: Session, demo_id: int, price: int, available: bool) -> DemoProduct:
    product = session.get(DemoProduct, demo_id)
    if product is None:
        raise LookupError("producto demo inexistente")
    if not 0 < price <= MAX_PRICE:
        raise ValueError("precio fuera de rango")
    product.price = price
    product.available = available
    session.flush()
    return product


def reset_prices(session: Session) -> None:
    for product in session.scalars(select(DemoProduct)):
        product.price = product.base_price
        product.available = True
    session.flush()


def rebaseline_demo_favorites(session: Session) -> None:
    """After a reset, demo favorites start over from the restored price (target kept),
    so the next demo drop alerts again. Real favorites are not touched."""
    demo_product_ids = set(
        session.scalars(
            select(Listing.product_id).join(Store, Store.id == Listing.store_id).where(Store.is_demo)
        )
    )
    for favorite in session.scalars(select(Favorite).where(Favorite.product_id.in_(demo_product_ids))):
        priced = [o.price for o in product_offers(session, favorite.product_id) if o.price is not None]
        _store_state(favorite, start_state(min(priced) if priced else None, _state(favorite).target_price))
    session.flush()


def refresh_demo(
    session_factory: sessionmaker[Session],
    cfg: StoreConfig,
    rules: list[Rule],
    send: Callable[[str], None],
    user_agent: str,
    now: datetime | None = None,
    demo_url: str | None = None,
) -> CycleResult:
    """Read the demo store through the real connector, then check favorites and send alerts."""
    [connector] = demo_connectors([cfg], session_factory, user_agent).values()
    try:
        store_result = refresh_store(session_factory, cfg, connector, rules, now=now)
    finally:
        connector.client.close()
    result = run_alerts(session_factory, send, now=now, demo_url=demo_url)
    result.stores = [store_result]
    return result
