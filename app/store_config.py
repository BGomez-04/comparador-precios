"""Store-specific settings live in config/stores.toml, not in the connectors."""

import tomllib
from dataclasses import dataclass
from urllib.parse import urlparse

PLATFORMS = {"vtex", "shopify"}


@dataclass(frozen=True)
class StoreConfig:
    slug: str
    name: str
    platform: str
    base_url: str
    # VTEX category id paths to read, e.g. "/3/26/143/". Unused by Shopify.
    categories: tuple[str, ...] = ()
    # Shopify: keep only products with at least one of these tags (empty = all).
    include_tags: tuple[str, ...] = ()
    # Brand for every product, for single-brand stores whose vendor field is unreliable.
    brand: str | None = None
    is_demo: bool = False

    @property
    def host(self) -> str:
        return urlparse(self.base_url).hostname or ""


class StoreConfigError(ValueError):
    pass


def load_store_configs(path: str) -> list[StoreConfig]:
    with open(path, "rb") as f:
        data = tomllib.load(f)
    return parse_store_configs(data)


def parse_store_configs(data: dict) -> list[StoreConfig]:
    configs = []
    seen = set()
    for entry in data.get("store", []):
        cfg = StoreConfig(
            slug=entry["slug"],
            name=entry["name"],
            platform=entry["platform"],
            base_url=entry["base_url"].rstrip("/"),
            categories=tuple(entry.get("categories", [])),
            include_tags=tuple(entry.get("include_tags", [])),
            brand=entry.get("brand"),
            is_demo=bool(entry.get("is_demo", False)),
        )
        if cfg.platform not in PLATFORMS:
            raise StoreConfigError(f"{cfg.slug}: plataforma desconocida '{cfg.platform}'")
        if urlparse(cfg.base_url).scheme != "https" or not cfg.host:
            raise StoreConfigError(f"{cfg.slug}: base_url debe ser https")
        if cfg.platform == "vtex" and not cfg.categories:
            raise StoreConfigError(f"{cfg.slug}: una tienda VTEX necesita categories")
        if cfg.slug in seen:
            raise StoreConfigError(f"{cfg.slug}: slug repetido")
        seen.add(cfg.slug)
        configs.append(cfg)
    return configs
