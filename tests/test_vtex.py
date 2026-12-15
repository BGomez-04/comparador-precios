import json
from decimal import Decimal

import httpx
import pytest

from app.connectors.vtex import PAGE_SIZE, VtexConnector, parse_product
from app.http import FetchError
from app.store_config import StoreConfig
from tests.conftest import fixture_text

STORE = StoreConfig(
    slug="casaroyal",
    name="Casa Royal",
    platform="vtex",
    base_url="https://www.casaroyal.cl",
    categories=("/3/26/143/",),
)
HOST = "www.casaroyal.cl"
REAL_PAGE = fixture_text("vtex/casaroyal_mouse_page1.json")
ROBOTS = fixture_text("vtex/casaroyal_robots.txt")


def store_routes(pages_by_category: dict[str, list[str]]):
    """Serve robots.txt and, per category, one JSON body per page in order."""

    def route(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        assert request.url.path == "/api/catalog_system/pub/products/search"
        category = request.url.params["fq"].removeprefix("C:")
        page = int(request.url.params["_from"]) // PAGE_SIZE
        bodies = pages_by_category[category]
        body = bodies[page] if page < len(bodies) else "[]"
        return httpx.Response(206, text=body, headers={"Content-Type": "application/json"})

    return route


def synthetic_product(item_id: int, price="9990", quantity=10, available=True, link=None) -> dict:
    return {
        "productName": f"Producto {item_id}",
        "brand": "MARCA",
        "link": link or f"https://www.casaroyal.cl/producto-{item_id}/p",
        "categories": ["/Computación/Accesorios y Periféricos/Mouse y Presentadores/"],
        "items": [
            {
                "itemId": str(item_id),
                "nameComplete": f"Producto {item_id}",
                "images": [{"imageUrl": f"https://casaroyal.vteximg.com.br/arquivos/ids/{item_id}.jpg"}],
                "sellers": [
                    {
                        "sellerDefault": True,
                        "commertialOffer": {
                            "Price": None if price is None else Decimal(price),
                            "AvailableQuantity": quantity,
                            "IsAvailable": available,
                        },
                    }
                ],
            }
        ],
    }


def as_json(products: list[dict]) -> str:
    # Test helper only: writes prices as bare JSON numbers, like the real API does.
    return json.dumps(products, default=float)


def test_parses_real_casaroyal_response(recorder_factory):
    rec = recorder_factory(store_routes({"/3/26/143/": [REAL_PAGE]}))
    with rec.client() as client:
        listings = list(VtexConnector(client).fetch(STORE))

    assert len(listings) == 3
    first = listings[0]
    assert first.external_id == "112564"
    assert first.title == "REDRAGON MOUSE GAMER GRIFFIN M607 BLACK RGB 7200 DPI ALAMBRICO"
    assert first.brand == "REDRAGON"
    assert first.price_clp == 11990 and type(first.price_clp) is int
    assert first.available is True
    assert first.url == "https://www.casaroyal.cl/redragon-mouse-gamer-griffin-m607-black-rgb-7200-dpi-alambrico-/p"
    assert first.image_url.startswith("https://casaroyal.vteximg.com.br/")
    assert first.store_category == "/Entretención/Gamer/Mouse y Teclados/"
    assert [l.price_clp for l in listings] == [11990, 13990, 52990]


def test_short_page_ends_category_without_extra_request(recorder_factory):
    rec = recorder_factory(store_routes({"/3/26/143/": [REAL_PAGE]}))
    with rec.client() as client:
        list(VtexConnector(client).fetch(STORE))
    assert rec.paths() == ["/robots.txt", "/api/catalog_system/pub/products/search"]


def test_paginates_full_pages_and_dedupes_across_categories(recorder_factory):
    page1 = as_json([synthetic_product(i) for i in range(PAGE_SIZE)])
    page2 = as_json([synthetic_product(i) for i in range(PAGE_SIZE, PAGE_SIZE + 10)])
    other = as_json([synthetic_product(0), synthetic_product(999)])  # 0 repeats from the first category
    store = StoreConfig(**{**STORE.__dict__, "categories": ("/a/", "/b/")})
    rec = recorder_factory(store_routes({"/a/": [page1, page2], "/b/": [other]}))
    with rec.client(pause_seconds=0) as client:
        listings = list(VtexConnector(client).fetch(store))

    ids = [l.external_id for l in listings]
    assert len(ids) == PAGE_SIZE + 11
    assert len(set(ids)) == len(ids)
    froms = [r.url.params["_from"] for r in rec.requests if r.url.path != "/robots.txt"]
    assert froms == ["0", "50", "0"]


@pytest.mark.parametrize(
    "kwargs",
    [{"price": "0"}, {"price": None}, {"quantity": 0}, {"available": False}],
)
def test_zero_price_or_no_stock_gives_no_price(kwargs):
    [listing] = parse_product(synthetic_product(1, **kwargs), HOST)
    assert listing.price_clp is None
    assert listing.available is False


def test_prices_from_json_never_become_float(recorder_factory):
    rec = recorder_factory(store_routes({"/3/26/143/": [as_json([synthetic_product(1, price="11990.0")])]}))
    with rec.client(pause_seconds=0) as client:
        [listing] = list(VtexConnector(client).fetch(STORE))
    assert listing.price_clp == 11990 and type(listing.price_clp) is int


def test_items_with_bad_links_or_missing_ids_are_skipped():
    foreign = synthetic_product(1, link="https://otro-sitio.example/p")
    insecure = synthetic_product(2, link="http://www.casaroyal.cl/p")
    no_id = synthetic_product(3)
    no_id["items"][0]["itemId"] = None
    good = synthetic_product(4)
    parsed = [l for p in [foreign, insecure, no_id, good] for l in parse_product(p, HOST)]
    assert [l.external_id for l in parsed] == ["4"]


def test_garbage_items_do_not_break_parsing():
    assert parse_product("not a dict", HOST) == []
    assert parse_product({"link": "https://www.casaroyal.cl/x/p", "items": ["bad", None]}, HOST) == []


def test_uses_default_seller():
    product = synthetic_product(1)
    product["items"][0]["sellers"] = [
        {"sellerDefault": False, "commertialOffer": {"Price": Decimal("1000"), "AvailableQuantity": 5, "IsAvailable": True}},
        {"sellerDefault": True, "commertialOffer": {"Price": Decimal("2000"), "AvailableQuantity": 5, "IsAvailable": True}},
    ]
    [listing] = parse_product(product, HOST)
    assert listing.price_clp == 2000


def test_non_json_or_unexpected_shape_is_a_fetch_error(recorder_factory):
    for body in ["<html>no</html>", '{"error": "x"}']:
        rec = recorder_factory(store_routes({"/3/26/143/": [body]}))
        with rec.client(pause_seconds=0) as client:
            with pytest.raises(FetchError):
                list(VtexConnector(client).fetch(STORE))


def test_same_connector_parses_a_second_real_vtex_store():
    products = json.loads(fixture_text("vtex/audiomusica_audifonos_page1.json"), parse_float=Decimal)
    listings = [l for p in products for l in parse_product(p, "www.audiomusica.com")]
    assert [l.model_hint for l in listings] == ["BH470", "HDJ-CUE 1", "ATH-M40X"]
    assert all(l.url.startswith("https://www.audiomusica.com/") for l in listings)
    assert all(l.price_clp is None or (type(l.price_clp) is int and l.price_clp > 0) for l in listings)
    assert any(l.available for l in listings)
