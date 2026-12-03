from pathlib import Path
import subprocess
import uuid

from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.core.logging import get_logger
from app.services.storage.base import StorageProvider

logger = get_logger(__name__)


class AudioExtractionService:
    """Extracts mono 16 kHz 16-bit PCM WAV audio from source video assets via FFmpeg."""

    def extract_wav(
        self,
        *,
        video_path: Path,
        project_id: str,
        asset_id: str,
        storage: StorageProvider,
    ) -> Path:
        settings = get_settings()
        if not video_path.is_file():
            raise ValidationError("Source video file is missing from storage.")

        wav_path = storage.allocate_temp_path(
            f"audio/{project_id}/{asset_id}_{uuid.uuid4().hex[:8]}.wav"
        )
        wav_path.parent.mkdir(parents=True, exist_ok=True)

        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-acodec",
            "pcm_s16le",
            "-ar",
            "16000",
            "-ac",
            "1",
            str(wav_path),
        ]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=settings.FFMPEG_TIMEOUT_SECONDS,
                check=False,
            )
        except FileNotFoundError as exc:
            self.cleanup_audio(wav_path)
            raise AppException(
                "FFmpeg is not installed or unavailable on PATH.",
                status_code=503,
                error_code="ffmpeg_unavailable",
            ) from exc
        except subprocess.TimeoutExpired as exc:
            self.cleanup_audio(wav_path)
            raise ValidationError("Timed out while extracting audio stream.") from exc

        if result.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size <= 44:
            self.cleanup_audio(wav_path)
            tail = (result.stderr or "").strip()[-300:]
            raise ValidationError(f"Failed to extract valid audio from video: {tail}")

        return wav_path

    @staticmethod
    def cleanup_audio(wav_path: Path | None) -> None:
        if wav_path is not None and wav_path.is_file():
            try:
                wav_path.unlink()
            except OSError:
                logger.warning("Failed to remove temporary audio file %s", wav_path)
