"""Products (grouped listings) and our category on each listing.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("group_key", sa.String(200), unique=True),
        sa.Column("brand", sa.String(100)),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("image_url", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column(
        "listings",
        sa.Column("product_id", sa.Integer, sa.ForeignKey("products.id", ondelete="SET NULL")),
    )
    op.create_index("ix_listings_product_id", "listings", ["product_id"])
    op.add_column(
        "listings",
        sa.Column("category", sa.String(20), nullable=False, server_default="sin_clasificar"),
    )


def downgrade() -> None:
    op.drop_column("listings", "category")
    op.drop_index("ix_listings_product_id", table_name="listings")
    op.drop_column("listings", "product_id")
    op.drop_table("products")
