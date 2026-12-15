from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.categories import Rule
from app.connectors.base import RawListing
from app.ingest import reclassify_all, refresh_store
from app.models import Listing, Product
from app.store_config import StoreConfig

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
RULES = [Rule(category="mouse", title_any=("mouse",)), Rule(category="audio", title_any=("audifonos",))]


def cfg(slug):
    return StoreConfig(slug=slug, name=slug, platform="vtex", base_url=f"https://{slug}.example", categories=("/1/",))


def raw(external_id, title, brand="Logitech", price=10000):
    return RawListing(external_id=external_id, title=title, url=f"https://x.example/{external_id}", brand=brand,
                      price_clp=price, available=True)


class Fixed:
    def __init__(self, *runs):
        self.runs = list(runs)

    def fetch(self, store):
        return iter(self.runs.pop(0))


def products(session):
    return {p.id: p for p in session.scalars(select(Product))}


def members(session, product_id):
    return sorted(l.external_id for l in session.scalars(select(Listing).where(Listing.product_id == product_id)))


def test_same_brand_and_model_across_stores_share_one_product(session_factory):
    refresh_store(session_factory, cfg("casaroyal"), Fixed([raw("cr1", "LOGITECH MOUSE LOGITECH G305 BLUE", "LOGITECH", 46990)]), RULES, now=T0)
    refresh_store(session_factory, cfg("otra"), Fixed([raw("ot1", "Mouse Gamer Inalámbrico Logitech G305 Azul", "Logitech", 69990)]), RULES, now=T0)

    with session_factory() as s:
        [product] = products(s).values()
        assert members(s, product.id) == ["cr1", "ot1"]
        assert product.category == "mouse"
        assert product.group_key == "logitech|G305|azul|nuevo"


def test_unmatched_listings_get_their_own_product(session_factory):
    connector = Fixed([
        raw("1", "Mouse Logitech G305 Azul"),
        raw("2", "Mouse Logitech G305 Negro"),
        raw("3", "Audífonos Motorola Moto Buds 065", "Motorola"),
        raw("4", "Mouse sin marca X99", None),
    ])
    refresh_store(session_factory, cfg("s"), connector, RULES, now=T0)
    with session_factory() as s:
        assert len(products(s)) == 4
        assert all(len(members(s, pid)) == 1 for pid in products(s))
        assert {p.category for p in products(s).values()} == {"mouse", "audio"}


def test_refurbished_is_never_grouped_with_new(session_factory):
    refresh_store(session_factory, cfg("acer"), Fixed([
        raw("1", 'Monitor Gamer 2K XV271U 27"', "Acer"),
        raw("2", 'Monitor Gamer 2K XV271U 27" -Seminuevo', "Acer"),
    ]), RULES, now=T0)
    with session_factory() as s:
        assert len(products(s)) == 2


def test_product_ids_are_stable_and_empty_products_are_removed(session_factory):
    connector = Fixed(
        [raw("1", "Mouse Logitech G305 Azul"), raw("2", "Audífonos Moto Buds 065", "Motorola")],
        [raw("1", "Mouse Logitech G305 Azul"), raw("2", "Audífonos Moto Buds 065", "Motorola")],
        [raw("1", "Mouse Logitech G502 Hero Azul"), raw("2", "Audífonos Moto Buds 065", "Motorola")],
    )
    refresh_store(session_factory, cfg("s"), connector, RULES, now=T0)
    with session_factory() as s:
        first = {l.external_id: l.product_id for l in s.scalars(select(Listing))}

    refresh_store(session_factory, cfg("s"), connector, RULES, now=T0 + timedelta(hours=6))
    with session_factory() as s:
        assert {l.external_id: l.product_id for l in s.scalars(select(Listing))} == first

    # The store renamed listing 1 to another model: it moves, and the old product disappears.
    refresh_store(session_factory, cfg("s"), connector, RULES, now=T0 + timedelta(hours=12))
    with session_factory() as s:
        now_ids = {l.external_id: l.product_id for l in s.scalars(select(Listing))}
        assert now_ids["2"] == first["2"]
        assert now_ids["1"] != first["1"]
        assert first["1"] not in products(s)
        assert products(s)[now_ids["1"]].group_key.startswith("logitech|G502HERO|")


def test_reclassify_applies_new_rules_without_network(session_factory):
    refresh_store(session_factory, cfg("s"), Fixed([raw("1", "Mouse Logitech G305 Azul")]), [], now=T0)
    with session_factory() as s:
        assert s.scalar(select(Listing)).category == "sin_clasificar"

    assert reclassify_all(session_factory, RULES) == 1
    with session_factory() as s:
        assert s.scalar(select(Listing)).category == "mouse"
        assert s.scalar(select(Product)).category == "mouse"
