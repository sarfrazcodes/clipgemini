from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any
import uuid

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.render_job import RenderJob


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class PlanGenerationStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class PlanGenerationStage(str, Enum):
    QUEUED = "queued"
    LOADING_CONTEXT = "loading_context"
    GENERATING_PLAN = "generating_plan"
    VALIDATING_PLAN = "validating_plan"
    SAVING_PLAN = "saving_plan"
    COMPLETED = "completed"
    FAILED = "failed"


class EditingPlan(Base):
    """Versioned, structured AI editing plan decoupled from frontend and renderer."""

    __tablename__ = "editing_plans"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    editing_style: Mapped[str] = mapped_column(String(100), default="cinematic", nullable=False)
    aspect_ratio: Mapped[str] = mapped_column(String(16), default="9:16", nullable=False)
    target_duration_seconds: Mapped[float] = mapped_column(Float, default=30.0, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default=PlanGenerationStatus.COMPLETED.value, nullable=False, index=True
    )
    stage: Mapped[str] = mapped_column(
        String(40), default=PlanGenerationStage.COMPLETED.value, nullable=False
    )
    progress_percent: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    plan_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    model_used: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    project: Mapped["Project"] = relationship(back_populates="editing_plans")
    render_jobs: Mapped[list["RenderJob"]] = relationship(back_populates="editing_plan")
