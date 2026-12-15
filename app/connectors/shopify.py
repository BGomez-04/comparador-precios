"""Connector for Shopify stores, using the public /products.json catalog."""

import json
import logging
import re
from collections.abc import Iterator
from decimal import Decimal

from app.connectors.base import RawListing
from app.http import FetchError, PoliteClient
from app.store_config import StoreConfig
from app.validation import clean_https_url, clean_text, parse_price_clp

log = logging.getLogger(__name__)

PAGE_SIZE = 250  # Shopify maximum per page
MAX_PAGES = 40
_HANDLE = re.compile(r"^[a-z0-9][a-z0-9\-]{0,200}$")


class ShopifyConnector:
    def __init__(self, client: PoliteClient):
        self.client = client

    def fetch(self, store: StoreConfig) -> Iterator[RawListing]:
        wanted_tags = {t.strip().lower() for t in store.include_tags}
        seen: set[str] = set()
        for page in range(1, MAX_PAGES + 1):
            products = self._fetch_page(store, page)
            for product in products:
                if wanted_tags and not (_tags(product) & wanted_tags):
                    continue
                for listing in parse_product(product, store):
                    if listing.external_id not in seen:
                        seen.add(listing.external_id)
                        yield listing
            if len(products) < PAGE_SIZE:
                return
        log.warning("%s: catálogo llegó al límite de %d páginas", store.slug, MAX_PAGES)

    def _fetch_page(self, store: StoreConfig, page: int) -> list:
        response = self.client.get(store.base_url + "/products.json", params={"limit": PAGE_SIZE, "page": page})
        try:
            data = json.loads(response.text, parse_float=Decimal)
        except json.JSONDecodeError as exc:
            raise FetchError(f"{store.slug}: respuesta no es JSON") from exc
        products = data.get("products") if isinstance(data, dict) else None
        if not isinstance(products, list):
            raise FetchError(f"{store.slug}: respuesta inesperada de products.json")
        return products


def parse_product(product: object, store: StoreConfig) -> list[RawListing]:
    """One listing per variant. Items that fail validation are skipped."""
    if not isinstance(product, dict):
        return []
    handle = product.get("handle")
    if not isinstance(handle, str) or not _HANDLE.match(handle):
        return []
    product_url = clean_https_url(f"{store.base_url}/products/{handle}", host=store.host)
    title = clean_text(product.get("title"), 300)
    if product_url is None or title is None:
        return []
    brand = clean_text(store.brand, 100) or clean_text(product.get("vendor"), 100)
    model_hint = clean_text(product.get("product_type"), 100)
    store_category = clean_text(" | ".join(sorted(_tags(product))), 300)
    product_image = _first_image(product.get("images"))
    variants = [v for v in product.get("variants") or [] if isinstance(v, dict)]

    listings = []
    for variant in variants:
        variant_id = variant.get("id")
        if not isinstance(variant_id, int) or isinstance(variant_id, bool):
            continue
        variant_title = clean_text(variant.get("title"), 100)
        full_title = title
        if variant_title and variant_title.lower() != "default title":
            full_title = clean_text(f"{title} - {variant_title}", 300)
        url = product_url if len(variants) == 1 else f"{product_url}?variant={variant_id}"
        available = variant.get("available") is True
        price = parse_price_clp(variant.get("price")) if available else None
        featured = variant.get("featured_image")
        image = clean_https_url(featured.get("src")) if isinstance(featured, dict) else None
        listings.append(
            RawListing(
                external_id=str(variant_id),
                title=full_title,
                url=url,
                brand=brand,
                model_hint=model_hint,
                image_url=image or product_image,
                store_category=store_category,
                price_clp=price,
                available=price is not None,
            )
        )
    return listings


def _tags(product: dict) -> set[str]:
    tags = product.get("tags")
    if isinstance(tags, str):  # some stores send a comma-separated string
        tags = tags.split(",")
    if not isinstance(tags, list):
        return set()
    return {t.strip().lower() for t in tags if isinstance(t, str) and t.strip()}


def _first_image(images: object) -> str | None:
    for image in images if isinstance(images, list) else []:
        if isinstance(image, dict):
            url = clean_https_url(image.get("src"))
            if url:
                return url
    return None
