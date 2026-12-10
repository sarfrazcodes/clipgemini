"""add reference_style_profiles and stock_media_records

Revision ID: f2c4d6e8a0b1
Revises: a1b2c3d4e5f6
Create Date: 2026-12-10
"""

from alembic import op
import sqlalchemy as sa

revision = "f2c4d6e8a0b1"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reference_style_profiles",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("asset_id", sa.String(length=36), nullable=True),
        sa.Column("content_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("profile_json", sa.JSON(), nullable=False),
        sa.Column("human_summary", sa.Text(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["asset_id"], ["media_assets.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id"),
    )
    op.create_index(
        "ix_reference_style_profiles_project_id",
        "reference_style_profiles",
        ["project_id"],
    )

    op.create_table(
        "stock_media_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("asset_id", sa.String(length=36), nullable=True),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("provider_asset_id", sa.String(length=120), nullable=False),
        sa.Column("creator", sa.String(length=200), nullable=False),
        sa.Column("source_url", sa.String(length=600), nullable=False),
        sa.Column("original_media_url", sa.String(length=800), nullable=False),
        sa.Column("license_name", sa.String(length=200), nullable=False),
        sa.Column("license_url", sa.String(length=600), nullable=False),
        sa.Column("attribution_requirements", sa.Text(), nullable=False),
        sa.Column("selected_variant", sa.String(length=64), nullable=False),
        sa.Column("media_type", sa.String(length=24), nullable=False),
        sa.Column("query_used", sa.String(length=240), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("duration_seconds", sa.Float(), nullable=True),
        sa.Column("downloaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["asset_id"], ["media_assets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("asset_id"),
    )
    op.create_index(
        "ix_stock_media_records_project_id",
        "stock_media_records",
        ["project_id"],
    )
    op.create_index(
        "ix_stock_media_records_asset_id",
        "stock_media_records",
        ["asset_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_stock_media_records_asset_id", table_name="stock_media_records")
    op.drop_index("ix_stock_media_records_project_id", table_name="stock_media_records")
    op.drop_table("stock_media_records")
    op.drop_index(
        "ix_reference_style_profiles_project_id",
        table_name="reference_style_profiles",
    )
    op.drop_table("reference_style_profiles")
