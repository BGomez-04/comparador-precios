"""Scheduled refresh for hosting without a paid worker: a protected endpoint starts one update."""

import threading
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import tasks
from app.admin import AdminAuth
from app.db import utcnow
from app.db_session import get_db
from app.main import app
from app.models import FetchRun, Store
from app.web import get_auth

KEY = "clave-de-prueba-larga"


@pytest.fixture
def runs(monkeypatch, session_factory):
    """Replace the real update (network) with a recorder; run it synchronously."""
    calls = []
    monkeypatch.setattr(tasks, "_run_update", lambda factory: calls.append(factory))
    monkeypatch.setattr(tasks, "_start", lambda target: target())
    monkeypatch.setattr(tasks, "_session_factory", lambda: session_factory)
    return calls


@pytest.fixture
def client(session_factory):
    def override_db():
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_auth] = lambda: AdminAuth(KEY, secure_cookie=False)
    yield TestClient(app)
    app.dependency_overrides.clear()


def bearer(key=KEY):
    return {"Authorization": f"Bearer {key}"}


def test_needs_the_admin_key(client, runs):
    assert client.post("/tareas/actualizar").status_code == 401
    assert client.post("/tareas/actualizar", headers=bearer("mala")).status_code == 401
    assert client.post("/tareas/actualizar", headers={"Authorization": KEY}).status_code == 401
    assert runs == []


def test_disabled_without_admin_key(session_factory, runs):
    app.dependency_overrides[get_auth] = lambda: AdminAuth("", secure_cookie=False)
    try:
        assert TestClient(app).post("/tareas/actualizar", headers=bearer("")).status_code == 401
    finally:
        app.dependency_overrides.clear()
    assert runs == []


def test_starts_one_update(client, runs):
    response = client.post("/tareas/actualizar", headers=bearer())
    assert response.status_code == 202 and response.json() == {"estado": "iniciada"}
    assert len(runs) == 1


def test_skips_when_the_last_update_is_recent(client, runs, session_factory):
    with session_factory() as s:
        store = Store(slug="x", name="X", platform="vtex", base_url="https://x.example", consecutive_failures=0)
        s.add(store)
        s.flush()
        now = utcnow()
        s.add(FetchRun(store_id=store.id, started_at=now - timedelta(minutes=30), finished_at=now, ok=True))
        s.commit()
    response = client.post("/tareas/actualizar", headers=bearer())
    assert response.status_code == 200 and response.json()["estado"] == "reciente"
    assert runs == []


def test_only_one_update_at_a_time(client, runs):
    assert tasks._lock.acquire(blocking=False)
    try:
        response = client.post("/tareas/actualizar", headers=bearer())
        assert response.status_code == 409 and response.json() == {"estado": "en curso"}
    finally:
        tasks._lock.release()
    assert runs == []


def test_lock_is_released_even_if_the_update_fails(monkeypatch, session_factory):
    def boom(factory):
        raise RuntimeError("falló")

    monkeypatch.setattr(tasks, "_run_update", boom)
    monkeypatch.setattr(tasks, "_start", lambda target: target())
    monkeypatch.setattr(tasks, "_session_factory", lambda: session_factory)
    assert tasks.start_update() == "iniciada"
    assert not tasks._lock.locked()


def test_admin_page_button_uses_the_same_task(client, runs):
    client.post("/admin", data={"key": KEY})
    import re

    csrf = re.search(r'name="csrf" value="([0-9a-f]+)"', client.get("/admin").text).group(1)
    page = client.post("/admin/actualizar", data={"csrf": csrf})
    assert "Actualización iniciada" in page.text
    assert len(runs) == 1
    assert client.post("/admin/actualizar", data={"csrf": "x"}).status_code == 403


def test_real_thread_start_is_a_daemon(monkeypatch):
    started = []
    monkeypatch.setattr(threading.Thread, "start", lambda self: started.append(self.daemon))
    tasks._start(lambda: None)
    assert started == [True]


def test_a_demo_action_does_not_count_as_a_recent_update(client, runs, session_factory):
    # Bug found on Render: resetting the demo saved a fetch run for the demo store,
    # and the real update was skipped as "reciente".
    with session_factory() as s:
        demo = Store(slug="demo", name="Tienda Demo", platform="shopify",
                     base_url="https://demo.preciostech.invalid", is_demo=True, consecutive_failures=0)
        s.add(demo)
        s.flush()
        now = utcnow()
        s.add(FetchRun(store_id=demo.id, started_at=now - timedelta(minutes=5), finished_at=now, ok=True))
        s.commit()
    response = client.post("/tareas/actualizar", headers=bearer())
    assert response.status_code == 202 and response.json() == {"estado": "iniciada"}
    assert len(runs) == 1
