"""add studio_asset_requests and github_repository_references

Revision ID: a1b2c3d4e5f6
Revises: f8a1b2c3d4e5
Create Date: 2026-12-03 19:56:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "f8a1b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    existing_tables = set(sa.inspect(bind).get_table_names())

    if "studio_asset_requests" not in existing_tables:
        op.create_table(
            "studio_asset_requests",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("conversation_id", sa.String(length=36), nullable=True),
            sa.Column("requested_media_type", sa.String(length=24), nullable=False),
            sa.Column("requested_asset_role", sa.String(length=48), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("detailed_description", sa.Text(), nullable=False),
            sa.Column("recommended_content", sa.Text(), nullable=False),
            sa.Column("required_or_optional", sa.String(length=24), nullable=False),
            sa.Column("accepted_formats", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False),
            sa.Column("fulfilled_asset_ids", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["conversation_id"], ["studio_conversations.id"], ondelete="SET NULL"
            ),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_studio_asset_requests_project_id",
            "studio_asset_requests",
            ["project_id"],
        )
        op.create_index(
            "ix_studio_asset_requests_status",
            "studio_asset_requests",
            ["status"],
        )

    if "github_repository_references" not in existing_tables:
        op.create_table(
            "github_repository_references",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("repo_url", sa.String(length=500), nullable=False),
            sa.Column("owner", sa.String(length=120), nullable=False),
            sa.Column("repo_name", sa.String(length=120), nullable=False),
            sa.Column("default_branch", sa.String(length=80), nullable=False),
            sa.Column("visibility", sa.String(length=24), nullable=False),
            sa.Column("last_analyzed_commit_sha", sa.String(length=64), nullable=True),
            sa.Column("analysis_status", sa.String(length=32), nullable=False),
            sa.Column("analysis_json", sa.JSON(), nullable=False),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("analyzed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("project_id"),
        )
        op.create_index(
            "ix_github_repository_references_project_id",
            "github_repository_references",
            ["project_id"],
        )


def downgrade() -> None:
    op.drop_table("github_repository_references")
    op.drop_table("studio_asset_requests")
