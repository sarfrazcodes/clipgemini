from datetime import datetime, timezone
import uuid

from sqlalchemy import DateTime, ForeignKey, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class StudioAssetRequest(Base):
    """Structured persistent request from AI Director asking the user for missing media."""

    __tablename__ = "studio_asset_requests"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    conversation_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("studio_conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    requested_media_type: Mapped[str] = mapped_column(
        String(24), nullable=False
    )  # image | video | audio
    requested_asset_role: Mapped[str] = mapped_column(
        String(48), default="other", nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    detailed_description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    recommended_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    required_or_optional: Mapped[str] = mapped_column(
        String(24), default="optional", nullable=False
    )  # required | optional
    accepted_formats: Mapped[list[str]] = mapped_column(
        JSON, default=list, nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(24), default="pending", nullable=False, index=True
    )  # pending | fulfilled | skipped
    fulfilled_asset_ids: Mapped[list[str]] = mapped_column(
        JSON, default=list, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )
