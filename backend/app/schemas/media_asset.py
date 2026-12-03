from datetime import datetime
from pydantic import BaseModel, ConfigDict, computed_field


class MediaAssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    original_filename: str
    content_type: str
    file_size_bytes: int
    duration_seconds: float | None
    width: int | None
    height: int | None
    frame_rate: float | None
    video_codec: str | None
    audio_codec: str | None
    container_format: str | None
    upload_status: str
    thumbnail_key: str | None = None
    created_at: datetime

    @computed_field
    @property
    def media_type(self) -> str:
        if self.content_type.startswith("image/"):
            return "image"
        if self.content_type.startswith("audio/"):
            return "audio"
        return "video"

    @computed_field
    @property
    def resolution(self) -> str | None:
        if self.width and self.height:
            return f"{self.width}x{self.height}"
        return None

    @computed_field
    @property
    def has_thumbnail(self) -> bool:
        return bool(self.thumbnail_key)
