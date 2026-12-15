from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.catalog import Filters, apply_filters, load_cards
from app.categories import Rule
from app.charts import history_svg
from app.connectors.base import RawListing
from app.db_session import get_db
from app.formatting import clp, local_time
from app.ingest import refresh_store
from app.main import app
from app.models import Listing, Store
from app.store_config import StoreConfig
from app.web import parse_price

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
T1 = T0 + timedelta(hours=6)
RULES = [Rule(category="mouse", title_any=("mouse",)), Rule(category="audio", title_any=("audifonos",))]


def cfg(slug, name=None, is_demo=False):
    return StoreConfig(slug=slug, name=name or slug.title(), platform="vtex", base_url=f"https://{slug}.example",
                       categories=("/1/",), is_demo=is_demo)


def raw(external_id, title, price, brand="Logitech", available=True, store="tienda-a"):
    return RawListing(external_id=external_id, title=title, url=f"https://{store}.example/{external_id}/p",
                      brand=brand, price_clp=price if available else None, available=available,
                      image_url=f"https://{store}.example/{external_id}.jpg")


class Fixed:
    def __init__(self, *runs):
        self.runs = list(runs)

    def fetch(self, store):
        return iter(self.runs.pop(0))


@pytest.fixture
def client(session_factory):
    def override():
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_db] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def catalog(session_factory):
    """Two stores. The G305 is sold by both and drops in store A on the second reading."""
    a = Fixed(
        [raw("a1", "Mouse Logitech G305 Negro", 49990), raw("a2", "Audífonos JBL Tune 520BT Negro", 39990, "JBL"),
         raw("a3", "Mouse Logitech G502 HERO Negro", 59990, available=False)],
        [raw("a1", "Mouse Logitech G305 Negro", 44990), raw("a2", "Audífonos JBL Tune 520BT Negro", 39990, "JBL"),
         raw("a3", "Mouse Logitech G502 HERO Negro", 59990, available=False)],
    )
    b = Fixed([raw("b1", "Mouse Gamer Logitech G305 Negro", 46990, store="tienda-b")])
    refresh_store(session_factory, cfg("tienda-a", "Tienda A"), a, RULES, now=T0)
    refresh_store(session_factory, cfg("tienda-a", "Tienda A"), a, RULES, now=T1)
    refresh_store(session_factory, cfg("tienda-b", "Tienda B"), b, RULES, now=T0)
    return session_factory


def product_id(session_factory, external_id):
    with session_factory() as s:
        return s.scalar(select(Listing.product_id).where(Listing.external_id == external_id))


# --- formatting -------------------------------------------------------------

def test_clp_uses_dots_as_thousands_separator():
    assert clp(46990) == "$46.990"
    assert clp(1299990) == "$1.299.990"
    assert clp(None) == "—"


def test_times_are_shown_in_santiago():
    # 03:52 UTC on 15 Dec is 00:52 in Santiago (summer time, UTC-3).
    assert local_time(datetime(2026, 12, 15, 3, 52, tzinfo=timezone.utc)) == "15-12-2026 00:52"
    # In July Santiago is UTC-4.
    assert local_time(datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)) == "01-07-2026 08:00"


@pytest.mark.parametrize(
    ("text", "expected"),
    [("20000", 20000), ("20.000", 20000), ("$20.000", 20000), ("", None), ("abc", None), (None, None),
     ("9999999999", None)],
)
def test_price_filter_input_is_parsed_leniently(text, expected):
    assert parse_price(text) == expected


# --- catalog queries ----------------------------------------------------------

def test_current_price_previous_price_and_drop(catalog):
    with catalog() as s:
        cards = {c.name: c for c in load_cards(s)}
    g305 = next(c for c in cards.values() if any(o.title.endswith("G305 Negro") for o in c.offers))
    assert g305.store_count == 2
    by_store = {o.store_slug: o for o in g305.offers}
    assert (by_store["tienda-a"].price, by_store["tienda-a"].previous) == (44990, 49990)
    assert by_store["tienda-a"].drop_pct == 10
    assert by_store["tienda-b"].drop_pct is None
    assert g305.best().store_slug == "tienda-a"


def test_unchanged_price_is_not_a_drop(catalog):
    with catalog() as s:
        jbl = next(c for c in load_cards(s) if c.brand == "JBL")
    assert jbl.drop_pct is None


def test_out_of_stock_is_hidden_unless_asked_and_never_has_a_price(catalog):
    with catalog() as s:
        cards = load_cards(s)
    names = lambda f: {c.name for c in apply_filters(cards, f)}  # noqa: E731
    assert not any("G502" in n for n in names(Filters()))
    shown = [c for c in apply_filters(cards, Filters(include_unavailable=True)) if "G502" in c.name]
    assert len(shown) == 1 and shown[0].best() is None
    # A price filter never matches a product without price.
    assert not any("G502" in n for n in names(Filters(include_unavailable=True, max_price=100000)))


def test_filters_by_category_query_store_and_price(catalog):
    with catalog() as s:
        cards = load_cards(s)
    assert {c.category for c in apply_filters(cards, Filters(category="audio"))} == {"audio"}
    assert [c.brand for c in apply_filters(cards, Filters(q="jbl"))] == ["JBL"]
    assert len(apply_filters(cards, Filters(q="g305 negro"))) == 1
    assert apply_filters(cards, Filters(q="audifonos")) == apply_filters(cards, Filters(q="Audífonos"))
    only_b = apply_filters(cards, Filters(stores=frozenset({"tienda-b"})))
    assert [c.best(only_b and {"tienda-b"}).price for c in only_b] == [46990]
    assert [c.brand for c in apply_filters(cards, Filters(min_price=40000))] == ["Logitech"]
    assert [c.brand for c in apply_filters(cards, Filters(max_price=40000))] == ["JBL"]


def test_sorting(catalog):
    with catalog() as s:
        cards = load_cards(s)
    prices = lambda sort: [c.best().price for c in apply_filters(cards, Filters(sort=sort))]  # noqa: E731
    assert prices("precio") == [39990, 44990]
    assert prices("precio_desc") == [44990, 39990]
    assert apply_filters(cards, Filters(sort="baja"))[0].drop_pct == 10


# --- pages --------------------------------------------------------------------

def test_home_lists_products_with_best_price(catalog, client):
    page = client.get("/")
    assert page.status_code == 200
    assert "$44.990" in page.text and "en 2 tiendas" in page.text
    assert "▼ 10%" in page.text
    assert "$59.990" not in page.text  # out of stock price is never shown


def test_home_filters_from_query_string(catalog, client):
    results = client.get("/", params={"categoria": "audio"}).text.split('class="summary"')[1]
    assert "Tune 520BT" in results and "G305" not in results
    page = client.get("/", params={"q": "zzz-no-existe"})
    assert "No hay productos" in page.text
    # Unknown values are ignored instead of failing.
    assert client.get("/", params={"categoria": "<x>", "orden": "x", "tienda": "nope", "pagina": "99"}).status_code == 200


def test_product_page_shows_offers_history_and_lowest_price(catalog, client):
    page = client.get(f"/producto/{product_id(catalog, 'a1')}")
    assert page.status_code == 200
    text = page.text
    assert "Tienda A" in text and "Tienda B" in text
    assert 'href="https://tienda-a.example/a1/p"' in text
    assert "Precio más bajo registrado: <strong>$44.990</strong> en Tienda A" in text
    assert "15-12-2026 15:00" in text  # T1 (18:00 UTC) in Santiago time
    assert "<svg" in text and "Historial de precios" in text


def test_unknown_product_is_404(client, session_factory):
    assert client.get("/producto/123456").status_code == 404


def test_store_content_is_escaped(session_factory, client):
    evil = Fixed([raw("x1", 'Mouse <script>alert(1)</script> "G305"', 9990, brand="<b>Marca</b>")])
    refresh_store(session_factory, cfg("tienda-a", "Tienda A"), evil, RULES, now=T0)
    home = client.get("/").text
    product = client.get(f"/producto/{product_id(session_factory, 'x1')}").text
    for text in (home, product):
        assert "<script>alert" not in text and "<b>Marca</b>" not in text
        assert "&lt;script&gt;" in text


def test_pages_forbid_scripts(client, session_factory):
    csp = client.get("/").headers["content-security-policy"]
    assert "script-src 'none'" in csp


def test_demo_store_is_marked(session_factory, client):
    refresh_store(session_factory, cfg("demo", "Tienda Demo", is_demo=True), Fixed([raw("d1", "Mouse Demo D100", 9990, store="demo")]),
                  RULES, now=T0)
    assert "DEMO" in client.get("/").text
    page = client.get(f"/producto/{product_id(session_factory, 'd1')}").text
    assert "Sus precios no son reales" in page


def test_store_with_problems_is_announced(catalog, client):
    with catalog() as s:
        s.scalar(select(Store).where(Store.slug == "tienda-b")).consecutive_failures = 3
        s.commit()
    assert "Con problemas:</strong>\n      Tienda B" in client.get("/").text


# --- chart --------------------------------------------------------------------

def test_chart_needs_two_dates():
    assert history_svg({"A": [(T0, 1000)]}, {"A": 1}) is None


def test_chart_escapes_names_and_keeps_end_labels_apart():
    svg = history_svg(
        {"<A>": [(T0, 10000), (T1, 9000)], "B": [(T0, 9010), (T1, 9005)]},
        {"<A>": 1, "B": 2},
    )
    assert "<A>" not in svg and "&lt;A&gt;" in svg
    import re
    label_ys = [float(y) for y in re.findall(r'<text class="label" x="[\d.]+" y="([\d.]+)"', svg)]
    assert len(label_ys) == 2 and abs(label_ys[0] - label_ys[1]) >= 14


def test_chart_axis_shows_hours_when_readings_are_from_the_same_day():
    svg = history_svg({"A": [(T0, 1000), (T0 + timedelta(hours=1), 900)]}, {"A": 1})
    # 12:00 and 13:00 UTC are 09:00 and 10:00 in Santiago.
    assert "15-12 09:00" in svg and "15-12 10:00" in svg


def test_chart_axis_shows_only_dates_for_long_ranges():
    svg = history_svg({"A": [(T0, 1000), (T0 + timedelta(days=5), 900)]}, {"A": 1})
    assert ">15-12<" in svg and ">20-12<" in svg


def test_https_responses_tell_browsers_to_keep_using_https():
    from app.main import app as main_app

    secure = TestClient(main_app, base_url="https://testserver").get("/static/style.css")
    assert secure.headers["strict-transport-security"] == "max-age=31536000"
    plain = TestClient(main_app).get("/static/style.css")  # local http: no HSTS
    assert "strict-transport-security" not in plain.headers


def test_api_schema_is_not_published():
    from app.main import app as main_app

    client = TestClient(main_app)
    for path in ("/openapi.json", "/docs", "/redoc"):
        assert client.get(path).status_code == 404
