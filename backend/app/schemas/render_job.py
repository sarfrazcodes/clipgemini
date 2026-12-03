from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict

from app.services.transcription.subtitle_service import SubtitleStyleConfig


class RenderJobCreateRequest(BaseModel):
    captions_enabled: bool = False
    subtitle_style: SubtitleStyleConfig | None = None


class RenderJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    editing_plan_id: str
    status: str
    stage: str
    progress_percent: int
    captions_enabled: bool = False
    subtitle_style_json: dict[str, Any] | None = None
    output_filename: str | None = None
    output_file_size: int | None = None
    output_duration: float | None = None
    output_width: int | None = None
    output_height: int | None = None
    model_used: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
