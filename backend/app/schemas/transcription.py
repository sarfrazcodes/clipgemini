from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field, model_validator


class TranscriptWord(BaseModel):
    text: str
    type: Literal["word", "spacing", "audio_event"] = "word"
    start: float | None = Field(default=None, ge=0.0)
    end: float | None = Field(default=None, ge=0.0)
    speaker_id: str | None = None
    channel_index: int | None = None
    logprob: float | None = None

    @model_validator(mode="after")
    def validate_timing(self) -> "TranscriptWord":
        if self.start is not None and self.end is not None and self.end < self.start:
            raise ValueError("Word end time cannot be less than start time.")
        return self


class TranscriptionRequest(BaseModel):
    language_code: str | None = Field(default=None, max_length=16)
    secondary_language_codes: list[str] = Field(default_factory=list, max_length=5)
    diarize: bool = False
    tag_audio_events: bool = True


class TranscriptionStatusRead(BaseModel):
    id: str
    asset_id: str
    status: str
    stage: str
    progress_percent: int
    error_message: str | None = None
    updated_at: datetime


class TranscriptionRead(BaseModel):
    id: str
    asset_id: str
    status: str
    stage: str
    progress_percent: int
    full_text: str | None = None
    detected_language: str | None = None
    language_probability: float | None = None
    diarize: bool
    tag_audio_events: bool
    words: list[TranscriptWord] = Field(default_factory=list)
    speakers: list[str] = Field(default_factory=list)
    audio_events: list[TranscriptWord] = Field(default_factory=list)
    model_id: str | None = None
    romanized_text: str | None = None
    romanized_words: list[TranscriptWord] = Field(default_factory=list)
    romanization_status: str = "not_required"
    romanization_model: str | None = None
    romanization_error: str | None = None
    default_caption_script: Literal["original", "roman"] = "original"
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class ProjectTranscriptionsResponse(BaseModel):
    project_id: str
    total_assets: int
    transcriptions: list[TranscriptionRead]
