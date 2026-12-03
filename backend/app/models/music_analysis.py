from datetime import datetime, timezone
from typing import Any
import uuid

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MusicAnalysis(Base):
    """Persisted local DSP beat, tempo, and energy analysis for a soundtrack asset."""

    __tablename__ = "music_analyses"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    asset_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("media_assets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    audio_fingerprint: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    duration: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    estimated_bpm: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_reliable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    beat_timestamps: Mapped[list[float]] = mapped_column(
        JSON, nullable=False, default=list
    )
    beat_strengths: Mapped[list[float]] = mapped_column(
        JSON, nullable=False, default=list
    )
    downbeat_candidates: Mapped[list[float]] = mapped_column(
        JSON, nullable=False, default=list
    )
    onset_timestamps: Mapped[list[float]] = mapped_column(
        JSON, nullable=False, default=list
    )
    energy_curve: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    waveform_peaks: Mapped[list[float]] = mapped_column(
        JSON, nullable=False, default=list
    )
    musical_sections: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    analysis_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="1.0.0"
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
