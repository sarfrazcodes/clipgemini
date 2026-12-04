"""add creative memory, asset_role, music_analyses, and brand_asset_analyses

Revision ID: f8a1b2c3d4e5
Revises: d143c68837c5
Create Date: 2026-12-03 19:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f8a1b2c3d4e5"
down_revision: Union[str, Sequence[str], None] = "d143c68837c5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    media_cols = {c["name"] for c in inspector.get_columns("media_assets")}
    if "asset_role" not in media_cols:
        with op.batch_alter_table("media_assets") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "asset_role",
                    sa.String(length=48),
                    nullable=False,
                    server_default="other",
                )
            )

    if "music_analyses" not in existing_tables:
        op.create_table(
            "music_analyses",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("asset_id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("audio_fingerprint", sa.String(length=64), nullable=False),
            sa.Column("duration", sa.Float(), nullable=False),
            sa.Column("estimated_bpm", sa.Float(), nullable=True),
            sa.Column("confidence", sa.Float(), nullable=False),
            sa.Column("is_reliable", sa.Boolean(), nullable=False),
            sa.Column("beat_timestamps", sa.JSON(), nullable=False),
            sa.Column("beat_strengths", sa.JSON(), nullable=False),
            sa.Column("downbeat_candidates", sa.JSON(), nullable=False),
            sa.Column("onset_timestamps", sa.JSON(), nullable=False),
            sa.Column("energy_curve", sa.JSON(), nullable=False),
            sa.Column("waveform_peaks", sa.JSON(), nullable=False),
            sa.Column("musical_sections", sa.JSON(), nullable=False),
            sa.Column("analysis_version", sa.String(length=32), nullable=False),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["asset_id"], ["media_assets.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_music_analyses_asset_id", "music_analyses", ["asset_id"])
        op.create_index("ix_music_analyses_project_id", "music_analyses", ["project_id"])
        op.create_index(
            "ix_music_analyses_audio_fingerprint",
            "music_analyses",
            ["audio_fingerprint"],
        )

    if "project_creative_briefs" not in existing_tables:
        op.create_table(
            "project_creative_briefs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("creative_mode", sa.String(length=32), nullable=False),
            sa.Column("project_purpose", sa.Text(), nullable=True),
            sa.Column("brand_name", sa.String(length=200), nullable=True),
            sa.Column("product_name", sa.String(length=200), nullable=True),
            sa.Column("product_description", sa.Text(), nullable=True),
            sa.Column("target_audience", sa.String(length=300), nullable=True),
            sa.Column("key_messages", sa.JSON(), nullable=False),
            sa.Column("product_benefits", sa.JSON(), nullable=False),
            sa.Column("call_to_action", sa.String(length=300), nullable=True),
            sa.Column("platform", sa.String(length=80), nullable=True),
            sa.Column("desired_duration", sa.Float(), nullable=True),
            sa.Column("aspect_ratio", sa.String(length=16), nullable=True),
            sa.Column("editing_style", sa.String(length=80), nullable=True),
            sa.Column("tone", sa.String(length=80), nullable=True),
            sa.Column("preferred_language", sa.String(length=48), nullable=True),
            sa.Column("caption_script", sa.String(length=24), nullable=True),
            sa.Column("voiceover_configuration", sa.JSON(), nullable=True),
            sa.Column("soundtrack_asset_id", sa.String(length=36), nullable=True),
            sa.Column("dialogue_asset_id", sa.String(length=36), nullable=True),
            sa.Column("transition_intensity", sa.String(length=24), nullable=True),
            sa.Column("beat_sync_strength", sa.String(length=24), nullable=True),
            sa.Column("additional_instructions", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("project_id"),
        )
        op.create_index(
            "ix_project_creative_briefs_project_id",
            "project_creative_briefs",
            ["project_id"],
        )

    if "studio_conversations" not in existing_tables:
        op.create_table(
            "studio_conversations",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("creative_mode", sa.String(length=32), nullable=False),
            sa.Column("context_summary", sa.Text(), nullable=False),
            sa.Column("context_fingerprint", sa.String(length=64), nullable=True),
            sa.Column("summary_message_count", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("project_id"),
        )
        op.create_index(
            "ix_studio_conversations_project_id",
            "studio_conversations",
            ["project_id"],
        )

    if "studio_messages" not in existing_tables:
        op.create_table(
            "studio_messages",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("conversation_id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("role", sa.String(length=20), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("message_type", sa.String(length=32), nullable=False),
            sa.Column("operation_json", sa.JSON(), nullable=False),
            sa.Column("execution_status", sa.String(length=24), nullable=False),
            sa.Column("related_plan_revision", sa.Integer(), nullable=True),
            sa.Column("client_request_id", sa.String(length=128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["conversation_id"], ["studio_conversations.id"], ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_studio_messages_conversation_id",
            "studio_messages",
            ["conversation_id"],
        )
        op.create_index(
            "ix_studio_messages_project_id",
            "studio_messages",
            ["project_id"],
        )
        op.create_index(
            "ix_studio_messages_client_request_id",
            "studio_messages",
            ["client_request_id"],
        )

    if "brand_asset_analyses" not in existing_tables:
        op.create_table(
            "brand_asset_analyses",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("asset_id", sa.String(length=36), nullable=False),
            sa.Column("asset_fingerprint", sa.String(length=64), nullable=False),
            sa.Column("asset_role", sa.String(length=48), nullable=False),
            sa.Column("analysis_json", sa.JSON(), nullable=False),
            sa.Column("model_used", sa.String(length=100), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["asset_id"], ["media_assets.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_brand_asset_analyses_project_id",
            "brand_asset_analyses",
            ["project_id"],
        )
        op.create_index(
            "ix_brand_asset_analyses_asset_id",
            "brand_asset_analyses",
            ["asset_id"],
        )
        op.create_index(
            "ix_brand_asset_analyses_asset_fingerprint",
            "brand_asset_analyses",
            ["asset_fingerprint"],
        )


def downgrade() -> None:
    op.drop_table("brand_asset_analyses")
    op.drop_table("studio_messages")
    op.drop_table("studio_conversations")
    op.drop_table("project_creative_briefs")
    op.drop_table("music_analyses")
    with op.batch_alter_table("media_assets") as batch_op:
        batch_op.drop_column("asset_role")
