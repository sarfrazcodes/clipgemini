from datetime import datetime
from pydantic import BaseModel, Field, model_validator


class Scene(BaseModel):
    scene_index: int = Field(ge=0)
    start_time: float = Field(ge=0.0)
    end_time: float = Field(gt=0.0)
    representative_frame_timestamp: float = Field(ge=0.0)
    description: str = Field(min_length=1)
    visible_elements: list[str] = Field(default_factory=list)
    activities: list[str] = Field(default_factory=list)
    shot_type: str = Field(default="medium")

    @model_validator(mode="after")
    def validate_timestamps(self) -> "Scene":
        if self.end_time <= self.start_time:
            raise ValueError("Scene end_time must be greater than start_time.")
        if not (self.start_time <= self.representative_frame_timestamp <= self.end_time):
            raise ValueError(
                "representative_frame_timestamp must lie within [start_time, end_time]."
            )
        return self


class InterestingMoment(BaseModel):
    start_time: float = Field(ge=0.0)
    end_time: float = Field(gt=0.0)
    representative_timestamp: float | None = Field(default=None, ge=0.0)
    description: str = Field(min_length=1)
    visual_importance_score: float = Field(ge=0.0, le=1.0)
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_range(self) -> "InterestingMoment":
        if self.end_time <= self.start_time:
            raise ValueError("InterestingMoment end_time must be greater than start_time.")
        if self.representative_timestamp is None:
            self.representative_timestamp = round((self.start_time + self.end_time) / 2.0, 3)
        elif not (self.start_time <= self.representative_timestamp <= self.end_time):
            raise ValueError(
                "representative_timestamp must lie within [start_time, end_time]."
            )
        return self


class VideoAnalysisDocument(BaseModel):
    """Structured AI analysis output validated before persistence."""

    summary: str = Field(min_length=1)
    environment: str = Field(default="unknown")
    visual_style: str = Field(default="natural")
    activities: list[str] = Field(default_factory=list)
    objects: list[str] = Field(default_factory=list)
    people_present: bool = False
    camera_observations: str = Field(default="static")
    mood: str = Field(default="neutral")
    scenes: list[Scene] = Field(default_factory=list)
    interesting_moments: list[InterestingMoment] = Field(default_factory=list)


class VideoAnalysisStatusRead(BaseModel):
    id: str
    asset_id: str
    status: str
    stage: str
    progress_percent: int
    error_message: str | None = None
    updated_at: datetime


class VideoAnalysisRead(BaseModel):
    id: str
    asset_id: str
    status: str
    stage: str
    progress_percent: int
    summary: str | None = None
    environment: str | None = None
    visual_style: str | None = None
    activities: list[str] = Field(default_factory=list)
    objects: list[str] = Field(default_factory=list)
    people_present: bool | None = None
    camera_observations: str | None = None
    mood: str | None = None
    scenes: list[Scene] = Field(default_factory=list)
    interesting_moments: list[InterestingMoment] = Field(default_factory=list)
    model_used: str | None = None
    error_message: str | None = None
    analyzed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ProjectAnalysisResponse(BaseModel):
    project_id: str
    total_assets: int
    analyses: list[VideoAnalysisRead]
