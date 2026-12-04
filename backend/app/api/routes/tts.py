from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.media_asset import MediaAssetRead
from app.services.audio.elevenlabs_tts_service import ElevenLabsTTSService
from app.services.storage.base import StorageProvider
from app.services.storage.factory import get_storage_provider

router = APIRouter(tags=["tts"])


class TTSGenerateRequest(BaseModel):
    script_text: str = Field(min_length=2, max_length=5000)
    voice_id: str | None = None
    model_id: str | None = None
    approved: bool = True


@router.get("/tts/voices")
def list_tts_voices() -> dict[str, list[dict]]:
    return {"voices": ElevenLabsTTSService().list_voices()}


@router.post(
    "/projects/{project_id}/tts",
    response_model=MediaAssetRead,
    status_code=status.HTTP_201_CREATED,
)
def generate_project_narration(
    project_id: str,
    payload: TTSGenerateRequest,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> MediaAssetRead:
    asset = ElevenLabsTTSService().generate_narration(
        db=db,
        project_id=project_id,
        script_text=payload.script_text,
        voice_id=payload.voice_id,
        storage=storage,
        model_id=payload.model_id,
    )
    return MediaAssetRead.model_validate(asset)
