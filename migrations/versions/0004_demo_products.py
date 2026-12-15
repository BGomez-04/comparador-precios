"""Catalog of the demo store (fictitious products, prices editable from the site).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "demo_products",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("variant_id", sa.BigInteger, nullable=False, unique=True),
        sa.Column("handle", sa.String(100), nullable=False, unique=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("product_type", sa.String(50), nullable=False),
        sa.Column("tags", sa.String(200), nullable=False, server_default=""),
        sa.Column("base_price", sa.Integer, nullable=False),
        sa.Column("price", sa.Integer, nullable=False),
        sa.Column("available", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.CheckConstraint("price > 0 AND base_price > 0", name="demo_price_positive"),
    )


def downgrade() -> None:
    op.drop_table("demo_products")
