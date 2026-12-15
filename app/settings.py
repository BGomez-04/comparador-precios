import os
from dataclasses import dataclass, field

DEFAULT_USER_AGENT = "ComparadorPreciosCL/0.1 (proyecto personal de portafolio)"


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    user_agent: str
    request_pause_seconds: float
    stores_file: str
    categories_file: str
    refresh_interval_hours: float = 6
    # Secrets: never printed (repr=False) and only read from the environment (.env).
    admin_key: str = field(default="", repr=False)
    telegram_bot_token: str = field(default="", repr=False)
    telegram_chat_id: str = field(default="", repr=False)
    cookie_secure: bool = False
    # Address of this site, for links in demo alerts (the demo store has no real site).
    public_base_url: str = "http://127.0.0.1:8000"


def get_settings() -> Settings:
    return Settings(
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql+psycopg://precios:precios_local@localhost:5432/precios"
        ),
        user_agent=os.environ.get("USER_AGENT", DEFAULT_USER_AGENT),
        request_pause_seconds=float(os.environ.get("REQUEST_PAUSE_SECONDS", "2")),
        stores_file=os.environ.get("STORES_FILE", "config/stores.toml"),
        categories_file=os.environ.get("CATEGORIES_FILE", "config/categories.toml"),
        refresh_interval_hours=float(os.environ.get("REFRESH_INTERVAL_HOURS", "6")),
        admin_key=os.environ.get("ADMIN_KEY", ""),
        telegram_bot_token=os.environ.get("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID", ""),
        cookie_secure=os.environ.get("COOKIE_SECURE", "").lower() in ("1", "true", "yes"),
        public_base_url=os.environ.get("PUBLIC_BASE_URL", "http://127.0.0.1:8000").rstrip("/"),
    )
