import json

import httpx
import pytest

from app.connectors.shopify import PAGE_SIZE, ShopifyConnector, parse_product
from app.http import FetchError
from app.store_config import StoreConfig
from tests.conftest import fixture_text

STORE = StoreConfig(slug="acerstore", name="Acer Store", platform="shopify", base_url="https://www.acerstore.cl", brand="Acer")
SAMPLE = fixture_text("shopify/acerstore_products_sample.json")
ROBOTS = fixture_text("shopify/acerstore_robots.txt")


def routes(pages: list[str]):
    def route(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        assert request.url.path == "/products.json"
        assert request.url.params["limit"] == str(PAGE_SIZE)
        page = int(request.url.params["page"])
        body = pages[page - 1] if page <= len(pages) else '{"products": []}'
        return httpx.Response(200, text=body, headers={"Content-Type": "application/json"})

    return route


def synthetic(product_id: int, tags=("monitores",), variants=None, handle=None) -> dict:
    return {
        "id": product_id,
        "title": f"Monitor {product_id}",
        "handle": handle or f"monitor-{product_id}",
        "vendor": "Netnow",
        "product_type": "X",
        "tags": list(tags),
        "images": [{"src": f"https://cdn.shopify.com/{product_id}.jpg"}],
        "variants": variants or [{"id": product_id * 10, "title": "Default Title", "price": "99990", "available": True}],
    }


def test_parses_real_acer_products(recorder_factory):
    rec = recorder_factory(routes([SAMPLE]))
    with rec.client() as client:
        listings = {l.title: l for l in ShopifyConnector(client).fetch(STORE)}

    kg271 = listings['Monitor Gamer KG271 27"']
    assert kg271.price_clp == 139990 and type(kg271.price_clp) is int
    assert kg271.available is True
    assert kg271.url == "https://www.acerstore.cl/products/monitor-gamer-kg271"
    assert kg271.brand == "Acer"
    assert kg271.model_hint == "KG271 X1biip"
    assert "monitores" in kg271.store_category
    assert kg271.image_url.startswith("https://cdn.shopify.com/")

    refurbished = listings['Monitor Gamer 2K XV271U 27" -Seminuevo']
    assert refurbished.available is False and refurbished.price_clp is None
    assert len(listings) == 5


def test_include_tags_filters_products(recorder_factory):
    store = StoreConfig(**{**STORE.__dict__, "include_tags": ("Monitores",)})
    rec = recorder_factory(routes([SAMPLE]))
    with rec.client() as client:
        titles = [l.title for l in ShopifyConnector(client).fetch(store)]
    assert titles and all("Monitor" in t for t in titles)
    assert "Headset Nitro" not in titles


def test_paginates_until_short_page(recorder_factory):
    page1 = json.dumps({"products": [synthetic(i) for i in range(1, PAGE_SIZE + 1)]})
    page2 = json.dumps({"products": [synthetic(i) for i in range(PAGE_SIZE + 1, PAGE_SIZE + 4)]})
    rec = recorder_factory(routes([page1, page2]))
    with rec.client(pause_seconds=0) as client:
        listings = list(ShopifyConnector(client).fetch(STORE))
    assert len(listings) == PAGE_SIZE + 3
    assert [r.url.params["page"] for r in rec.requests if r.url.path != "/robots.txt"] == ["1", "2"]


def test_one_listing_per_variant_with_variant_url():
    product = synthetic(
        1,
        variants=[
            {"id": 11, "title": "Negro", "price": "19990.00", "available": True},
            {"id": 12, "title": "Blanco", "price": "21990.00", "available": False},
        ],
    )
    black, white = parse_product(product, STORE)
    assert black.title == "Monitor 1 - Negro" and black.price_clp == 19990
    assert black.url == "https://www.acerstore.cl/products/monitor-1?variant=11"
    assert white.available is False and white.price_clp is None


@pytest.mark.parametrize("price", ["0.00", "", None, "gratis"])
def test_invalid_price_means_no_price(price):
    product = synthetic(1, variants=[{"id": 11, "title": "Default Title", "price": price, "available": True}])
    [listing] = parse_product(product, STORE)
    assert listing.price_clp is None and listing.available is False


def test_brand_falls_back_to_vendor_without_override():
    store = StoreConfig(**{**STORE.__dict__, "brand": None})
    [listing] = parse_product(synthetic(1), store)
    assert listing.brand == "Netnow"


def test_bad_handles_and_garbage_are_skipped():
    assert parse_product(synthetic(1, handle="../../admin"), STORE) == []
    assert parse_product(synthetic(1, handle="https://evil.example"), STORE) == []
    assert parse_product("nope", STORE) == []
    bad_variant = synthetic(1, variants=[{"id": "x", "price": "100", "available": True}, None])
    assert parse_product(bad_variant, STORE) == []


def test_unexpected_response_is_a_fetch_error(recorder_factory):
    for body in ["<html></html>", '{"items": []}', "[]"]:
        rec = recorder_factory(routes([body]))
        with rec.client(pause_seconds=0) as client:
            with pytest.raises(FetchError):
                list(ShopifyConnector(client).fetch(STORE))
