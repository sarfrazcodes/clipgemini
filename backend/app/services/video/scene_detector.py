from dataclasses import dataclass
from pathlib import Path
import re
import subprocess

from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.core.logging import get_logger

logger = get_logger(__name__)

_PTS_TIME_RE = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")


@dataclass(frozen=True)
class DetectedScene:
    scene_index: int
    start_time: float
    end_time: float
    representative_frame_timestamp: float


class VideoSceneDetector:
    """Detects scene boundaries using FFmpeg's scene change filter."""

    def detect_scenes(
        self,
        video_path: Path,
        duration_seconds: float,
        threshold: float | None = None,
        min_scene_seconds: float | None = None,
    ) -> list[DetectedScene]:
        if duration_seconds <= 0:
            raise ValidationError("Cannot detect scenes on a video with zero duration.")

        settings = get_settings()
        scene_threshold = threshold if threshold is not None else settings.ANALYSIS_SCENE_THRESHOLD
        min_len = min_scene_seconds if min_scene_seconds is not None else settings.ANALYSIS_MIN_SCENE_SECONDS

        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(video_path),
            "-filter:v",
            f"select='gt(scene,{scene_threshold})',showinfo",
            "-f",
            "null",
            "-",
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
            raise AppException(
                "FFmpeg is not installed or unavailable on PATH.",
                status_code=503,
                error_code="ffmpeg_unavailable",
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise ValidationError("Timed out during scene detection.") from exc

        if result.returncode != 0:
            raise ValidationError("Failed to inspect video scenes; file may be corrupted.")

        raw_cuts = [float(match.group(1)) for match in _PTS_TIME_RE.finditer(result.stderr)]
        boundaries: list[float] = [0.0]
        for cut in sorted(raw_cuts):
            if cut <= 0.0 or cut >= duration_seconds:
                continue
            if cut - boundaries[-1] >= min_len and (duration_seconds - cut) >= min_len:
                boundaries.append(round(cut, 3))
        boundaries.append(round(duration_seconds, 3))

        scenes: list[DetectedScene] = []
        for idx in range(len(boundaries) - 1):
            start = boundaries[idx]
            end = boundaries[idx + 1]
            if end <= start:
                continue
            midpoint = round((start + end) / 2.0, 3)
            scenes.append(
                DetectedScene(
                    scene_index=len(scenes),
                    start_time=start,
                    end_time=end,
                    representative_frame_timestamp=midpoint,
                )
            )

        if not scenes:
            midpoint = round(duration_seconds / 2.0, 3)
            scenes.append(
                DetectedScene(
                    scene_index=0,
                    start_time=0.0,
                    end_time=round(duration_seconds, 3),
                    representative_frame_timestamp=midpoint,
                )
            )

        return scenes
