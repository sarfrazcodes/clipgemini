import json
import subprocess
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.core.logging import get_logger
from app.services.video.base import VideoAnalyzer

logger = get_logger(__name__)

_CONTAINER_MIME_MAP: dict[str, str] = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
}

_FORMAT_EXTENSIONS_MAP: dict[str, tuple[str, ...]] = {
    "mp4": (".mp4", ".mov"),
    "mov": (".mov", ".mp4"),
    "webm": (".webm", ".mkv"),
    "matroska": (".mkv", ".webm"),
}


def _parse_frame_rate(raw_rate: str | None) -> float | None:
    if not raw_rate or raw_rate == "0/0":
        return None
    if "/" in raw_rate:
        num_str, den_str = raw_rate.split("/", 1)
        try:
            num = float(num_str)
            den = float(den_str)
            if den <= 0:
                return None
            return round(num / den, 3)
        except ValueError:
            return None
    try:
        return round(float(raw_rate), 3)
    except ValueError:
        return None


def _detect_mime_type(extension: str, format_name: str | None) -> str:
    ext = extension.lower()
    if ext in _CONTAINER_MIME_MAP:
        return _CONTAINER_MIME_MAP[ext]
    if format_name:
        fmt_lower = format_name.lower()
        if "webm" in fmt_lower:
            return "video/webm"
        if "matroska" in fmt_lower:
            return "video/x-matroska"
        if "mp4" in fmt_lower or "mov" in fmt_lower:
            return "video/mp4"
    return "application/octet-stream"


class FFmpegVideoAnalyzer(VideoAnalyzer):
    """Extracts video metadata via FFprobe and thumbnails via FFmpeg."""

    def probe_metadata(self, file_path: Path) -> dict[str, Any]:
        settings = get_settings()
        cmd = [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(file_path),
        ]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=settings.FFPROBE_TIMEOUT_SECONDS,
                check=False,
            )
        except FileNotFoundError as exc:
            raise AppException(
                "FFprobe is not installed or unavailable on PATH.",
                status_code=503,
                error_code="ffprobe_unavailable",
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise ValidationError("Timed out while inspecting video metadata.") from exc

        if result.returncode != 0 or not result.stdout.strip():
            raise ValidationError("Uploaded file is not a valid or readable video.")

        try:
            probe_data = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise ValidationError("Failed to parse video metadata from FFprobe.") from exc

        streams = probe_data.get("streams") or []
        format_info = probe_data.get("format") or {}

        video_stream = next(
            (s for s in streams if s.get("codec_type") == "video"),
            None,
        )
        if video_stream is None:
            raise ValidationError("Uploaded file does not contain a valid video stream.")

        audio_stream = next(
            (s for s in streams if s.get("codec_type") == "audio"),
            None,
        )

        raw_duration = format_info.get("duration") or video_stream.get("duration")
        duration_seconds: float | None = None
        if raw_duration is not None:
            try:
                duration_seconds = round(float(raw_duration), 3)
            except (TypeError, ValueError):
                duration_seconds = None

        width = video_stream.get("width")
        height = video_stream.get("height")
        frame_rate = _parse_frame_rate(
            video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate")
        )
        container_format = format_info.get("format_name")
        ext = file_path.suffix.lower()

        if container_format:
            fmt_tokens = {tok.strip().lower() for tok in container_format.split(",")}
            supported_tokens = set(_FORMAT_EXTENSIONS_MAP.keys())
            if not (fmt_tokens & supported_tokens):
                raise ValidationError(
                    f"Unsupported container format '{container_format}'. Supported: MP4, MOV, WebM, MKV."
                )

        audio_duration: float | None = None
        audio_sample_rate: int | None = None
        audio_channels: int | None = None
        audio_channel_layout: str | None = None
        if audio_stream is not None:
            raw_sr = audio_stream.get("sample_rate")
            if raw_sr is not None:
                try:
                    audio_sample_rate = int(raw_sr)
                except (TypeError, ValueError):
                    audio_sample_rate = None
            raw_ch = audio_stream.get("channels")
            if raw_ch is not None:
                try:
                    audio_channels = int(raw_ch)
                except (TypeError, ValueError):
                    audio_channels = None
            audio_channel_layout = audio_stream.get("channel_layout")
            raw_adur = audio_stream.get("duration")
            if raw_adur is not None:
                try:
                    audio_duration = round(float(raw_adur), 3)
                except (TypeError, ValueError):
                    audio_duration = None

        file_size = file_path.stat().st_size if file_path.exists() else 0

        return {
            "duration_seconds": duration_seconds,
            "width": int(width) if width is not None else None,
            "height": int(height) if height is not None else None,
            "resolution": f"{width}x{height}" if width and height else None,
            "frame_rate": frame_rate,
            "video_codec": video_stream.get("codec_name"),
            "has_audio": audio_stream is not None,
            "audio_codec": audio_stream.get("codec_name") if audio_stream else None,
            "audio_sample_rate": audio_sample_rate,
            "audio_channels": audio_channels,
            "audio_channel_layout": audio_channel_layout,
            "audio_duration_seconds": audio_duration,
            "container_format": container_format,
            "detected_mime_type": _detect_mime_type(ext, container_format),
            "file_size_bytes": file_size,
        }

    def probe_any_media(self, file_path: Path) -> dict[str, Any]:
        """Probe video, image, or audio metadata safely via FFprobe."""
        settings = get_settings()
        ext = file_path.suffix.lower()
        if ext in settings.ALLOWED_VIDEO_EXTENSIONS:
            return self.probe_metadata(file_path)

        cmd = [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(file_path),
        ]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=settings.FFPROBE_TIMEOUT_SECONDS,
                check=False,
            )
        except FileNotFoundError as exc:
            raise AppException(
                "FFprobe is not installed or unavailable on PATH.",
                status_code=503,
                error_code="ffprobe_unavailable",
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise ValidationError("Timed out while inspecting media metadata.") from exc

        if result.returncode != 0 or not result.stdout.strip():
            raise ValidationError("Uploaded file is not a valid or readable media file.")

        probe_data = json.loads(result.stdout)
        streams = probe_data.get("streams") or []
        format_info = probe_data.get("format") or {}
        file_size = file_path.stat().st_size if file_path.exists() else 0

        if ext in settings.ALLOWED_IMAGE_EXTENSIONS:
            video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
            if video_stream is None:
                raise ValidationError("Uploaded file is not a valid image.")
            mime_map = {
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
                ".webp": "image/webp",
            }
            w = video_stream.get("width")
            h = video_stream.get("height")
            return {
                "duration_seconds": 5.0,
                "width": int(w) if w is not None else None,
                "height": int(h) if h is not None else None,
                "resolution": f"{w}x{h}" if w and h else None,
                "frame_rate": None,
                "video_codec": video_stream.get("codec_name"),
                "has_audio": False,
                "audio_codec": None,
                "container_format": format_info.get("format_name"),
                "detected_mime_type": mime_map.get(ext, "image/jpeg"),
                "file_size_bytes": file_size,
            }

        audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        if audio_stream is None:
            raise ValidationError("Uploaded file does not contain a valid audio stream.")
        raw_dur = format_info.get("duration") or audio_stream.get("duration")
        dur = round(float(raw_dur), 3) if raw_dur is not None else None
        audio_mime = {
            ".mp3": "audio/mpeg",
            ".wav": "audio/wav",
            ".aac": "audio/aac",
            ".m4a": "audio/mp4",
        }
        return {
            "duration_seconds": dur,
            "width": None,
            "height": None,
            "resolution": None,
            "frame_rate": None,
            "video_codec": None,
            "has_audio": True,
            "audio_codec": audio_stream.get("codec_name"),
            "container_format": format_info.get("format_name"),
            "detected_mime_type": audio_mime.get(ext, "audio/mpeg"),
            "file_size_bytes": file_size,
        }

    def generate_thumbnail(
        self,
        file_path: Path,
        output_path: Path,
        timestamp_sec: float = 0.0,
    ) -> Path:
        settings = get_settings()
        safe_ts = max(0.0, timestamp_sec)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        for candidate_ts in (safe_ts, 0.0) if safe_ts > 0.0 else (0.0,):
            cmd = [
                "ffmpeg",
                "-y",
                "-ss",
                f"{candidate_ts:.3f}",
                "-i",
                str(file_path),
                "-frames:v",
                "1",
                "-vf",
                "scale=480:-2",
                "-q:v",
                "4",
                str(output_path),
            ]
            try:
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=settings.FFMPEG_TIMEOUT_SECONDS,
                    check=False,
                )
            except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
                logger.warning("Thumbnail generation failed for %s: %s", file_path.name, exc)
                raise AppException(
                    "Thumbnail generation failed.",
                    status_code=500,
                    error_code="thumbnail_failed",
                ) from exc

            if result.returncode == 0 and output_path.is_file() and output_path.stat().st_size > 0:
                return output_path

        raise AppException(
            "FFmpeg could not extract a thumbnail frame.",
            status_code=500,
            error_code="thumbnail_failed",
        )
