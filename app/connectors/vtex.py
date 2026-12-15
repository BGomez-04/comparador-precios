"""Connector for VTEX stores, using the public catalog search API."""

import json
import logging
from collections.abc import Iterator
from decimal import Decimal

from app.connectors.base import RawListing
from app.http import FetchError, PoliteClient
from app.store_config import StoreConfig
from app.validation import clean_https_url, clean_text, parse_price_clp

log = logging.getLogger(__name__)

SEARCH_PATH = "/api/catalog_system/pub/products/search"
PAGE_SIZE = 50  # VTEX maximum per request
MAX_OFFSET = 2500  # VTEX refuses _from beyond this


class VtexConnector:
    def __init__(self, client: PoliteClient):
        self.client = client

    def fetch(self, store: StoreConfig) -> Iterator[RawListing]:
        seen: set[str] = set()
        for category in store.categories:
            for offset in range(0, MAX_OFFSET, PAGE_SIZE):
                products = self._fetch_page(store, category, offset)
                for product in products:
                    for listing in parse_product(product, store.host):
                        if listing.external_id not in seen:
                            seen.add(listing.external_id)
                            yield listing
                if len(products) < PAGE_SIZE:
                    break
            else:
                log.warning("%s: categoría %s llegó al límite de %d", store.slug, category, MAX_OFFSET)

    def _fetch_page(self, store: StoreConfig, category: str, offset: int) -> list:
        response = self.client.get(
            store.base_url + SEARCH_PATH,
            params={"fq": f"C:{category}", "_from": offset, "_to": offset + PAGE_SIZE - 1},
        )
        try:
            data = json.loads(response.text, parse_float=Decimal)
        except json.JSONDecodeError as exc:
            raise FetchError(f"{store.slug}: respuesta no es JSON") from exc
        if not isinstance(data, list):
            raise FetchError(f"{store.slug}: respuesta inesperada de la búsqueda")
        return data


def parse_product(product: object, host: str) -> list[RawListing]:
    """One listing per SKU. Items that fail validation are skipped."""
    if not isinstance(product, dict):
        return []
    url = clean_https_url(product.get("link"), host=host)
    if url is None:
        return []
    brand = clean_text(product.get("brand"), 100)
    model_hint = _first_text(product.get("Modelo"), 100)
    store_category = _first_text(product.get("categories"), 300)

    listings = []
    for item in product.get("items") or []:
        if not isinstance(item, dict):
            continue
        external_id = clean_text(str(item.get("itemId") or ""), 100)
        title = clean_text(item.get("nameComplete"), 300) or clean_text(product.get("productName"), 300)
        if not external_id or not title:
            continue
        price, available = _offer(item)
        listings.append(
            RawListing(
                external_id=external_id,
                title=title,
                url=url,
                brand=brand,
                model_hint=model_hint,
                image_url=_first_image(item),
                store_category=store_category,
                price_clp=price,
                available=available,
            )
        )
    return listings


def _offer(item: dict) -> tuple[int | None, bool]:
    """Price and availability from the default seller. No stock or no valid price: (None, False)."""
    sellers = [s for s in item.get("sellers") or [] if isinstance(s, dict)]
    seller = next((s for s in sellers if s.get("sellerDefault") is True), sellers[0] if sellers else None)
    if seller is None:
        return None, False
    offer = seller.get("commertialOffer") or {}
    quantity = offer.get("AvailableQuantity")
    in_stock = offer.get("IsAvailable") is True and isinstance(quantity, int) and quantity > 0
    if not in_stock:
        return None, False
    price = parse_price_clp(offer.get("Price"))
    return price, price is not None


def _first_image(item: dict) -> str | None:
    for image in item.get("images") or []:
        if isinstance(image, dict):
            url = clean_https_url(image.get("imageUrl"))
            if url:
                return url
    return None


def _first_text(value: object, max_len: int) -> str | None:
    if isinstance(value, list) and value:
        return clean_text(value[0], max_len)
    return clean_text(value, max_len)
