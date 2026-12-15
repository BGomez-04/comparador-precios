"""HTTP client for store catalogs: identifiable, slow, limited retries, robots.txt first."""

import logging
import time
from collections.abc import Callable

import httpx

from app.robots import ALLOW_ALL, DISALLOW_ALL, RobotsRules, parse_robots

log = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER_SECONDS = 60.0


class FetchError(Exception):
    pass


class RobotsDisallowed(FetchError):
    pass


class PoliteClient:
    def __init__(
        self,
        user_agent: str,
        pause_seconds: float = 2.0,
        timeout: float = 20.0,
        max_retries: int = 2,
        backoff_seconds: float = 2.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.user_agent = user_agent
        self.agent_token = user_agent.split("/", 1)[0]
        self.pause_seconds = pause_seconds
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self._sleep = sleep
        self._robots: dict[str, RobotsRules] = {}
        self._requested_hosts: set[str] = set()
        self._client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept": "application/json"},
            timeout=timeout,
            transport=transport,
            follow_redirects=True,
        )

    def __enter__(self) -> "PoliteClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def get(self, url: str, params: dict | None = None) -> httpx.Response:
        """GET a catalog URL. Raises FetchError on block, error status or repeated failure."""
        request = self._client.build_request("GET", url, params=params)
        parsed = request.url
        rules = self._robots_for(parsed.scheme, parsed.host)
        path = parsed.raw_path.decode("ascii")
        if not rules.can_fetch(path):
            raise RobotsDisallowed(f"robots.txt no permite {parsed.host}{path}")
        return self._send(request, rules, ok_statuses=())

    def _robots_for(self, scheme: str, host: str) -> RobotsRules:
        if host not in self._robots:
            request = self._client.build_request("GET", f"{scheme}://{host}/robots.txt")
            response = self._send(request, ALLOW_ALL, ok_statuses=(401, 403, 404, 410))
            if response.status_code in (401, 403):
                self._robots[host] = DISALLOW_ALL
            elif response.status_code >= 400:
                self._robots[host] = ALLOW_ALL
            else:
                self._robots[host] = parse_robots(response.text, self.agent_token)
        return self._robots[host]

    def _send(
        self, request: httpx.Request, rules: RobotsRules, ok_statuses: tuple[int, ...]
    ) -> httpx.Response:
        url = str(request.url)
        failures = 0
        while True:
            self._pause(request.url.host, rules)
            wait = None
            try:
                response = self._client.send(request)
            except httpx.TransportError as exc:
                problem = f"{type(exc).__name__} en {url}"
            else:
                status = response.status_code
                if status < 400 or status in ok_statuses:
                    return response
                if status not in RETRYABLE_STATUS:
                    # 403 and similar mean "no": never retry or work around it.
                    raise FetchError(f"HTTP {status} en {url}")
                problem = f"HTTP {status} en {url}"
                wait = _retry_after(response)
            failures += 1
            if failures > self.max_retries:
                raise FetchError(f"{problem} (tras {failures} intentos)")
            if wait is None:
                wait = self.backoff_seconds * 2 ** (failures - 1)
            log.info("Reintentando %s en %.1f s: %s", url, wait, problem)
            self._sleep(wait)

    def _pause(self, host: str, rules: RobotsRules) -> None:
        if host in self._requested_hosts:
            self._sleep(max(self.pause_seconds, rules.crawl_delay or 0))
        self._requested_hosts.add(host)


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return min(float(value), MAX_RETRY_AFTER_SECONDS)
    except ValueError:
        return None
