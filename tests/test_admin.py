"""Every write of the site needs the admin key; reading stays public."""

import re
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.admin import MAX_FAILURES, AdminAuth, LoginLimiter, cookie_is_valid, make_cookie
from app.connectors.base import RawListing
from app.db_session import get_db
from app.ingest import refresh_store
from app.main import app
from app.models import Favorite, Listing
from app.store_config import StoreConfig
from app.web import get_auth

KEY = "clave-de-prueba-larga"
T0 = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


class One:
    def fetch(self, store):
        yield RawListing("g305", "Mouse Logitech G305 Negro", "https://tienda.example/g305/p",
                         brand="Logitech", price_clp=50_000, available=True)


def make_client(session_factory, key=KEY):
    def override_db():
        with session_factory() as s:
            yield s

    auth = AdminAuth(key, secure_cookie=False)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_auth] = lambda: auth
    return TestClient(app, base_url="http://testserver")


@pytest.fixture
def product_id(session_factory):
    cfg = StoreConfig("tienda", "Tienda", "vtex", "https://tienda.example", ("/1/",))
    refresh_store(session_factory, cfg, One(), now=T0)
    with session_factory() as s:
        return s.scalar(select(Listing.product_id))


@pytest.fixture
def client(session_factory):
    yield make_client(session_factory)
    app.dependency_overrides.clear()


def login(client, key=KEY):
    return client.post("/admin", data={"key": key, "next": "/favoritos"}, follow_redirects=False)


def csrf_of(client, path):
    match = re.search(r'name="csrf" value="([0-9a-f]+)"', client.get(path).text)
    return match.group(1) if match else ""


def favorites(session_factory):
    with session_factory() as s:
        return s.scalars(select(Favorite)).all()


# --- cookie --------------------------------------------------------------------------

def test_cookie_is_signed_and_expires():
    cookie = make_cookie(KEY, now=1000)
    assert cookie_is_valid(KEY, cookie, now=1001)
    assert not cookie_is_valid("otra-clave", cookie, now=1001)
    assert not cookie_is_valid(KEY, cookie, now=1000 + 31 * 24 * 3600)
    expires, nonce, sig = cookie.split(".")
    assert not cookie_is_valid(KEY, f"{int(expires) + 999}.{nonce}.{sig}", now=1001)
    assert not cookie_is_valid(KEY, "basura", now=1001)
    assert not cookie_is_valid("", cookie, now=1001)


def test_limiter_blocks_after_repeated_failures():
    t = [0.0]
    limiter = LoginLimiter(clock=lambda: t[0])
    for _ in range(MAX_FAILURES):
        limiter.failed()
    assert limiter.blocked()
    t[0] += 16 * 60
    assert not limiter.blocked()


# --- login ------------------------------------------------------------------------------

def test_wrong_key_is_refused_and_right_key_logs_in(client, product_id):
    response = login(client, "mala")
    assert response.status_code == 303 and "error=clave" in response.headers["location"]
    assert "admin" not in client.cookies
    response = login(client)
    assert response.status_code == 303 and response.headers["location"] == "/favoritos"
    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "samesite=strict" in set_cookie
    assert "Salir" in client.get("/").text


def test_login_cannot_redirect_to_another_site(client):
    for target in ("https://evil.example/", "//evil.example/", "/\\evil.example"):
        response = client.post("/admin", data={"key": KEY, "next": target}, follow_redirects=False)
        assert response.headers["location"] == "/"


def test_too_many_wrong_keys_block_even_the_right_one(client):
    for _ in range(MAX_FAILURES):
        login(client, "mala")
    response = login(client)
    assert "error=bloqueado" in response.headers["location"]
    assert "admin" not in client.cookies


def test_without_admin_key_writing_is_disabled(session_factory, product_id):
    client = make_client(session_factory, key="")
    try:
        assert "La escritura está desactivada" in client.get("/admin").text
        login(client, "")
        assert "admin" not in client.cookies
        response = client.post(f"/favoritos/{product_id}", data={"csrf": "x"})
        assert response.status_code == 403
    finally:
        app.dependency_overrides.clear()


# --- favorites ------------------------------------------------------------------------------

def test_reading_is_public_but_marking_needs_the_key(client, session_factory, product_id):
    page = client.get(f"/producto/{product_id}").text
    assert "Ingresa con la clave" in page and "Agregar a favoritos" not in page
    assert client.post(f"/favoritos/{product_id}", data={"csrf": ""}).status_code == 403
    assert client.get("/favoritos").status_code == 200
    assert favorites(session_factory) == []


def test_admin_marks_sets_target_and_removes(client, session_factory, product_id):
    login(client)
    csrf = csrf_of(client, f"/producto/{product_id}")
    assert csrf
    response = client.post(f"/favoritos/{product_id}", data={"csrf": csrf, "objetivo": "$45.000"},
                           follow_redirects=False)
    assert response.status_code == 303
    [fav] = favorites(session_factory)
    assert (fav.reference_price, fav.target_price, fav.target_armed) == (50_000, 45_000, True)
    page = client.get(f"/producto/{product_id}").text
    assert "En favoritos" in page and "$45.000" in page
    assert "Mouse Logitech G305 Negro" in client.get("/favoritos").text

    client.post(f"/favoritos/{product_id}/quitar", data={"csrf": csrf})
    assert favorites(session_factory) == []


def test_write_without_form_token_is_refused_even_with_cookie(client, session_factory, product_id):
    login(client)
    assert client.post(f"/favoritos/{product_id}", data={"csrf": "0" * 64}).status_code == 403
    assert client.post(f"/favoritos/{product_id}", data={}).status_code == 403
    assert favorites(session_factory) == []


def test_write_from_another_origin_is_refused(client, session_factory, product_id):
    login(client)
    csrf = csrf_of(client, f"/producto/{product_id}")
    response = client.post(f"/favoritos/{product_id}", data={"csrf": csrf},
                           headers={"origin": "https://evil.example"})
    assert response.status_code == 403
    assert favorites(session_factory) == []


def test_logout(client, product_id):
    login(client)
    csrf = csrf_of(client, "/")
    client.post("/salir", data={"csrf": csrf})
    assert "Ingresar" in client.get("/").text


def test_unknown_product_is_404_for_admin(client, product_id):
    login(client)
    csrf = csrf_of(client, "/")
    assert client.post("/favoritos/999999", data={"csrf": csrf}).status_code == 404


def test_write_behind_an_https_proxy_accepts_the_public_origin(session_factory, product_id):
    # On Render, TLS ends at the proxy: the app sees http, the browser sends https://<site>.
    client = make_client(session_factory)
    get_auth_override = app.dependency_overrides[get_auth]
    auth = get_auth_override()
    auth.public_origin = "https://precios.onrender.com"
    try:
        login(client)
        csrf = csrf_of(client, f"/producto/{product_id}")
        ok = client.post(f"/favoritos/{product_id}", data={"csrf": csrf},
                         headers={"origin": "https://precios.onrender.com"}, follow_redirects=False)
        assert ok.status_code == 303
        bad = client.post(f"/favoritos/{product_id}", data={"csrf": csrf},
                          headers={"origin": "https://precios.onrender.com.evil.example"})
        assert bad.status_code == 403
    finally:
        app.dependency_overrides.clear()
