from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# A store is shown as "con problemas" after this many failed refreshes in a row.
FAILURE_THRESHOLD = 3


class Base(DeclarativeBase):
    pass


class Store(Base):
    __tablename__ = "stores"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    platform: Mapped[str] = mapped_column(String(20))
    base_url: Mapped[str] = mapped_column(String(200))
    is_demo: Mapped[bool] = mapped_column(default=False)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)

    @property
    def has_problems(self) -> bool:
        return self.consecutive_failures >= FAILURE_THRESHOLD


class Product(Base):
    """A product as we show it: one or more listings from different stores.

    group_key is set when the listings were matched by brand and model; a product
    without group_key holds a single listing that could not be matched safely.
    """

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    group_key: Mapped[str | None] = mapped_column(String(200), unique=True)
    brand: Mapped[str | None] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(20))
    image_url: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Listing(Base):
    """One product offer as published by one store."""

    __tablename__ = "listings"
    __table_args__ = (UniqueConstraint("store_id", "external_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"), index=True)
    category: Mapped[str] = mapped_column(String(20), default="sin_clasificar")
    external_id: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(300))
    brand: Mapped[str | None] = mapped_column(String(100))
    model_hint: Mapped[str | None] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(String(500))
    image_url: Mapped[str | None] = mapped_column(String(500))
    store_category: Mapped[str | None] = mapped_column(String(300))
    available: Mapped[bool] = mapped_column(default=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PriceReading(Base):
    """A valid price seen at a given moment. Never 0 or empty."""

    __tablename__ = "price_readings"
    __table_args__ = (
        CheckConstraint("price_clp > 0", name="price_positive"),
        Index("ix_price_readings_listing_read_at", "listing_id", "read_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"))
    price_clp: Mapped[int] = mapped_column(Integer)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FetchRun(Base):
    """One refresh attempt of one store, kept for diagnostics."""

    __tablename__ = "fetch_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ok: Mapped[bool]
    listings_seen: Mapped[int] = mapped_column(Integer, default=0)
    readings_saved: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)


class Favorite(Base):
    """A product the user follows, with the state needed to decide alerts.

    reference_price: the price when marked, then the price of the last alert.
    target_armed: a target alert may fire; re-armed when the price goes back above the target.
    """

    __tablename__ = "favorites"
    __table_args__ = (
        CheckConstraint("target_price IS NULL OR target_price > 0", name="target_positive"),
        CheckConstraint("reference_price IS NULL OR reference_price > 0", name="reference_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), unique=True)
    target_price: Mapped[int | None] = mapped_column(Integer)
    reference_price: Mapped[int | None] = mapped_column(Integer)
    last_price: Mapped[int | None] = mapped_column(Integer)
    last_alert_price: Mapped[int | None] = mapped_column(Integer)
    target_armed: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Alert(Base):
    """An alert decided for a favorite. Saved before sending, so it is never decided twice."""

    __tablename__ = "alerts"
    __table_args__ = (CheckConstraint("new_price > 0 AND old_price > 0", name="alert_prices_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    favorite_id: Mapped[int | None] = mapped_column(ForeignKey("favorites.id", ondelete="SET NULL"), index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"))
    product_name: Mapped[str] = mapped_column(String(300))
    store_name: Mapped[str] = mapped_column(String(100))
    is_demo: Mapped[bool] = mapped_column(default=False)
    reasons: Mapped[str] = mapped_column(String(50))  # "baja", "objetivo" or "baja,objetivo"
    old_price: Mapped[int] = mapped_column(Integer)
    new_price: Mapped[int] = mapped_column(Integer)
    percent: Mapped[int] = mapped_column(Integer)
    target_price: Mapped[int | None] = mapped_column(Integer)
    url: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)


class DemoProduct(Base):
    """A product of the demo store. Fictitious brand, so it never groups with real products."""

    __tablename__ = "demo_products"
    __table_args__ = (CheckConstraint("price > 0 AND base_price > 0", name="demo_price_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    variant_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    handle: Mapped[str] = mapped_column(String(100), unique=True)
    title: Mapped[str] = mapped_column(String(200))
    product_type: Mapped[str] = mapped_column(String(50))
    tags: Mapped[str] = mapped_column(String(200), default="")
    base_price: Mapped[int] = mapped_column(Integer)  # price restored by "Restablecer"
    price: Mapped[int] = mapped_column(Integer)
    available: Mapped[bool] = mapped_column(default=True)
