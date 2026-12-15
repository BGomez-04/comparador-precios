"""Store content is untrusted: everything goes through these checks before it is saved."""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from urllib.parse import urlparse

# Anything above this is treated as a data error, not a price.
MAX_PRICE_CLP = 100_000_000

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_SPACES = re.compile(r"\s+")


def clean_text(value: object, max_len: int) -> str | None:
    if not isinstance(value, str):
        return None
    text = _SPACES.sub(" ", _CONTROL_CHARS.sub(" ", value)).strip()
    if not text:
        return None
    return text[:max_len]


def clean_https_url(value: object, host: str | None = None, max_len: int = 500) -> str | None:
    """Return the URL if it is https (and on `host`, when given), else None."""
    if not isinstance(value, str) or len(value) > max_len:
        return None
    parsed = urlparse(value.strip())
    if parsed.scheme != "https" or not parsed.hostname:
        return None
    if host is not None and parsed.hostname != host:
        return None
    return parsed.geturl()


def parse_price_clp(value: object) -> int | None:
    """Turn a store price into whole CLP. Returns None for anything that is not a valid price.

    Floats are refused on purpose: parse JSON with parse_float=Decimal.
    """
    if isinstance(value, float):
        raise TypeError("prices must not be parsed as float; use Decimal")
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = Decimal(value) if not isinstance(value, Decimal) else value
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not amount.is_finite():
        return None
    price = int(amount.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    if price <= 0 or price > MAX_PRICE_CLP:
        return None
    return price
