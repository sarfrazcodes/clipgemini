from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.services.video.ffmpeg_analyzer import FFmpegVideoAnalyzer


class RenderQCReport(BaseModel):
    ok: bool = True
    video_path: str
    width: int = 0
    height: int = 0
    fps: float | None = None
    duration_seconds: float = 0.0
    video_codec: str = ""
    pixel_format: str = ""
    has_audio: bool = False
    audio_mean_db: float | None = None
    audio_max_db: float | None = None
    black_intervals: list[tuple[float, float]] = Field(default_factory=list)
    frozen_intervals: list[tuple[float, float]] = Field(default_factory=list)
    extracted_frames: list[str] = Field(default_factory=list)
    contact_sheet_path: str | None = None
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


_BLACK_RE = re.compile(r"black_start:([\d.]+)\s+black_end:([\d.]+)")
_FREEZE_START_RE = re.compile(r"lavfi\.freezedetect\.freeze_start:\s*([\d.]+)")
_FREEZE_END_RE = re.compile(r"lavfi\.freezedetect\.freeze_end:\s*([\d.]+)")
_MEAN_VOL_RE = re.compile(r"mean_volume:\s*([-\d.]+)\s*dB")
_MAX_VOL_RE = re.compile(r"max_volume:\s*([-\d.]+)\s*dB")


class RenderQCService:
    """
    Post-render FFmpeg/FFprobe quality verification and proof-frame extraction.
    Adapted from MIT video-editing-skills/render-qc and claude-video-studio/video_tools concepts.
    """

    def __init__(self, analyzer: FFmpegVideoAnalyzer | None = None) -> None:
        self.analyzer = analyzer or FFmpegVideoAnalyzer()

    def verify_and_extract_frames(
        self,
        *,
        video_path: Path,
        expected_width: int | None = None,
        expected_height: int | None = None,
        expected_min_duration: float = 0.2,
        work_dir: Path | None = None,
        num_frames: int = 5,
    ) -> RenderQCReport:
        errors: list[str] = []
        warnings: list[str] = []

        if not video_path.is_file() or video_path.stat().st_size == 0:
            return RenderQCReport(
                ok=False,
                video_path=str(video_path),
                errors=["Rendered MP4 file is missing or empty."],
            )

        settings = get_settings()
        meta = self.analyzer.probe_metadata(video_path)
        width = int(meta.get("width") or 0)
        height = int(meta.get("height") or 0)
        fps = meta.get("fps")
        duration = float(meta.get("duration_seconds") or 0.0)
        has_audio = bool(meta.get("has_audio"))

        # Probe exact codec / pix_fmt
        video_codec = ""
        pixel_format = ""
        try:
            probe = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=codec_name,pix_fmt",
                    "-of",
                    "json",
                    str(video_path),
                ],
                capture_output=True,
                text=True,
                timeout=settings.FFPROBE_TIMEOUT_SECONDS,
            )
            if probe.returncode == 0:
                streams = json.loads(probe.stdout).get("streams") or []
                if streams:
                    video_codec = str(streams[0].get("codec_name") or "")
                    pixel_format = str(streams[0].get("pix_fmt") or "")
        except Exception as exc:
            warnings.append(f"Detailed stream probe warning: {exc}")

        if duration < expected_min_duration:
            errors.append(
                f"Output duration {duration:.2f}s is below expected minimum {expected_min_duration:.2f}s."
            )
        if expected_width and width != expected_width:
            errors.append(f"Width mismatch: got {width}, expected {expected_width}.")
        if expected_height and height != expected_height:
            errors.append(f"Height mismatch: got {height}, expected {expected_height}.")
        if pixel_format and pixel_format not in ("yuv420p", "yuvj420p"):
            warnings.append(f"Non-standard pixel format '{pixel_format}' may fail on mobile players.")

        # Detect black frames and frozen intervals via FFmpeg filters
        black_intervals: list[tuple[float, float]] = []
        frozen_intervals: list[tuple[float, float]] = []
        try:
            vf_proc = subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "info",
                    "-i",
                    str(video_path),
                    "-vf",
                    "blackdetect=d=0.35:pix_th=0.10,freezedetect=n=-50dB:d=3.0",
                    "-an",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                timeout=settings.FFMPEG_TIMEOUT_SECONDS,
            )
            stderr = vf_proc.stderr or ""
            for m in _BLACK_RE.finditer(stderr):
                b0, b1 = float(m.group(1)), float(m.group(2))
                black_intervals.append((b0, b1))
                if b0 <= 0.05 and b1 >= 0.35:
                    warnings.append(
                        f"Render opens on black/dark frames ({b0:.2f}s-{b1:.2f}s)."
                    )
            starts = [float(m.group(1)) for m in _FREEZE_START_RE.finditer(stderr)]
            ends = [float(m.group(1)) for m in _FREEZE_END_RE.finditer(stderr)]
            for idx, fs in enumerate(starts):
                fe = ends[idx] if idx < len(ends) else duration
                frozen_intervals.append((fs, fe))
                warnings.append(f"Long frozen interval detected ({fs:.2f}s-{fe:.2f}s).")
        except Exception as exc:
            warnings.append(f"Visual detect pass warning: {exc}")

        # Audio loudness & clipping check
        audio_mean_db: float | None = None
        audio_max_db: float | None = None
        if has_audio:
            try:
                af_proc = subprocess.run(
                    [
                        "ffmpeg",
                        "-i",
                        str(video_path),
                        "-af",
                        "volumedetect",
                        "-vn",
                        "-f",
                        "null",
                        "-",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=settings.FFMPEG_TIMEOUT_SECONDS,
                )
                stderr_a = af_proc.stderr or ""
                m_mean = _MEAN_VOL_RE.search(stderr_a)
                m_max = _MAX_VOL_RE.search(stderr_a)
                if m_mean:
                    audio_mean_db = float(m_mean.group(1))
                if m_max:
                    audio_max_db = float(m_max.group(1))
                    if audio_max_db >= -0.1:
                        warnings.append(f"Audio true-peak high ({audio_max_db:.1f} dB; clipping risk).")
            except Exception as exc:
                warnings.append(f"Audio volumedetect warning: {exc}")

        # Extract representative full-res PNG frames + contact sheet if work_dir given
        extracted_frames: list[str] = []
        contact_sheet_path: str | None = None
        if work_dir is not None and duration > 0.1 and num_frames > 0:
            frames_dir = work_dir / "qc_frames"
            frames_dir.mkdir(parents=True, exist_ok=True)
            steps = max(1, num_frames)
            for idx in range(steps):
                frac = 0.05 if idx == 0 else (0.94 if idx == steps - 1 else idx / max(1, steps - 1))
                ts = round(min(max(0.05, duration * frac), max(0.05, duration - 0.05)), 3)
                out_png = frames_dir / f"frame_{idx + 1:02d}.png"
                proc = subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-ss",
                        f"{ts:.3f}",
                        "-i",
                        str(video_path),
                        "-frames:v",
                        "1",
                        str(out_png),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if proc.returncode == 0 and out_png.is_file() and out_png.stat().st_size > 0:
                    extracted_frames.append(str(out_png))

            if len(extracted_frames) >= 2:
                sheet = work_dir / "qc_contact_sheet.png"
                cols = len(extracted_frames)
                tile_proc = subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-i",
                        str(frames_dir / "frame_%02d.png"),
                        "-vf",
                        f"scale=360:-1,tile={cols}x1",
                        str(sheet),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if tile_proc.returncode == 0 and sheet.is_file():
                    contact_sheet_path = str(sheet)

        return RenderQCReport(
            ok=len(errors) == 0,
            video_path=str(video_path),
            width=width,
            height=height,
            fps=fps,
            duration_seconds=round(duration, 3),
            video_codec=video_codec,
            pixel_format=pixel_format,
            has_audio=has_audio,
            audio_mean_db=audio_mean_db,
            audio_max_db=audio_max_db,
            black_intervals=black_intervals,
            frozen_intervals=frozen_intervals,
            extracted_frames=extracted_frames,
            contact_sheet_path=contact_sheet_path,
            warnings=warnings,
            errors=errors,
        )
