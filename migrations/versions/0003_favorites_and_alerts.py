"""Favorites with alert state, and the alerts they produced.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "favorites",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "product_id", sa.Integer, sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False, unique=True,
        ),
        sa.Column("target_price", sa.Integer),
        sa.Column("reference_price", sa.Integer),
        sa.Column("last_price", sa.Integer),
        sa.Column("last_alert_price", sa.Integer),
        sa.Column("target_armed", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("target_price IS NULL OR target_price > 0", name="target_positive"),
        sa.CheckConstraint("reference_price IS NULL OR reference_price > 0", name="reference_positive"),
    )
    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("favorite_id", sa.Integer, sa.ForeignKey("favorites.id", ondelete="SET NULL"), index=True),
        sa.Column("product_id", sa.Integer, sa.ForeignKey("products.id", ondelete="SET NULL")),
        sa.Column("product_name", sa.String(300), nullable=False),
        sa.Column("store_name", sa.String(100), nullable=False),
        sa.Column("is_demo", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("reasons", sa.String(50), nullable=False),
        sa.Column("old_price", sa.Integer, nullable=False),
        sa.Column("new_price", sa.Integer, nullable=False),
        sa.Column("percent", sa.Integer, nullable=False),
        sa.Column("target_price", sa.Integer),
        sa.Column("url", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text),
        sa.CheckConstraint("new_price > 0 AND old_price > 0", name="alert_prices_positive"),
    )


def downgrade() -> None:
    op.drop_table("alerts")
    op.drop_table("favorites")
