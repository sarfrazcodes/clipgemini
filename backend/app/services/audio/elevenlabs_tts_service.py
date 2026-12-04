from pathlib import Path
import uuid

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.models.media_asset import MediaAsset
from app.services.project_service import get_project_or_404
from app.services.storage.base import StorageCategory, StorageProvider
from app.services.video.ffmpeg_analyzer import FFmpegVideoAnalyzer


class ElevenLabsTTSService:
    """
    Separate ElevenLabs Text-to-Speech client.
    Never hardcodes voice IDs and never auto-generates narration without user approval.
    """

    BASE_URL = "https://api.elevenlabs.io/v1"

    def list_voices(self) -> list[dict]:
        settings = get_settings()
        if not settings.ELEVENLABS_API_KEY.strip():
            raise AppException(
                "ELEVENLABS_API_KEY is not configured.",
                status_code=400,
                error_code="missing_elevenlabs_key",
            )
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(
                f"{self.BASE_URL}/voices",
                headers={"xi-api-key": settings.ELEVENLABS_API_KEY},
            )
        if resp.status_code in (401, 403):
            raise AppException(
                "ElevenLabs API key lacks Text-to-Speech / voices_read permission.",
                status_code=403,
                error_code="elevenlabs_tts_permission_denied",
            )
        if resp.status_code != 200:
            raise AppException(
                f"ElevenLabs voices error ({resp.status_code}): {resp.text[:200]}",
                status_code=502,
                error_code="elevenlabs_tts_error",
            )
        voices = resp.json().get("voices") or []
        return [
            {
                "voice_id": v.get("voice_id"),
                "name": v.get("name"),
                "category": v.get("category"),
                "preview_url": v.get("preview_url"),
            }
            for v in voices
        ]

    def generate_narration(
        self,
        *,
        db: Session,
        project_id: str,
        script_text: str,
        voice_id: str | None,
        storage: StorageProvider,
        model_id: str | None = None,
    ) -> MediaAsset:
        get_project_or_404(db, project_id)
        settings = get_settings()
        if not settings.ELEVENLABS_API_KEY.strip():
            raise AppException(
                "ELEVENLABS_API_KEY is not configured.",
                status_code=400,
                error_code="missing_elevenlabs_key",
            )

        chosen_voice = (voice_id or settings.ELEVENLABS_TTS_VOICE_ID).strip()
        if not chosen_voice:
            raise ValidationError(
                "A voice_id must be selected (or ELEVENLABS_TTS_VOICE_ID configured)."
            )

        clean_script = script_text.strip()
        if len(clean_script) < 2:
            raise ValidationError("Narration script cannot be empty.")

        chosen_model = (model_id or settings.ELEVENLABS_TTS_MODEL_ID).strip()
        with httpx.Client(timeout=float(settings.ELEVENLABS_TIMEOUT_SECONDS)) as client:
            resp = client.post(
                f"{self.BASE_URL}/text-to-speech/{chosen_voice}",
                headers={
                    "xi-api-key": settings.ELEVENLABS_API_KEY,
                    "Accept": "audio/mpeg",
                    "Content-Type": "application/json",
                },
                json={
                    "text": clean_script,
                    "model_id": chosen_model,
                },
            )

        if resp.status_code in (401, 403):
            raise AppException(
                "ElevenLabs API key does not have Text-to-Speech permission enabled.",
                status_code=403,
                error_code="elevenlabs_tts_permission_denied",
            )
        if resp.status_code != 200 or not resp.content:
            raise AppException(
                f"ElevenLabs TTS generation failed ({resp.status_code}): {resp.text[:240]}",
                status_code=502,
                error_code="elevenlabs_tts_failed",
            )

        asset_id = str(uuid.uuid4())
        temp_mp3 = storage.allocate_temp_path(f"tts/{project_id}/{asset_id}.mp3")
        temp_mp3.parent.mkdir(parents=True, exist_ok=True)
        temp_mp3.write_bytes(resp.content)

        meta = FFmpegVideoAnalyzer().probe_any_media(temp_mp3)
        file_size = temp_mp3.stat().st_size
        storage_key = storage.promote_temp_file(
            temp_mp3,
            StorageCategory.THUMBNAILS,  # derived bucket in Supabase
            f"{project_id}/{asset_id}_narration.mp3",
        )

        asset = MediaAsset(
            id=asset_id,
            project_id=project_id,
            original_filename=f"narration_{asset_id[:6]}.mp3",
            storage_key=storage_key,
            content_type="audio/mpeg",
            file_size_bytes=file_size,
            duration_seconds=meta.get("duration_seconds"),
            audio_codec=meta.get("audio_codec") or "mp3",
            container_format=meta.get("container_format") or "mp3",
            upload_status="completed",
            asset_role="narration",
            metadata_json={"tts_voice_id": chosen_voice, "tts_model_id": chosen_model},
        )
        db.add(asset)
        db.commit()
        db.refresh(asset)
        return asset
