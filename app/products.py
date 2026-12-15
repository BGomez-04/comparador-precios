"""Keep listings attached to products: matched ones share a product, the rest get their own."""

from collections import Counter
from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import delete, exists, select
from sqlalchemy.orm import Session

from app.categories import UNCLASSIFIED, Rule, classify
from app.grouping import group_key
from app.models import Favorite, Listing, Product, Store


def classify_listings(session: Session, rules: list[Rule], listings: Iterable[Listing]) -> None:
    slugs = dict(session.execute(select(Store.id, Store.slug)).all())
    for listing in listings:
        listing.category = classify(rules, slugs[listing.store_id], listing.store_category, listing.title)


def assign_products(session: Session, listings: Iterable[Listing], now: datetime) -> None:
    listings = list(listings)
    keys = {listing.id: group_key(listing.title, listing.brand) for listing in listings}
    wanted = {k for k in keys.values() if k}
    by_key = {
        p.group_key: p for p in session.scalars(select(Product).where(Product.group_key.in_(wanted)))
    } if wanted else {}
    current = {
        p.id: p
        for p in session.scalars(
            select(Product).where(Product.id.in_([l.product_id for l in listings if l.product_id]))
        )
    }

    touched: set[int] = set()
    moved: dict[int, set[int]] = {}  # old product -> products its listings went to
    for listing in listings:
        key = keys[listing.id]
        if key:
            product = by_key.get(key)
            if product is None:
                product = _new_product(listing, key, now)
                session.add(product)
                session.flush()
                by_key[key] = product
        else:
            product = current.get(listing.product_id)
            if product is None or product.group_key is not None:
                product = _new_product(listing, None, now)
                session.add(product)
                session.flush()
        if listing.product_id is not None:
            touched.add(listing.product_id)
            if listing.product_id != product.id:
                moved.setdefault(listing.product_id, set()).add(product.id)
        listing.product_id = product.id
        touched.add(product.id)
    session.flush()
    _carry_favorites(session, moved)
    refresh_products(session, touched)


def _carry_favorites(session: Session, moved: dict[int, set[int]]) -> None:
    """A product about to disappear hands its favorite to the product its listings joined.

    Only when that destination is unambiguous and not a favorite already; otherwise the
    favorite goes away with the product (ON DELETE CASCADE).
    """
    if not moved:
        return
    emptied = set(
        session.scalars(
            select(Product.id)
            .where(Product.id.in_(moved))
            .where(~exists().where(Listing.product_id == Product.id))
        )
    )
    favorites = {f.product_id: f for f in session.scalars(select(Favorite))}
    for old_id in emptied:
        destinations = moved[old_id]
        if old_id in favorites and len(destinations) == 1:
            new_id = next(iter(destinations))
            if new_id not in favorites:
                favorites[old_id].product_id = new_id
                favorites[new_id] = favorites.pop(old_id)
    session.flush()


def refresh_products(session: Session, product_ids: Iterable[int]) -> None:
    """Recompute name, category and image from the listings; drop products left empty."""
    ids = list(product_ids)
    if not ids:
        return
    members: dict[int, list[Listing]] = {}
    for listing in session.scalars(select(Listing).where(Listing.product_id.in_(ids)).order_by(Listing.id)):
        members.setdefault(listing.product_id, []).append(listing)
    for product in session.scalars(select(Product).where(Product.id.in_(ids))):
        group = members.get(product.id)
        if not group:
            continue
        product.name = group[0].title
        product.brand = group[0].brand
        product.category = _majority_category(group)
        product.image_url = next((l.image_url for l in group if l.image_url), None)
    session.execute(
        delete(Product)
        .where(Product.id.in_(ids))
        .where(~exists().where(Listing.product_id == Product.id))
    )


def _new_product(listing: Listing, key: str | None, now: datetime) -> Product:
    return Product(
        group_key=key,
        brand=listing.brand,
        name=listing.title,
        category=listing.category,
        image_url=listing.image_url,
        created_at=now,
    )


def _majority_category(listings: list[Listing]) -> str:
    counts = Counter(l.category for l in listings if l.category != UNCLASSIFIED)
    if not counts:
        return UNCLASSIFIED
    best = max(counts.values())
    return min(c for c, n in counts.items() if n == best)
