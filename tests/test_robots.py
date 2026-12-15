from app.robots import parse_robots
from tests.conftest import fixture_text

SEARCH = "/api/catalog_system/pub/products/search?fq=C%3A%2F3%2F26%2F143%2F&_from=0&_to=49"


def test_real_casaroyal_robots_allows_catalog_api():
    rules = parse_robots(fixture_text("vtex/casaroyal_robots.txt"), "ComparadorPreciosCL")
    assert rules.can_fetch(SEARCH)
    assert not rules.can_fetch("/checkout/cart")
    assert not rules.can_fetch("/busca/?ft=mouse")


def test_wildcards_and_end_anchor():
    rules = parse_robots("User-agent: *\nDisallow: /*?order=\nDisallow: /*.json$\n", "Bot")
    assert not rules.can_fetch("/audio?order=price")
    assert not rules.can_fetch("/products.json")
    assert rules.can_fetch("/products.json?limit=250")
    assert rules.can_fetch("/audio")


def test_longest_match_wins_and_allow_wins_ties():
    rules = parse_robots("User-agent: *\nDisallow: /api/\nAllow: /api/catalog_system/pub/\n", "Bot")
    assert rules.can_fetch("/api/catalog_system/pub/products/search")
    assert not rules.can_fetch("/api/private")
    tie = parse_robots("User-agent: *\nDisallow: /a\nAllow: /a\n", "Bot")
    assert tie.can_fetch("/a")


def test_specific_group_overrides_star_group():
    text = "User-agent: *\nAllow: /\n\nUser-agent: ComparadorPreciosCL\nDisallow: /\n"
    assert not parse_robots(text, "ComparadorPreciosCL").can_fetch("/api/x")
    assert parse_robots(text, "OtherBot").can_fetch("/api/x")


def test_empty_disallow_allows_everything_and_crawl_delay_is_read():
    rules = parse_robots("User-agent: *\nDisallow:\nCrawl-delay: 5\n", "Bot")
    assert rules.can_fetch("/anything")
    assert rules.crawl_delay == 5.0
