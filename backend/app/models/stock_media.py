from datetime import datetime, timezone
import uuid

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class StockMediaRecord(Base):
    """Persisted license, attribution, and provider provenance for downloaded stock media."""

    __tablename__ = "stock_media_records"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    asset_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("media_assets.id", ondelete="CASCADE"),
        nullable=True,
        unique=True,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    provider_asset_id: Mapped[str] = mapped_column(String(120), nullable=False)
    creator: Mapped[str] = mapped_column(String(200), default="Unknown", nullable=False)
    source_url: Mapped[str] = mapped_column(String(600), default="", nullable=False)
    original_media_url: Mapped[str] = mapped_column(String(800), default="", nullable=False)
    license_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    license_url: Mapped[str] = mapped_column(String(600), default="", nullable=False)
    attribution_requirements: Mapped[str] = mapped_column(Text, default="", nullable=False)
    selected_variant: Mapped[str] = mapped_column(String(64), default="medium", nullable=False)
    media_type: Mapped[str] = mapped_column(String(24), default="video", nullable=False)
    query_used: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    downloaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
