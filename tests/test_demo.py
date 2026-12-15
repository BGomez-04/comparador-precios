"""Demo store: read through the real Shopify connector, always marked, exactly one alert per drop."""

import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.admin import AdminAuth
from app.categories import load_rules
from app.connectors.shopify import parse_product
from app.db_session import get_db
from app.demo import DEMO_HOST, DemoTransport, ensure_seed, products_json, refresh_demo
from app.ingest import refresh_all
from app.main import app
from app.models import Alert, DemoProduct, Listing, Product, Store
from app.store_config import StoreConfig, load_store_configs
from app.web import DemoEnv, get_auth, get_demo_env

KEY = "clave-de-prueba-larga"
DEMO = StoreConfig("demo", "Tienda Demo", "shopify", f"https://{DEMO_HOST}", is_demo=True)
RULES = load_rules("config/categories.toml")


class Inbox:
    def __init__(self):
        self.messages = []

    def __call__(self, text):
        self.messages.append(text)


@pytest.fixture
def inbox():
    return Inbox()


@pytest.fixture
def client(session_factory, inbox):
    def override_db():
        with session_factory() as s:
            yield s

    auth = AdminAuth(KEY, secure_cookie=False)
    env = DemoEnv(cfg=DEMO, rules=RULES, send=inbox, user_agent="TestAgent/1.0", demo_url="http://testserver/demo")
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_auth] = lambda: auth
    app.dependency_overrides[get_demo_env] = lambda: env
    yield TestClient(app)
    app.dependency_overrides.clear()


def login(client):
    client.post("/admin", data={"key": KEY, "next": "/demo"})
    return re.search(r'name="csrf" value="([0-9a-f]+)"', client.get("/demo").text).group(1)


def demo_product(session_factory, handle):
    with session_factory() as s:
        demo = s.scalar(select(DemoProduct).where(DemoProduct.handle == handle))
        product_id = s.scalar(select(Listing.product_id).where(Listing.external_id == str(demo.variant_id)))
        return demo.id, product_id


def alerts(session_factory):
    with session_factory() as s:
        return s.scalars(select(Alert).order_by(Alert.id)).all()


# --- read like a real store ---------------------------------------------------------------

def test_config_has_a_demo_store_on_the_reserved_host():
    [demo] = [c for c in load_store_configs("config/stores.toml") if c.is_demo]
    assert demo.platform == "shopify" and demo.host == DEMO_HOST and DEMO_HOST.endswith(".invalid")


def test_demo_catalog_is_valid_shopify_json(session_factory):
    with session_factory() as s:
        ensure_seed(s)
        body = json.loads(json.dumps(products_json(s, 1)))
        assert products_json(s, 2) == {"products": []}
    listings = [l for p in body["products"] for l in parse_product(p, DEMO)]
    assert len(listings) == 4
    assert all(l.brand == "DemoTech" and type(l.price_clp) is int and l.url.startswith(f"https://{DEMO_HOST}/")
               for l in listings)


def test_demo_goes_through_robots_and_products_json(session_factory):
    seen = []
    transport = DemoTransport(session_factory)

    class Spy(httpx.BaseTransport):
        def handle_request(self, request):
            seen.append(request.url.path)
            return transport.handle_request(request)

    from app.connectors.shopify import ShopifyConnector
    from app.http import PoliteClient

    with PoliteClient("TestAgent/1.0", pause_seconds=0, transport=Spy()) as client:
        listings = list(ShopifyConnector(client).fetch(DEMO))
    assert seen == ["/robots.txt", "/products.json"]
    assert len(listings) == 4


def test_demo_transport_answers_only_the_demo_host(session_factory):
    transport = DemoTransport(session_factory)
    response = transport.handle_request(httpx.Request("GET", "https://www.casaroyal.cl/products.json"))
    assert response.status_code == 404


def test_demo_store_never_falls_back_to_the_network_connector(session_factory):
    class Network:
        def fetch(self, store):
            raise AssertionError("demo must not use the shared network connector")

    [result] = refresh_all(session_factory, [DEMO], {"shopify": Network()})
    assert not result.ok


def test_demo_products_are_classified_marked_and_never_grouped_with_real_ones(session_factory, inbox):
    refresh_demo(session_factory, DEMO, RULES, inbox, "TestAgent/1.0")
    with session_factory() as s:
        assert s.scalar(select(Store).where(Store.slug == "demo")).is_demo
        categories = {l.title: l.category for l in s.scalars(select(Listing))}
        assert sorted(categories.values()) == ["audio", "monitores", "mouse", "teclados"]
        assert all("DemoTech" in p.name for p in s.scalars(select(Product)))


# --- the demo scenario through the web ------------------------------------------------------

def test_demo_drop_produces_exactly_one_alert(client, session_factory, inbox):
    csrf = login(client)
    client.post("/demo-restablecer", data={"csrf": csrf})  # first read of the demo store
    demo_id, product_id = demo_product(session_factory, "demotech-mouse-dm305")
    client.post(f"/favoritos/{product_id}", data={"csrf": csrf})

    page = client.post(f"/demo/{demo_id}", data={"csrf": csrf, "precio": "22.490", "disponible": "si"})
    assert "Avisos nuevos: <strong>1</strong>" in page.text
    assert len(alerts(session_factory)) == 1
    [message] = inbox.messages
    assert message.startswith("[DEMO]")
    assert "$24.990 → $22.490 (-10%)" in message and "http://testserver/demo" in message

    # Same price again, and a further small drop (-2%): no new alert.
    client.post(f"/demo/{demo_id}", data={"csrf": csrf, "precio": "22490", "disponible": "si"})
    client.post(f"/demo/{demo_id}", data={"csrf": csrf, "precio": "22000", "disponible": "si"})
    assert len(alerts(session_factory)) == 1 and len(inbox.messages) == 1


def test_out_of_stock_in_the_demo_is_not_an_alert(client, session_factory, inbox):
    csrf = login(client)
    client.post("/demo-restablecer", data={"csrf": csrf})
    demo_id, product_id = demo_product(session_factory, "demotech-mouse-dm305")
    client.post(f"/favoritos/{product_id}", data={"csrf": csrf})
    client.post(f"/demo/{demo_id}", data={"csrf": csrf, "precio": "1000"})  # no "disponible": out of stock
    assert alerts(session_factory) == [] and inbox.messages == []


def test_reset_lets_the_demo_be_repeated(client, session_factory, inbox):
    csrf = login(client)
    client.post("/demo-restablecer", data={"csrf": csrf})
    demo_id, product_id = demo_product(session_factory, "demotech-mouse-dm305")
    client.post(f"/favoritos/{product_id}", data={"csrf": csrf, "objetivo": "23.000"})
    client.post(f"/demo/{demo_id}", data={"csrf": csrf, "precio": "22490", "disponible": "si"})
    client.post("/demo-restablecer", data={"csrf": csrf})
    assert len(inbox.messages) == 1  # going back up is not an alert
    client.post(f"/demo/{demo_id}", data={"csrf": csrf, "precio": "22490", "disponible": "si"})
    assert len(inbox.messages) == 2
    assert "Llegó a tu precio objetivo de $23.000" in inbox.messages[1]


def test_changing_demo_prices_needs_the_key(client, session_factory, inbox):
    client.get("/demo")  # seeds the demo catalog
    demo_id, _ = demo_product(session_factory, "demotech-mouse-dm305")
    assert client.post(f"/demo/{demo_id}", data={"csrf": "", "precio": "1000"}).status_code == 403
    assert client.post("/demo-restablecer", data={"csrf": ""}).status_code == 403
    with session_factory() as s:
        assert s.get(DemoProduct, demo_id).price == 24_990
    assert "Guardar y actualizar" not in client.get("/demo").text


def test_invalid_demo_price_is_rejected(client, session_factory):
    csrf = login(client)
    demo_id, _ = demo_product(session_factory, "demotech-mouse-dm305")
    for bad in ("0", "abc", "", "999999999"):
        page = client.post(f"/demo/{demo_id}", data={"csrf": csrf, "precio": bad, "disponible": "si"})
        assert "Precio no válido" in page.text
    with session_factory() as s:
        assert s.get(DemoProduct, demo_id).price == 24_990


def test_demo_is_marked_everywhere(client, session_factory, inbox):
    csrf = login(client)
    client.post("/demo-restablecer", data={"csrf": csrf})
    _, product_id = demo_product(session_factory, "demotech-mouse-dm305")
    home = client.get("/", params={"q": "demotech"}).text
    assert home.count('class="badge demo">DEMO') >= 4
    product = client.get(f"/producto/{product_id}").text
    assert "Sus precios no son reales" in product and 'href="/demo">Ver en la demo' in product
    assert DEMO_HOST not in product  # the fictitious address is never offered as a link
