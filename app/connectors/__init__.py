from app.connectors.base import Connector, RawListing
from app.connectors.shopify import ShopifyConnector
from app.connectors.vtex import VtexConnector
from app.http import PoliteClient


def build_connectors(client: PoliteClient) -> dict[str, Connector]:
    """One connector per platform, shared by every store on that platform."""
    return {"vtex": VtexConnector(client), "shopify": ShopifyConnector(client)}


__all__ = ["Connector", "RawListing", "ShopifyConnector", "VtexConnector", "build_connectors"]
