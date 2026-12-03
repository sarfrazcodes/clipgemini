from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class EnergyPoint(BaseModel):
    t: float = Field(ge=0.0)
    energy: float = Field(ge=0.0, le=1.0)


class MusicalSection(BaseModel):
    start: float = Field(ge=0.0)
    end: float = Field(ge=0.0)
    label: Literal["quiet", "moderate", "high_energy"]
    avg_energy: float = Field(ge=0.0, le=1.0)


class MusicAnalysisRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    asset_id: str
    project_id: str
    audio_fingerprint: str
    duration: float
    estimated_bpm: float | None = None
    confidence: float
    is_reliable: bool
    beat_timestamps: list[float] = Field(default_factory=list)
    beat_strengths: list[float] = Field(default_factory=list)
    downbeat_candidates: list[float] = Field(default_factory=list)
    onset_timestamps: list[float] = Field(default_factory=list)
    energy_curve: list[EnergyPoint] = Field(default_factory=list)
    waveform_peaks: list[float] = Field(default_factory=list)
    musical_sections: list[MusicalSection] = Field(default_factory=list)
    analysis_version: str
    error_message: str | None = None
    created_at: datetime
