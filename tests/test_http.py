import httpx
import pytest

from app.http import FetchError, RobotsDisallowed

URL = "https://shop.example/api/items"


def robots_then(handler, robots="User-agent: *\nAllow: /\n"):
    def route(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        return handler(request)

    return route


def test_sends_identifiable_user_agent_and_pauses_between_requests(recorder_factory):
    rec = recorder_factory(robots_then(lambda r: httpx.Response(200, json=[])))
    with rec.client(pause_seconds=2.0) as client:
        client.get(URL)
        client.get(URL)
    assert all(r.headers["User-Agent"] == "TestAgent/1.0 (tests)" for r in rec.requests)
    assert rec.paths() == ["/robots.txt", "/api/items", "/api/items"]
    # No pause before the very first request to a host, then one before each of the next two.
    assert rec.sleeps == [2.0, 2.0]


def test_retries_server_errors_then_succeeds(recorder_factory):
    answers = iter([httpx.Response(503), httpx.Response(502), httpx.Response(200, json=[])])
    rec = recorder_factory(robots_then(lambda r: next(answers)))
    with rec.client(pause_seconds=0, max_retries=2, backoff_seconds=1.0) as client:
        assert client.get(URL).status_code == 200
    assert rec.paths().count("/api/items") == 3
    assert [s for s in rec.sleeps if s > 0] == [1.0, 2.0]


def test_gives_up_after_limited_retries(recorder_factory):
    rec = recorder_factory(robots_then(lambda r: httpx.Response(500)))
    with rec.client(pause_seconds=0, max_retries=2) as client:
        with pytest.raises(FetchError, match="tras 3 intentos"):
            client.get(URL)
    assert rec.paths().count("/api/items") == 3


def test_blocked_request_is_not_retried(recorder_factory):
    rec = recorder_factory(robots_then(lambda r: httpx.Response(403)))
    with rec.client(pause_seconds=0) as client:
        with pytest.raises(FetchError, match="HTTP 403"):
            client.get(URL)
    assert rec.paths().count("/api/items") == 1


def test_network_errors_are_retried(recorder_factory):
    calls = {"n": 0}

    def flaky(request):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectTimeout("timeout", request=request)
        return httpx.Response(200, json=[])

    rec = recorder_factory(robots_then(flaky))
    with rec.client(pause_seconds=0) as client:
        assert client.get(URL).status_code == 200
    assert calls["n"] == 2


def test_honours_retry_after(recorder_factory):
    answers = iter([httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, json=[])])
    rec = recorder_factory(robots_then(lambda r: next(answers)))
    with rec.client(pause_seconds=0) as client:
        client.get(URL)
    assert 7.0 in rec.sleeps


def test_robots_disallow_stops_before_requesting(recorder_factory):
    rec = recorder_factory(robots_then(lambda r: httpx.Response(200, json=[]), "User-agent: *\nDisallow: /api/\n"))
    with rec.client(pause_seconds=0) as client:
        with pytest.raises(RobotsDisallowed):
            client.get(URL)
    assert rec.paths() == ["/robots.txt"]


def test_robots_read_once_per_host_and_crawl_delay_respected(recorder_factory):
    rec = recorder_factory(robots_then(lambda r: httpx.Response(200, json=[]), "User-agent: *\nCrawl-delay: 5\n"))
    with rec.client(pause_seconds=2.0) as client:
        client.get(URL)
        client.get(URL)
    assert rec.paths().count("/robots.txt") == 1
    assert rec.sleeps[-1] == 5.0


def test_missing_robots_allows_and_forbidden_robots_blocks(recorder_factory):
    def no_robots(request):
        return httpx.Response(404) if request.url.path == "/robots.txt" else httpx.Response(200, json=[])

    rec = recorder_factory(no_robots)
    with rec.client(pause_seconds=0) as client:
        assert client.get(URL).status_code == 200

    def forbidden_robots(request):
        return httpx.Response(403) if request.url.path == "/robots.txt" else httpx.Response(200, json=[])

    rec = recorder_factory(forbidden_robots)
    with rec.client(pause_seconds=0) as client:
        with pytest.raises(RobotsDisallowed):
            client.get(URL)
