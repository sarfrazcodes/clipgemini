from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any
import uuid

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base

if TYPE_CHECKING:
    from app.models.editing_plan import EditingPlan
    from app.models.project import Project


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class RenderJobStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RenderJobStage(str, Enum):
    QUEUED = "queued"
    PREPARING_CLIPS = "preparing_source_clips"
    TRIMMING_CLIPS = "trimming_clips"
    NORMALIZING_VIDEO = "normalizing_video"
    CONCATENATING_CLIPS = "concatenating_clips"
    ENCODING_FINAL = "encoding_final_video"
    VALIDATING_OUTPUT = "validating_final_output"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RenderJob(Base):
    """Tracks asynchronous video rendering execution for a specific editing plan."""

    __tablename__ = "render_jobs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    editing_plan_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("editing_plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_snapshot_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    status: Mapped[str] = mapped_column(
        String(32), default=RenderJobStatus.PENDING.value, nullable=False, index=True
    )
    stage: Mapped[str] = mapped_column(
        String(48), default=RenderJobStage.QUEUED.value, nullable=False
    )
    progress_percent: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    output_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    output_file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    output_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    captions_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    subtitle_style_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    model_used: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped["Project"] = relationship(back_populates="render_jobs")
    editing_plan: Mapped["EditingPlan"] = relationship(back_populates="render_jobs")
