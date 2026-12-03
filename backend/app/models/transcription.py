from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any
import uuid

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base

if TYPE_CHECKING:
    from app.models.media_asset import MediaAsset


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class TranscriptionStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    NO_AUDIO = "no_audio"
    NO_SPEECH_DETECTED = "no_speech_detected"
    FAILED = "failed"


class TranscriptionStage(str, Enum):
    QUEUED = "queued"
    EXTRACTING_AUDIO = "extracting_audio"
    SUBMITTING_TRANSCRIPTION = "submitting_transcription"
    RECEIVING_TRANSCRIPT = "receiving_transcript"
    VALIDATING_TRANSCRIPT = "validating_transcript"
    SAVING_RESULTS = "saving_results"
    COMPLETED = "completed"
    NO_AUDIO = "no_audio"
    NO_SPEECH_DETECTED = "no_speech_detected"
    FAILED = "failed"


class Transcription(Base):
    """Persisted ElevenLabs Scribe transcription for a MediaAsset."""

    __tablename__ = "transcriptions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    asset_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("media_assets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(32), default=TranscriptionStatus.PENDING.value, nullable=False, index=True
    )
    stage: Mapped[str] = mapped_column(
        String(40), default=TranscriptionStage.QUEUED.value, nullable=False
    )
    progress_percent: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    full_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    language_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    requested_language_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    diarize: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    tag_audio_events: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    words_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    speakers_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    audio_events_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    model_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    romanized_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    romanized_words_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    romanization_status: Mapped[str] = mapped_column(
        String(32), default="not_required", nullable=False
    )
    romanization_model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    romanization_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    asset: Mapped["MediaAsset"] = relationship(back_populates="transcriptions")
