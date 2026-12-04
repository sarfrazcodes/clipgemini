from datetime import datetime, timezone
from typing import Any
import uuid

from sqlalchemy import DateTime, Float, ForeignKey, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ProjectCreativeBrief(Base):
    """Persistent creative brief & mode configuration for a project."""

    __tablename__ = "project_creative_briefs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    creative_mode: Mapped[str] = mapped_column(
        String(32), default="viral_reel", nullable=False
    )  # brand_promo | viral_reel
    project_purpose: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Brand Promo fields (nullable for Viral Reel)
    brand_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    product_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    product_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_audience: Mapped[str | None] = mapped_column(String(300), nullable=True)
    key_messages: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    product_benefits: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    call_to_action: Mapped[str | None] = mapped_column(String(300), nullable=True)

    # Shared & Viral Reel fields
    platform: Mapped[str | None] = mapped_column(String(80), nullable=True)
    desired_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    aspect_ratio: Mapped[str | None] = mapped_column(String(16), nullable=True)
    editing_style: Mapped[str | None] = mapped_column(String(80), nullable=True)
    tone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    preferred_language: Mapped[str | None] = mapped_column(String(48), nullable=True)
    caption_script: Mapped[str | None] = mapped_column(String(24), nullable=True)
    voiceover_configuration: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True
    )
    soundtrack_asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    dialogue_asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    transition_intensity: Mapped[str | None] = mapped_column(String(24), nullable=True)
    beat_sync_strength: Mapped[str | None] = mapped_column(String(24), nullable=True)
    additional_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )
