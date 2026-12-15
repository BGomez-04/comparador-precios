from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

from app.store_config import StoreConfig


@dataclass(frozen=True)
class RawListing:
    """A validated offer read from a store. price_clp is None when there is no valid price."""

    external_id: str
    title: str
    url: str
    brand: str | None = None
    model_hint: str | None = None
    image_url: str | None = None
    store_category: str | None = None
    price_clp: int | None = None
    available: bool = False


class Connector(Protocol):
    def fetch(self, store: StoreConfig) -> Iterator[RawListing]:
        """Yield every listing of the store. Raise FetchError if the catalog cannot be read."""
        ...
