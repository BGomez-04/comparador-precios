from pathlib import Path

import pytest

from app.store_config import StoreConfigError, load_store_configs, parse_store_configs

ROOT = Path(__file__).parent.parent


def test_project_store_file_is_valid():
    configs = load_store_configs(str(ROOT / "config" / "stores.toml"))
    assert "casaroyal" in [c.slug for c in configs]
    casaroyal = next(c for c in configs if c.slug == "casaroyal")
    assert casaroyal.platform == "vtex" and casaroyal.host == "www.casaroyal.cl"
    assert casaroyal.categories


@pytest.mark.parametrize(
    "entry, message",
    [
        ({"platform": "magento"}, "plataforma"),
        ({"base_url": "http://x.example"}, "https"),
        ({"categories": []}, "categories"),
    ],
)
def test_invalid_entries_are_rejected(entry, message):
    base = {"slug": "s", "name": "S", "platform": "vtex", "base_url": "https://x.example", "categories": ["/1/"]}
    with pytest.raises(StoreConfigError, match=message):
        parse_store_configs({"store": [{**base, **entry}]})


def test_duplicate_slugs_are_rejected():
    entry = {"slug": "s", "name": "S", "platform": "shopify", "base_url": "https://x.example"}
    with pytest.raises(StoreConfigError, match="repetido"):
        parse_store_configs({"store": [entry, entry]})
