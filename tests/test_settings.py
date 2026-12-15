"""Settings for running on Render as well as locally."""

import pytest

from app.settings import get_settings, normalize_database_url


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgres://u:p@h:5432/db", "postgresql+psycopg://u:p@h:5432/db"),
        ("postgresql://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
        ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ],
)
def test_database_url_from_render_uses_psycopg3(given, expected):
    assert normalize_database_url(given) == expected


def test_public_url_defaults_to_render_address(monkeypatch):
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://precios.onrender.com")
    assert get_settings().public_base_url == "https://precios.onrender.com"
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://otro.example/")
    assert get_settings().public_base_url == "https://otro.example"


def test_render_database_url_is_accepted(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@h/db")
    assert get_settings().database_url == "postgresql+psycopg://u:p@h/db"
