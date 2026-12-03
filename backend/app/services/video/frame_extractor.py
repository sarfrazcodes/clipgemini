from dataclasses import dataclass
from pathlib import Path
import subprocess

from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.core.logging import get_logger
from app.services.storage.base import StorageProvider
from app.services.video.scene_detector import DetectedScene

logger = get_logger(__name__)


@dataclass(frozen=True)
class ExtractedFrame:
    frame_index: int
    scene_index: int
    timestamp_sec: float
    file_path: Path


class FrameExtractionService:
    """Extracts scaled, compressed representative JPEG frames for AI vision analysis."""

    def select_timestamps(
        self,
        duration_seconds: float,
        scenes: list[DetectedScene],
        max_frames: int | None = None,
    ) -> list[tuple[int, float]]:
        settings = get_settings()
        limit = max_frames if max_frames is not None else settings.ANALYSIS_MAX_FRAMES
        max_valid_ts = max(0.0, round(duration_seconds - 0.05, 3))

        selected: list[tuple[int, float]] = []

        def _is_duplicate(ts: float) -> bool:
            return any(abs(existing_ts - ts) < 0.25 for _, existing_ts in selected)

        for scene in scenes:
            if len(selected) >= limit:
                break
            ts = min(max(0.0, scene.representative_frame_timestamp), max_valid_ts)
            if not _is_duplicate(ts):
                selected.append((scene.scene_index, round(ts, 3)))

        if len(selected) < limit and duration_seconds > 0.5:
            # Fill remaining frame budget with evenly spaced chronological samples
            # so continuous scenes with multiple activities have temporal coverage.
            slots = min(limit, max(2, int(round(duration_seconds * 2))))
            for i in range(slots):
                if len(selected) >= limit:
                    break
                candidate = round((duration_seconds * (i + 0.5)) / slots, 3)
                candidate = min(max(0.0, candidate), max_valid_ts)
                if not _is_duplicate(candidate):
                    scene_idx = self._find_scene_index(scenes, candidate)
                    selected.append((scene_idx, candidate))

        selected.sort(key=lambda item: item[1])
        return selected[:limit]

    @staticmethod
    def _find_scene_index(scenes: list[DetectedScene], timestamp: float) -> int:
        for scene in scenes:
            if scene.start_time <= timestamp <= scene.end_time:
                return scene.scene_index
        return scenes[-1].scene_index if scenes else 0

    def extract_frames(
        self,
        video_path: Path,
        project_id: str,
        asset_id: str,
        duration_seconds: float,
        scenes: list[DetectedScene],
        storage: StorageProvider,
    ) -> list[ExtractedFrame]:
        settings = get_settings()
        targets = self.select_timestamps(duration_seconds, scenes)
        extracted: list[ExtractedFrame] = []

        for idx, (scene_idx, ts) in enumerate(targets):
            frame_path = storage.allocate_temp_path(
                f"{project_id}/analysis_{asset_id}/frame_{idx:02d}.jpg"
            )
            cmd = [
                "ffmpeg",
                "-y",
                "-ss",
                f"{ts:.3f}",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-vf",
                f"scale={settings.ANALYSIS_FRAME_WIDTH}:-2",
                "-q:v",
                "5",
                str(frame_path),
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
                self.cleanup_frames(extracted)
                raise AppException(
                    "FFmpeg is not installed or unavailable on PATH.",
                    status_code=503,
                    error_code="ffmpeg_unavailable",
                ) from exc
            except subprocess.TimeoutExpired as exc:
                self.cleanup_frames(extracted)
                raise ValidationError("Timed out while extracting analysis frames.") from exc

            if result.returncode == 0 and frame_path.is_file() and frame_path.stat().st_size > 0:
                extracted.append(
                    ExtractedFrame(
                        frame_index=idx,
                        scene_index=scene_idx,
                        timestamp_sec=ts,
                        file_path=frame_path,
                    )
                )

        if not extracted:
            raise ValidationError("Could not extract any valid frames from the video.")

        return extracted

    @staticmethod
    def cleanup_frames(frames: list[ExtractedFrame]) -> None:
        for frame in frames:
            if frame.file_path.is_file():
                try:
                    frame.file_path.unlink()
                except OSError:
                    logger.warning("Failed to delete temporary analysis frame %s", frame.file_path)
