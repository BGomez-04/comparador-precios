"""Read-side queries for the web pages: current prices, drops, filters and product detail."""

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Listing, PriceReading, Product, Store
from app.text import fold

SORTS = {"precio": "Menor precio", "precio_desc": "Mayor precio", "baja": "Mayor baja"}


@dataclass(frozen=True)
class Offer:
    listing_id: int
    store_slug: str
    store_name: str
    store_is_demo: bool
    title: str
    url: str
    available: bool
    price: int | None  # current price; None when out of stock
    previous: int | None  # last different price before the current one
    last_seen_at: datetime

    @property
    def drop_pct(self) -> int | None:
        """Whole percent the price fell from its previous value, or None if it did not fall."""
        if self.price is None or self.previous is None or self.price >= self.previous:
            return None
        return (self.previous - self.price) * 100 // self.previous


@dataclass
class ProductCard:
    id: int
    name: str
    brand: str | None
    category: str
    image_url: str | None
    offers: list[Offer] = field(default_factory=list)
    _search_text: str = ""

    def priced(self, stores: set[str] | None = None) -> list[Offer]:
        return [o for o in self.offers if o.price is not None and (not stores or o.store_slug in stores)]

    def best(self, stores: set[str] | None = None) -> Offer | None:
        priced = self.priced(stores)
        return min(priced, key=lambda o: o.price) if priced else None

    @property
    def drop_pct(self) -> int | None:
        drops = [o.drop_pct for o in self.offers if o.drop_pct is not None]
        return max(drops) if drops else None

    @property
    def store_count(self) -> int:
        return len({o.store_slug for o in self.priced()})

    @property
    def is_demo(self) -> bool:
        return any(o.store_is_demo for o in self.offers)


@dataclass(frozen=True)
class Filters:
    q: str = ""
    category: str | None = None
    stores: frozenset[str] = frozenset()
    min_price: int | None = None
    max_price: int | None = None
    sort: str = "precio"
    include_unavailable: bool = False


def load_cards(session: Session) -> list[ProductCard]:
    offers_by_product: dict[int, list[Offer]] = {}
    for offer, product_id in _offers(session):
        offers_by_product.setdefault(product_id, []).append(offer)
    cards = []
    for p in session.scalars(select(Product)):
        card = ProductCard(p.id, p.name, p.brand, p.category, p.image_url, offers_by_product.get(p.id, []))
        card._search_text = fold(f"{p.brand or ''} {' '.join(o.title for o in card.offers) or p.name}")
        cards.append(card)
    return cards


def apply_filters(cards: list[ProductCard], f: Filters) -> list[ProductCard]:
    words = fold(f.q).split()
    result = []
    for card in cards:
        if f.category and card.category != f.category:
            continue
        if not all(w in card._search_text for w in words):
            continue
        best = card.best(set(f.stores) or None)
        if best is None:
            # Out of stock: only shown on request, never when filtering by price.
            if not f.include_unavailable:
                continue
            if f.stores and not {o.store_slug for o in card.offers} & f.stores:
                continue
            if f.min_price is not None or f.max_price is not None:
                continue
        else:
            if f.min_price is not None and best.price < f.min_price:
                continue
            if f.max_price is not None and best.price > f.max_price:
                continue
        result.append(card)

    stores = set(f.stores) or None
    never = 10**12

    def price_of(card: ProductCard) -> int:
        best = card.best(stores)
        return best.price if best else never

    if f.sort == "precio_desc":
        result.sort(key=lambda c: (price_of(c) == never, -price_of(c), c.name))
    elif f.sort == "baja":
        result.sort(key=lambda c: (-(c.drop_pct or -1), price_of(c), c.name))
    else:
        result.sort(key=lambda c: (price_of(c), c.name))
    return result


@dataclass(frozen=True)
class PricePoint:
    read_at: datetime
    price: int


@dataclass
class ProductDetail:
    card: ProductCard
    history: dict[str, list[PricePoint]]  # store name -> points, oldest first
    lowest: tuple[int, datetime, str] | None  # price, when, store name


def load_detail(session: Session, product_id: int) -> ProductDetail | None:
    product = session.get(Product, product_id)
    if product is None:
        return None
    offers = [o for o, pid in _offers(session, product_id) if pid == product_id]
    card = ProductCard(product.id, product.name, product.brand, product.category, product.image_url, offers)
    rows = session.execute(
        select(Store.name, PriceReading.price_clp, PriceReading.read_at)
        .join(Listing, Listing.id == PriceReading.listing_id)
        .join(Store, Store.id == Listing.store_id)
        .where(Listing.product_id == product_id)
        .order_by(PriceReading.read_at)
    ).all()
    history: dict[str, list[PricePoint]] = {}
    lowest = None
    for store_name, price, read_at in rows:
        history.setdefault(store_name, []).append(PricePoint(read_at, price))
        if lowest is None or price < lowest[0]:
            lowest = (price, read_at, store_name)
    return ProductDetail(card, history, lowest)


def store_statuses(session: Session) -> list[Store]:
    return list(session.scalars(select(Store).order_by(Store.name)))


_CURRENT_AND_PREVIOUS = text(
    """
    WITH latest AS (
        SELECT DISTINCT ON (listing_id) listing_id, price_clp
        FROM price_readings
        ORDER BY listing_id, read_at DESC
    ),
    previous AS (
        SELECT DISTINCT ON (r.listing_id) r.listing_id, r.price_clp
        FROM price_readings r
        JOIN latest l ON l.listing_id = r.listing_id AND r.price_clp <> l.price_clp
        ORDER BY r.listing_id, r.read_at DESC
    )
    SELECT latest.listing_id, latest.price_clp AS current, previous.price_clp AS previous
    FROM latest LEFT JOIN previous ON previous.listing_id = latest.listing_id
    """
)


def _offers(session: Session, product_id: int | None = None) -> list[tuple[Offer, int]]:
    prices = {row.listing_id: (row.current, row.previous) for row in session.execute(_CURRENT_AND_PREVIOUS)}
    query = (
        select(Listing, Store)
        .join(Store, Store.id == Listing.store_id)
        .where(Listing.product_id.is_not(None))
    )
    if product_id is not None:
        query = query.where(Listing.product_id == product_id)
    result = []
    for listing, store in session.execute(query):
        current, previous = prices.get(listing.id, (None, None))
        result.append(
            (
                Offer(
                    listing_id=listing.id,
                    store_slug=store.slug,
                    store_name=store.name,
                    store_is_demo=store.is_demo,
                    title=listing.title,
                    url=listing.url,
                    available=listing.available,
                    price=current if listing.available else None,
                    previous=previous if listing.available else None,
                    last_seen_at=listing.last_seen_at,
                ),
                listing.product_id,
            )
        )
    return result


def product_offers(session: Session, product_id: int) -> list[Offer]:
    """Current offers of one product (price is None when out of stock)."""
    return [offer for offer, _ in _offers(session, product_id)]
