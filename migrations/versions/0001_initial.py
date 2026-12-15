"""Stores, listings, price readings and fetch runs.

Revision ID: 0001
Revises:
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "stores",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("slug", sa.String(50), nullable=False, unique=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("platform", sa.String(20), nullable=False),
        sa.Column("base_url", sa.String(200), nullable=False),
        sa.Column("is_demo", sa.Boolean, nullable=False),
        sa.Column("consecutive_failures", sa.Integer, nullable=False),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text),
    )
    op.create_table(
        "listings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("store_id", sa.Integer, sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("external_id", sa.String(100), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("brand", sa.String(100)),
        sa.Column("model_hint", sa.String(100)),
        sa.Column("url", sa.String(500), nullable=False),
        sa.Column("image_url", sa.String(500)),
        sa.Column("store_category", sa.String(300)),
        sa.Column("available", sa.Boolean, nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("store_id", "external_id"),
    )
    op.create_index("ix_listings_store_id", "listings", ["store_id"])
    op.create_table(
        "price_readings",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("listing_id", sa.Integer, sa.ForeignKey("listings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("price_clp", sa.Integer, nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("price_clp > 0", name="price_positive"),
    )
    op.create_index("ix_price_readings_listing_read_at", "price_readings", ["listing_id", "read_at"])
    op.create_table(
        "fetch_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("store_id", sa.Integer, sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ok", sa.Boolean, nullable=False),
        sa.Column("listings_seen", sa.Integer, nullable=False),
        sa.Column("readings_saved", sa.Integer, nullable=False),
        sa.Column("error", sa.Text),
    )
    op.create_index("ix_fetch_runs_store_id", "fetch_runs", ["store_id"])


def downgrade() -> None:
    op.drop_table("fetch_runs")
    op.drop_table("price_readings")
    op.drop_table("listings")
    op.drop_table("stores")
