import os
from dataclasses import dataclass

DEFAULT_USER_AGENT = "ComparadorPreciosCL/0.1 (proyecto personal de portafolio)"


@dataclass(frozen=True)
class Settings:
    database_url: str
    user_agent: str
    request_pause_seconds: float
    stores_file: str
    categories_file: str


def get_settings() -> Settings:
    return Settings(
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql+psycopg://precios:precios_local@localhost:5432/precios"
        ),
        user_agent=os.environ.get("USER_AGENT", DEFAULT_USER_AGENT),
        request_pause_seconds=float(os.environ.get("REQUEST_PAUSE_SECONDS", "2")),
        stores_file=os.environ.get("STORES_FILE", "config/stores.toml"),
        categories_file=os.environ.get("CATEGORIES_FILE", "config/categories.toml"),
    )
