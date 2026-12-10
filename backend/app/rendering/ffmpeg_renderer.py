from collections.abc import Callable
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any

from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.core.logging import get_logger
from app.models.render_job import RenderJobStage
from app.rendering.base import VideoRenderer
from app.schemas.editing_plan import (
    AudioEnvelopeSpec,
    AudioTrackSpec,
    EditingPlanDocument,
    LogoOverlaySpec,
    SfxEventSpec,
    TimelineClipSpec,
    VoiceoverTrackSpec,
)
from app.services.storage.base import StorageCategory, StorageProvider
from app.services.transcription.subtitle_service import (
    SubtitleStyleConfig,
    SubtitleSyncService,
    escape_ffmpeg_filter_path,
)
from app.services.video.ffmpeg_analyzer import FFmpegVideoAnalyzer

logger = get_logger(__name__)


class RenderCancelledError(AppException):
    def __init__(self) -> None:
        super().__init__(
            message="Render job was cancelled.",
            status_code=499,
            error_code="render_cancelled",
        )


class FFmpegRenderer(VideoRenderer):
    """Deterministic FFmpeg video renderer executing validated EditingPlanDocuments."""

    def __init__(self, analyzer: FFmpegVideoAnalyzer | None = None) -> None:
        self.analyzer = analyzer or FFmpegVideoAnalyzer()

    def render(
        self,
        plan: EditingPlanDocument,
        asset_paths: dict[str, Path],
        output_path: Path,
    ) -> Path:
        """Simple synchronous render implementation satisfying VideoRenderer interface."""
        temp_dir = output_path.parent / f"tmp_{output_path.stem}"
        temp_dir.mkdir(parents=True, exist_ok=True)
        try:
            temp_out, _ = self._execute_pipeline(
                plan=plan,
                asset_paths=asset_paths,
                work_dir=temp_dir,
            )
            output_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(temp_out), str(output_path))
            return output_path
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def render_job(
        self,
        *,
        job_id: str,
        project_id: str,
        plan: EditingPlanDocument,
        asset_paths: dict[str, Path],
        storage: StorageProvider,
        captions_enabled: bool = False,
        subtitle_style: SubtitleStyleConfig | None = None,
        transcripts_by_asset_id: dict[str, list[Any]] | None = None,
        on_progress: Callable[[RenderJobStage, int], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Execute full render pipeline with real progress callbacks and atomic export."""
        work_dir = storage.allocate_temp_path(f"renders/{job_id}/placeholder").parent
        work_dir.mkdir(parents=True, exist_ok=True)

        try:
            temp_output, output_meta = self._execute_pipeline(
                plan=plan,
                asset_paths=asset_paths,
                work_dir=work_dir,
                captions_enabled=captions_enabled,
                subtitle_style=subtitle_style,
                transcripts_by_asset_id=transcripts_by_asset_id,
                on_progress=on_progress,
                is_cancelled=is_cancelled,
            )
            output_filename = f"clipgemini_{project_id[:8]}_{job_id[:8]}.mp4"
            output_key = storage.promote_temp_file(
                temp_output,
                StorageCategory.EXPORTS,
                f"{project_id}/{job_id}.mp4",
            )
            return {
                "output_storage_key": output_key,
                "output_filename": output_filename,
                "output_file_size": output_meta["file_size_bytes"],
                "output_duration": output_meta["duration_seconds"],
                "output_width": output_meta["width"],
                "output_height": output_meta["height"],
            }
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)

    def _execute_pipeline(
        self,
        *,
        plan: EditingPlanDocument,
        asset_paths: dict[str, Path],
        work_dir: Path,
        captions_enabled: bool = False,
        subtitle_style: SubtitleStyleConfig | None = None,
        transcripts_by_asset_id: dict[str, list[Any]] | None = None,
        on_progress: Callable[[RenderJobStage, int], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> tuple[Path, dict[str, Any]]:
        settings = get_settings()
        ordered_clips = sorted(
            [c for c in plan.clips if c.enabled],
            key=lambda c: c.sequence_index,
        )
        total_clips = len(ordered_clips)

        def _report(stage: RenderJobStage, pct: int) -> None:
            if on_progress is not None:
                on_progress(stage, max(0, min(100, pct)))

        def _check_cancel() -> None:
            if is_cancelled is not None and is_cancelled():
                raise RenderCancelledError()

        _report(RenderJobStage.PREPARING_CLIPS, 5)
        _check_cancel()

        subtitle_service = SubtitleSyncService()
        active_style = subtitle_style or SubtitleStyleConfig()
        has_timeline_captions = bool(
            (captions_enabled and plan.captions and any(c.enabled and c.text.strip() for c in plan.captions))
            or (plan.overlay_graphics and any(g.enabled and g.title.strip() for g in plan.overlay_graphics))
        )

        mute_orig = bool(plan.background_music and plan.background_music.mute_original_audio)
        orig_vol_scale = (
            plan.background_music.original_audio_volume
            if plan.background_music is not None
            else 1.0
        )

        normalized_files: list[Path] = []
        for idx, clip in enumerate(ordered_clips):
            _check_cancel()
            source_path = asset_paths[clip.asset_id]
            is_image = clip.item_type == "image"
            if is_image or mute_orig:
                has_audio = False
            else:
                source_meta = self.analyzer.probe_metadata(source_path)
                has_audio = (
                    bool(source_meta.get("audio_codec"))
                    and not clip.muted
                    and clip.volume > 0.0
                    and orig_vol_scale > 0.0
                )

            ass_path: Path | None = None
            if (
                not has_timeline_captions
                and subtitle_service is not None
                and transcripts_by_asset_id
                and not is_image
            ):
                words = transcripts_by_asset_id.get(clip.asset_id, [])
                if words:
                    mapped = subtitle_service.map_words_for_clip(
                        words=words, clip=clip, clip_local=True
                    )
                    cues = subtitle_service.group_words_into_cues(
                        mapped,
                        include_speaker_labels=active_style.include_speaker_labels,
                        max_end_time=clip.clip_duration_seconds,
                    )
                    if cues:
                        ass_content = subtitle_service.render_ass(
                            cues,
                            style=active_style,
                            play_res_x=plan.width,
                            play_res_y=plan.height,
                        )
                        ass_path = work_dir / f"subs_{idx:03d}.ass"
                        ass_path.write_text(ass_content, encoding="utf-8")

            clip_out = work_dir / f"norm_{idx:03d}.mp4"
            base_pct = 10 + int((idx / total_clips) * 65)
            span_pct = max(5, int(65 / total_clips))

            _report(RenderJobStage.TRIMMING_CLIPS, base_pct)
            self._render_normalized_clip(
                clip=clip,
                source_path=source_path,
                has_audio=has_audio,
                target_width=plan.width,
                target_height=plan.height,
                target_fps=plan.target_fps,
                output_path=clip_out,
                timeout_seconds=settings.RENDER_CLIP_TIMEOUT_SECONDS,
                ass_subtitle_path=ass_path,
                on_clip_fraction=lambda frac, bp=base_pct, sp=span_pct: _report(
                    RenderJobStage.NORMALIZING_VIDEO,
                    bp + int(frac * sp),
                ),
                is_cancelled=is_cancelled,
            )
            normalized_files.append(clip_out)

        _check_cancel()
        _report(RenderJobStage.CONCATENATING_CLIPS, 80)

        timeline_ass_path: Path | None = None
        if has_timeline_captions:
            total_est = (
                plan.estimated_duration_seconds
                if plan.estimated_duration_seconds > 0
                else sum(c.clip_duration_seconds for c in ordered_clips)
            )
            ass_caps = plan.captions if captions_enabled else []
            ass_text = subtitle_service.render_caption_items_ass(
                ass_caps,
                play_res_x=plan.width,
                play_res_y=plan.height,
                max_duration_sec=total_est if total_est > 0 else None,
                overlay_graphics=plan.overlay_graphics,
            )
            if ass_text:
                timeline_ass_path = work_dir / "timeline_captions.ass"
                timeline_ass_path.write_text(ass_text, encoding="utf-8")

        has_transitions = any(
            i < len(ordered_clips) - 1
            and ordered_clips[i].transition.enabled
            and ordered_clips[i].transition.type != "cut"
            and ordered_clips[i].transition.duration_seconds > 0.0
            for i in range(len(ordered_clips))
        )

        bg_music = plan.background_music
        bg_music_path = (
            asset_paths.get(bg_music.asset_id)
            if bg_music and bg_music.asset_id
            else None
        )
        vo_spec = plan.voiceover
        vo_path = (
            asset_paths.get(vo_spec.asset_id)
            if vo_spec and vo_spec.asset_id
            else None
        )
        logo_spec = plan.logo_overlay
        logo_path = (
            asset_paths.get(logo_spec.asset_id)
            if logo_spec and logo_spec.asset_id
            else None
        )
        sfx_events = list(plan.sfx_events or [])[:12]

        temp_final = work_dir / "final_output.mp4"
        _report(RenderJobStage.ENCODING_FINAL, 85)

        needs_final_pass = bool(
            bg_music_path is not None
            or vo_path is not None
            or logo_path is not None
            or sfx_events
        )

        if has_transitions and len(normalized_files) > 1:
            assembled_path = work_dir / "assembled_transitions.mp4"
            self._assemble_with_transitions(
                normalized_files=normalized_files,
                clips=ordered_clips,
                target_fps=plan.target_fps,
                output_path=assembled_path,
                timeout_seconds=settings.RENDER_CONCAT_TIMEOUT_SECONDS,
                is_cancelled=is_cancelled,
            )
            if needs_final_pass or timeline_ass_path is not None:
                self._apply_final_audio_and_subtitles(
                    video_path=assembled_path,
                    output_path=temp_final,
                    bg_music=bg_music if bg_music_path is not None else None,
                    bg_music_path=bg_music_path,
                    audio_envelope=plan.audio_envelope,
                    voiceover=vo_spec if vo_path is not None else None,
                    voiceover_path=vo_path,
                    logo_overlay=logo_spec if logo_path is not None else None,
                    logo_path=logo_path,
                    target_width=plan.width,
                    sfx_events=sfx_events,
                    work_dir=work_dir,
                    timeline_ass_path=timeline_ass_path,
                    timeout_seconds=settings.RENDER_CONCAT_TIMEOUT_SECONDS,
                    is_cancelled=is_cancelled,
                )
            else:
                shutil.move(str(assembled_path), str(temp_final))
        elif needs_final_pass:
            concat_list = work_dir / "concat.txt"
            concat_lines = [
                f"file '{p.resolve().as_posix()}'" for p in normalized_files
            ]
            concat_list.write_text("\n".join(concat_lines), encoding="utf-8")
            assembled_path = work_dir / "assembled_concat.mp4"
            self._concatenate_clips(
                concat_list_path=concat_list,
                output_path=assembled_path,
                timeout_seconds=settings.RENDER_CONCAT_TIMEOUT_SECONDS,
                timeline_ass_path=None,
                is_cancelled=is_cancelled,
            )
            self._apply_final_audio_and_subtitles(
                video_path=assembled_path,
                output_path=temp_final,
                bg_music=bg_music if bg_music_path is not None else None,
                bg_music_path=bg_music_path,
                audio_envelope=plan.audio_envelope,
                voiceover=vo_spec if vo_path is not None else None,
                voiceover_path=vo_path,
                logo_overlay=logo_spec if logo_path is not None else None,
                logo_path=logo_path,
                target_width=plan.width,
                sfx_events=sfx_events,
                work_dir=work_dir,
                timeline_ass_path=timeline_ass_path,
                timeout_seconds=settings.RENDER_CONCAT_TIMEOUT_SECONDS,
                is_cancelled=is_cancelled,
            )
        else:
            concat_list = work_dir / "concat.txt"
            concat_lines = [
                f"file '{p.resolve().as_posix()}'" for p in normalized_files
            ]
            concat_list.write_text("\n".join(concat_lines), encoding="utf-8")
            self._concatenate_clips(
                concat_list_path=concat_list,
                output_path=temp_final,
                timeout_seconds=settings.RENDER_CONCAT_TIMEOUT_SECONDS,
                timeline_ass_path=timeline_ass_path,
                is_cancelled=is_cancelled,
            )

        _check_cancel()
        _report(RenderJobStage.VALIDATING_OUTPUT, 95)
        output_meta = self._validate_rendered_output(
            output_path=temp_final,
            expected_width=plan.width,
            expected_height=plan.height,
        )
        _report(RenderJobStage.COMPLETED, 100)
        return temp_final, output_meta

    def _render_normalized_clip(
        self,
        *,
        clip: TimelineClipSpec,
        source_path: Path,
        has_audio: bool,
        target_width: int,
        target_height: int,
        target_fps: int,
        output_path: Path,
        timeout_seconds: int,
        ass_subtitle_path: Path | None = None,
        on_clip_fraction: Callable[[float], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> None:
        settings = get_settings()
        raw_duration = clip.source_end_sec - clip.source_start_sec
        expected_duration = max(0.05, raw_duration / clip.playback_speed)
        speed = clip.playback_speed

        subtitle_filter = ""
        if ass_subtitle_path is not None and ass_subtitle_path.is_file():
            escaped_ass = escape_ffmpeg_filter_path(str(ass_subtitle_path.resolve()))
            subtitle_filter = f",ass='{escaped_ass}'"

        if clip.item_type == "image":
            video_filter = self._build_image_motion_filter(
                clip=clip,
                target_width=target_width,
                target_height=target_height,
                target_fps=target_fps,
                expected_duration=expected_duration,
                subtitle_filter=subtitle_filter,
            )
            cmd: list[str] = [
                "ffmpeg",
                "-y",
                "-i",
                str(source_path),
            ]
        else:
            video_filter = self._build_video_motion_filter(
                clip=clip,
                speed=speed,
                expected_duration=expected_duration,
                target_width=target_width,
                target_height=target_height,
                target_fps=target_fps,
                subtitle_filter=subtitle_filter,
            )
            cmd = [
                "ffmpeg",
                "-y",
                "-ss",
                f"{clip.source_start_sec:.3f}",
                "-t",
                f"{raw_duration:.3f}",
                "-i",
                str(source_path),
            ]

        if has_audio:
            vol_filter = f",volume={clip.volume:.3f}" if abs(clip.volume - 1.0) > 0.01 else ""
            audio_filter = (
                f"[0:a]atempo={speed:.4f}{vol_filter},aresample=48000,"
                f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[aout]"
            )
            filter_complex = f"{video_filter};{audio_filter}"
        else:
            cmd.extend(
                [
                    "-f",
                    "lavfi",
                    "-t",
                    f"{expected_duration:.3f}",
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=48000",
                ]
            )
            audio_filter = (
                "[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[aout]"
            )
            filter_complex = f"{video_filter};{audio_filter}"

        cmd.extend(
            [
                "-filter_complex",
                filter_complex,
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                "-c:v",
                "libx264",
                "-preset",
                settings.RENDER_VIDEO_PRESET,
                "-crf",
                str(settings.RENDER_VIDEO_CRF),
                "-threads",
                str(settings.RENDER_FFMPEG_THREADS),
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-shortest",
                "-progress",
                "pipe:1",
                "-nostats",
                str(output_path),
            ]
        )

        self._run_ffmpeg_with_progress(
            cmd=cmd,
            expected_duration_sec=expected_duration,
            timeout_seconds=timeout_seconds,
            on_fraction=on_clip_fraction,
            is_cancelled=is_cancelled,
        )

    def _concatenate_clips(
        self,
        *,
        concat_list_path: Path,
        output_path: Path,
        timeout_seconds: int,
        timeline_ass_path: Path | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> None:
        settings = get_settings()
        if timeline_ass_path is not None and timeline_ass_path.is_file():
            escaped_ass = escape_ffmpeg_filter_path(str(timeline_ass_path.resolve()))
            cmd = [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list_path),
                "-vf",
                f"ass='{escaped_ass}'",
                "-c:v",
                "libx264",
                "-preset",
                settings.RENDER_VIDEO_PRESET,
                "-crf",
                str(settings.RENDER_VIDEO_CRF),
                "-threads",
                str(settings.RENDER_FFMPEG_THREADS),
                "-c:a",
                "copy",
                "-movflags",
                "+faststart",
                "-progress",
                "pipe:1",
                "-nostats",
                str(output_path),
            ]
        else:
            cmd = [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list_path),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                "-progress",
                "pipe:1",
                "-nostats",
                str(output_path),
            ]
        self._run_ffmpeg_with_progress(
            cmd=cmd,
            expected_duration_sec=1.0,
            timeout_seconds=timeout_seconds,
            on_fraction=None,
            is_cancelled=is_cancelled,
        )

    def _assemble_with_transitions(
        self,
        *,
        normalized_files: list[Path],
        clips: list[TimelineClipSpec],
        target_fps: int,
        output_path: Path,
        timeout_seconds: int,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> None:
        settings = get_settings()
        xfade_map = {
            "cross_dissolve": "fade",
            "fade_through_black": "fadeblack",
            "wipe_left": "wipeleft",
            "slide_left": "slideleft",
            "slide_right": "slideright",
            "circle_open": "circleopen",
            "radial": "radial",
            "flash_white": "fadewhite",
            "flash_black": "fadeblack",
            "zoom_transition": "zoomin",
            "whip_pan": "smoothleft",
            "blur_transition": "hblur",
            "glitch": "pixelize",
        }

        durations = [
            float(
                self.analyzer.probe_metadata(p).get("duration_seconds")
                or clips[i].clip_duration_seconds
            )
            for i, p in enumerate(normalized_files)
        ]

        cmd: list[str] = ["ffmpeg", "-y"]
        for p in normalized_files:
            cmd.extend(["-i", str(p)])

        filter_parts: list[str] = []
        for i in range(len(normalized_files)):
            filter_parts.append(
                f"[{i}:v]setpts=PTS-STARTPTS,fps={target_fps},settb=1/{target_fps}[v{i}]"
            )
            filter_parts.append(f"[{i}:a]asetpts=PTS-STARTPTS[a{i}]")

        v_prev = "[v0]"
        a_prev = "[a0]"
        cum_dur = durations[0]

        for i in range(1, len(normalized_files)):
            trans = clips[i - 1].transition
            dur_i = durations[i]
            if trans.enabled and trans.type in xfade_map and trans.duration_seconds > 0.0:
                d = min(trans.duration_seconds, cum_dur * 0.45, dur_i * 0.45)
                if d >= 0.08:
                    offset = max(0.01, cum_dur - d)
                    xf_name = xfade_map[trans.type]
                    v_out = f"[vx{i}]"
                    a_out = f"[ax{i}]"
                    filter_parts.append(
                        f"{v_prev}[v{i}]xfade=transition={xf_name}:duration={d:.3f}:offset={offset:.3f}{v_out}"
                    )
                    filter_parts.append(
                        f"{a_prev}[a{i}]acrossfade=d={d:.3f}:c1=tri:c2=tri{a_out}"
                    )
                    v_prev = v_out
                    a_prev = a_out
                    cum_dur = cum_dur + dur_i - d
                    continue

            v_out = f"[vx{i}]"
            a_out = f"[ax{i}]"
            filter_parts.append(f"{v_prev}[v{i}]concat=n=2:v=1:a=0{v_out}")
            filter_parts.append(f"{a_prev}[a{i}]concat=n=2:v=0:a=1{a_out}")
            v_prev = v_out
            a_prev = a_out
            cum_dur = cum_dur + dur_i

        filter_parts.append(f"{v_prev}format=yuv420p[vfinal]")
        filter_parts.append(
            f"{a_prev}aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[afinal]"
        )

        cmd.extend(
            [
                "-filter_complex",
                ";".join(filter_parts),
                "-map",
                "[vfinal]",
                "-map",
                "[afinal]",
                "-c:v",
                "libx264",
                "-preset",
                settings.RENDER_VIDEO_PRESET,
                "-crf",
                str(settings.RENDER_VIDEO_CRF),
                "-threads",
                str(settings.RENDER_FFMPEG_THREADS),
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                "-progress",
                "pipe:1",
                "-nostats",
                str(output_path),
            ]
        )

        self._run_ffmpeg_with_progress(
            cmd=cmd,
            expected_duration_sec=max(1.0, cum_dur),
            timeout_seconds=timeout_seconds,
            on_fraction=None,
            is_cancelled=is_cancelled,
        )

    def _build_zoompan_motion_stage(
        self,
        *,
        clip: TimelineClipSpec,
        target_width: int,
        target_height: int,
        target_fps: int,
        expected_duration: float,
        up_scale: float,
        is_still_image: bool,
    ) -> str:
        """Build a shared, jitter-free FFmpeg zoompan motion pipeline for videos and stills."""
        d_frames = max(2, int(round(expected_duration * target_fps)))
        denom = max(1, d_frames - 1)
        up_w = int(round(target_width * up_scale))
        up_h = int(round(target_height * up_scale))
        up_w += up_w % 2
        up_h += up_h % 2

        if clip.fit_mode == "blur_bg":
            prep = (
                f"split=2[bg][fg];"
                f"[bg]scale={up_w}:{up_h}:force_original_aspect_ratio=increase,"
                f"crop={up_w}:{up_h},boxblur=16:2,setsar=1[bgb];"
                f"[fg]scale={up_w}:{up_h}:force_original_aspect_ratio=decrease,setsar=1[fgc];"
                f"[bgb][fgc]overlay=(W-w)/2:(H-h)/2,setsar=1"
            )
        elif clip.is_screenshot or clip.fit_mode == "contain":
            prep = (
                f"scale={up_w}:{up_h}:force_original_aspect_ratio=decrease,"
                f"pad={up_w}:{up_h}:(ow-iw)/2:(oh-ih)/2:color=#0b1120,setsar=1"
            )
        else:
            prep = (
                f"scale={up_w}:{up_h}:force_original_aspect_ratio=increase,"
                f"crop={up_w}:{up_h},setsar=1"
            )

        eff = clip.motion.effect
        inten = max(0.05, min(1.0, clip.motion.intensity))
        fx = max(0.1, min(0.9, clip.motion.focus_x))
        fy = max(0.1, min(0.9, clip.motion.focus_y))
        prog = f"min(1,on/{denom})"

        if clip.motion.keyframes and len(clip.motion.keyframes) >= 2:
            z0 = max(1.0, min(1.32, clip.motion.keyframes[0].zoom))
            z1 = max(1.0, min(1.32, clip.motion.keyframes[-1].zoom))
            fx = max(0.1, min(0.9, clip.motion.keyframes[-1].focus_x))
            fy = max(0.1, min(0.9, clip.motion.keyframes[-1].focus_y))
            z_expr = f"{z0:.3f}+({z1 - z0:.3f})*{prog}"
            x_expr = f"clip({fx:.2f}*iw-(iw/zoom/2),0,iw-iw/zoom)"
            y_expr = f"clip({fy:.2f}*ih-(ih/zoom/2),0,ih-ih/zoom)"
        elif eff in ("zoom_in", "push_in", "logo_reveal"):
            z_expr = f"1+{0.18 * inten:.3f}*{prog}"
            x_expr = f"clip({fx:.2f}*iw-(iw/zoom/2),0,iw-iw/zoom)"
            y_expr = f"clip({fy:.2f}*ih-(ih/zoom/2),0,ih-ih/zoom)"
        elif eff in ("zoom_out", "pull_back"):
            max_z = 1.0 + 0.18 * inten
            z_expr = f"{max_z:.3f}-{0.18 * inten:.3f}*{prog}"
            x_expr = f"clip({fx:.2f}*iw-(iw/zoom/2),0,iw-iw/zoom)"
            y_expr = f"clip({fy:.2f}*ih-(ih/zoom/2),0,ih-ih/zoom)"
        elif eff == "zoom_punch":
            punch_frames = max(2, int(round(d_frames * 0.35)))
            z_expr = f"1+{0.22 * inten:.3f}*(1-min(1,on/{punch_frames}))"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif eff in ("pan_left", "whip_pan"):
            z_expr = "1.14"
            x_expr = f"(iw-iw/zoom)*(1-{prog})"
            y_expr = "ih/2-(ih/zoom/2)"
        elif eff == "pan_right":
            z_expr = "1.14"
            x_expr = f"(iw-iw/zoom)*{prog}"
            y_expr = "ih/2-(ih/zoom/2)"
        elif eff == "pan_up":
            z_expr = "1.14"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = f"(ih-ih/zoom)*(1-{prog})"
        elif eff == "pan_down":
            z_expr = "1.14"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = f"(ih-ih/zoom)*{prog}"
        elif eff == "ken_burns":
            z_expr = f"1+{0.16 * inten:.3f}*{prog}"
            x_expr = f"(iw-iw/zoom)*(0.2+0.6*{prog})"
            y_expr = f"(ih-ih/zoom)*(0.3+0.4*{prog})"
        elif eff == "screenshot_feature_zoom":
            z_expr = f"1+{0.24 * max(0.25, inten):.3f}*{prog}"
            x_expr = f"clip({fx:.2f}*iw-(iw/zoom/2),0,iw-iw/zoom)"
            y_expr = f"clip({fy:.2f}*ih-(ih/zoom/2),0,ih-ih/zoom)"
        else:  # static_hold
            z_expr = "1"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"

        zp_d = d_frames if is_still_image else 1
        return (
            f"{prep},"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':"
            f"d={zp_d}:s={target_width}x{target_height}:fps={target_fps}"
        )

    def _build_video_motion_filter(
        self,
        *,
        clip: TimelineClipSpec,
        speed: float,
        expected_duration: float,
        target_width: int,
        target_height: int,
        target_fps: int,
        subtitle_filter: str,
    ) -> str:
        """Apply smooth GPU-free time-based zoom/pan motion on video streams without jitter."""
        eff = clip.motion.effect
        if eff == "static_hold" and not clip.motion.keyframes:
            if clip.fit_mode == "blur_bg":
                scale_crop = (
                    f"split=2[bg][fg];"
                    f"[bg]scale={target_width}:{target_height}:force_original_aspect_ratio=increase,"
                    f"crop={target_width}:{target_height},boxblur=16:2[bgb];"
                    f"[fg]scale={target_width}:{target_height}:force_original_aspect_ratio=decrease[fgc];"
                    f"[bgb][fgc]overlay=(W-w)/2:(H-h)/2"
                )
            elif clip.is_screenshot or clip.fit_mode == "contain":
                scale_crop = (
                    f"scale={target_width}:{target_height}:force_original_aspect_ratio=decrease,"
                    f"pad={target_width}:{target_height}:(ow-iw)/2:(oh-ih)/2:color=#0b1120"
                )
            else:
                scale_crop = (
                    f"scale={target_width}:{target_height}:force_original_aspect_ratio=increase,"
                    f"crop={target_width}:{target_height}"
                )
            return (
                f"[0:v]setpts=PTS/{speed:.4f},{scale_crop},"
                f"setsar=1,fps={target_fps}{subtitle_filter},format=yuv420p[vout]"
            )

        motion_stage = self._build_zoompan_motion_stage(
            clip=clip,
            target_width=target_width,
            target_height=target_height,
            target_fps=target_fps,
            expected_duration=expected_duration,
            up_scale=1.5,
            is_still_image=False,
        )
        return (
            f"[0:v]setpts=PTS/{speed:.4f},fps={target_fps},{motion_stage}"
            f"{subtitle_filter},format=yuv420p[vout]"
        )

    def _build_image_motion_filter(
        self,
        *,
        clip: TimelineClipSpec,
        target_width: int,
        target_height: int,
        target_fps: int,
        expected_duration: float,
        subtitle_filter: str,
    ) -> str:
        """Build deterministic, jitter-free FFmpeg zoompan motion filter for images/screenshots."""
        motion_stage = self._build_zoompan_motion_stage(
            clip=clip,
            target_width=target_width,
            target_height=target_height,
            target_fps=target_fps,
            expected_duration=expected_duration,
            up_scale=2.0,
            is_still_image=True,
        )
        return f"[0:v]{motion_stage}{subtitle_filter},format=yuv420p[vout]"

    def _generate_sfx_wav(self, sfx_type: str, dur: float, out_path: Path) -> bool:
        """Synthesize clean procedural SFX locally via FFmpeg lavfi (no GPU/credits)."""
        if out_path.is_file():
            return True
        if sfx_type == "bass_drop":
            expr = f"sine=f=75:d={dur:.2f}:r=48000"
            af = f"afade=t=in:st=0:d=0.02,afade=t=out:st=0.04:d={max(0.08, dur - 0.04):.2f},lowpass=f=180"
        elif sfx_type == "impact":
            expr = f"anoisesrc=d={dur:.2f}:c=brown:r=48000"
            af = f"lowpass=f=450,afade=t=in:st=0:d=0.01,afade=t=out:st=0.03:d={max(0.08, dur - 0.03):.2f}"
        elif sfx_type == "riser":
            expr = f"anoisesrc=d={dur:.2f}:c=pink:r=48000"
            af = f"bandpass=f=900:w=600,afade=t=in:st=0:d={max(0.08, dur - 0.05):.2f},afade=t=out:st={max(0.02, dur - 0.05):.2f}:d=0.05"
        elif sfx_type == "pop":
            expr = f"sine=f=560:d={dur:.2f}:r=48000"
            af = f"afade=t=out:st=0.02:d={max(0.05, dur - 0.02):.2f}"
        else:  # whoosh
            expr = f"anoisesrc=d={dur:.2f}:c=pink:r=48000"
            half = dur / 2.0
            af = f"bandpass=f=650:w=500,afade=t=in:st=0:d={half:.2f},afade=t=out:st={half:.2f}:d={half:.2f}"

        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            expr,
            "-af",
            f"{af},aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo",
            "-c:a",
            "pcm_s16le",
            str(out_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            return proc.returncode == 0 and out_path.is_file()
        except Exception:
            return False

    def _apply_final_audio_and_subtitles(
        self,
        *,
        video_path: Path,
        output_path: Path,
        bg_music: AudioTrackSpec | None,
        bg_music_path: Path | None,
        audio_envelope: AudioEnvelopeSpec | None = None,
        voiceover: VoiceoverTrackSpec | None = None,
        voiceover_path: Path | None = None,
        logo_overlay: LogoOverlaySpec | None = None,
        logo_path: Path | None = None,
        target_width: int = 1080,
        sfx_events: list[SfxEventSpec] | None = None,
        work_dir: Path | None = None,
        timeline_ass_path: Path | None,
        timeout_seconds: int,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> None:
        settings = get_settings()
        meta = self.analyzer.probe_metadata(video_path)
        video_dur = max(0.2, float(meta.get("duration_seconds") or 1.0))

        cmd: list[str] = ["ffmpeg", "-y", "-i", str(video_path)]
        filter_parts: list[str] = []
        next_input_idx = 1

        # Video chain: optional Logo Overlay + optional ASS Subtitles
        v_cur = "[0:v]"
        needs_v_encode = False

        if logo_overlay is not None and logo_path is not None and logo_path.is_file():
            needs_v_encode = True
            logo_idx = next_input_idx
            next_input_idx += 1
            cmd.extend(["-i", str(logo_path)])
            logo_w = max(48, int(round(target_width * logo_overlay.scale_ratio)))
            pos_map = {
                "top_left": "24:24",
                "top_right": "W-w-24:24",
                "bottom_left": "24:H-h-24",
                "bottom_right": "W-w-24:H-h-24",
                "center": "(W-w)/2:(H-h)/2",
            }
            xy = pos_map.get(logo_overlay.position, "W-w-24:24")
            filter_parts.append(
                f"[{logo_idx}:v]scale={logo_w}:-1,format=rgba,colorchannelmixer=aa={logo_overlay.opacity:.2f}[logo_rgba]"
            )
            enable_expr = ""
            if logo_overlay.end_time is not None and logo_overlay.end_time > logo_overlay.start_time:
                enable_expr = f":enable='between(t,{logo_overlay.start_time:.2f},{logo_overlay.end_time:.2f})'"
            filter_parts.append(f"{v_cur}[logo_rgba]overlay={xy}{enable_expr}[v_logo]")
            v_cur = "[v_logo]"

        if timeline_ass_path is not None and timeline_ass_path.is_file():
            needs_v_encode = True
            escaped_ass = escape_ffmpeg_filter_path(str(timeline_ass_path.resolve()))
            filter_parts.append(f"{v_cur}ass='{escaped_ass}'[v_sub]")
            v_cur = "[v_sub]"

        if needs_v_encode:
            filter_parts.append(f"{v_cur}format=yuv420p[vout]")
            v_map = "[vout]"
            v_encode = [
                "-c:v",
                "libx264",
                "-preset",
                settings.RENDER_VIDEO_PRESET,
                "-crf",
                str(settings.RENDER_VIDEO_CRF),
                "-threads",
                str(settings.RENDER_FFMPEG_THREADS),
            ]
        else:
            v_map = "0:v"
            v_encode = ["-c:v", "copy"]

        base_audio_label = "[0:a]"
        has_custom_audio_mix = False

        # Voiceover track (if provided)
        vo_ready_label: str | None = None
        if voiceover is not None and voiceover_path is not None and voiceover_path.is_file():
            has_custom_audio_mix = True
            vo_idx = next_input_idx
            next_input_idx += 1
            if voiceover.start_offset_seconds > 0:
                cmd.extend(["-ss", f"{voiceover.start_offset_seconds:.3f}"])
            cmd.extend(["-t", f"{video_dur:.3f}", "-i", str(voiceover_path)])
            filter_parts.append(
                f"[{vo_idx}:a]aresample=48000,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                f"apad,atrim=0:{video_dur:.3f},asetpts=PTS-STARTPTS,volume={voiceover.volume:.3f}[vo_ready]"
            )
            vo_ready_label = "[vo_ready]"

        if bg_music is not None and bg_music_path is not None:
            has_custom_audio_mix = True
            bg_idx = next_input_idx
            next_input_idx += 1
            if bg_music.loop_to_fit:
                cmd.extend(["-stream_loop", "-1"])
            if bg_music.start_offset_seconds > 0:
                cmd.extend(["-ss", f"{bg_music.start_offset_seconds:.3f}"])
            cmd.extend(["-t", f"{video_dur:.3f}", "-i", str(bg_music_path)])

            fade_in = min(bg_music.fade_in_seconds, video_dur * 0.4)
            fade_out = min(bg_music.fade_out_seconds, video_dur * 0.4)
            fades: list[str] = []
            if fade_in > 0.02:
                fades.append(f"afade=t=in:st=0:d={fade_in:.3f}")
            if fade_out > 0.02 and video_dur > fade_out:
                fade_start = max(0.0, video_dur - fade_out)
                fades.append(f"afade=t=out:st={fade_start:.3f}:d={fade_out:.3f}")
            fade_chain = ("," + ",".join(fades)) if fades else ""

            if audio_envelope is not None and audio_envelope.enabled:
                intro_v = max(0.0, min(1.0, audio_envelope.music_intro_volume))
                target_v = max(0.0, min(1.0, audio_envelope.music_target_volume))
                b_start = max(0.0, audio_envelope.buildup_start_sec)
                d_sec = max(b_start + 0.1, audio_envelope.drop_sec)
                vol_filter = (
                    f"volume='if(lt(t,{b_start:.3f}),{intro_v:.3f},"
                    f"if(lt(t,{d_sec:.3f}),{intro_v:.3f}+({target_v:.3f}-{intro_v:.3f})*(t-{b_start:.3f})/{(d_sec - b_start):.3f},"
                    f"{target_v:.3f}))':eval=frame"
                )
            else:
                vol_filter = f"volume={bg_music.volume:.3f}"

            filter_parts.append(
                f"[{bg_idx}:a]aresample=48000,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                f"apad,atrim=0:{video_dur:.3f},asetpts=PTS-STARTPTS{fade_chain},"
                f"{vol_filter}[bg_ready]"
            )

            if vo_ready_label is not None:
                if voiceover and voiceover.duck_music_under_voiceover:
                    filter_parts.append(f"{vo_ready_label}asplit=2[vo_sc][vo_mix]")
                    filter_parts.append(
                        "[bg_ready][vo_sc]sidechaincompress=threshold=0.03:ratio=4:attack=50:release=350[bg_ducked]"
                    )
                    bg_final = "[bg_ducked]"
                    vo_mix = "[vo_mix]"
                else:
                    bg_final = "[bg_ready]"
                    vo_mix = vo_ready_label
                if bg_music.mute_original_audio:
                    filter_parts.append(
                        f"{vo_mix}{bg_final}amix=inputs=2:duration=first:normalize=0[a_base]"
                    )
                else:
                    filter_parts.append(
                        f"[0:a]volume={bg_music.original_audio_volume:.3f}[orig_mix]"
                    )
                    filter_parts.append(
                        f"[orig_mix]{vo_mix}{bg_final}amix=inputs=3:duration=first:normalize=0[a_base]"
                    )
            elif bg_music.mute_original_audio:
                filter_parts.append("[bg_ready]anull[a_base]")
            elif bg_music.duck_under_speech and bg_music.preserve_speech:
                filter_parts.append(
                    f"[0:a]volume={bg_music.original_audio_volume:.3f},asplit=2[orig_sc][orig_mix]"
                )
                filter_parts.append(
                    "[bg_ready][orig_sc]sidechaincompress=threshold=0.03:ratio=4:attack=50:release=350[bg_ducked]"
                )
                filter_parts.append(
                    "[orig_mix][bg_ducked]amix=inputs=2:duration=first:normalize=0[a_base]"
                )
            else:
                filter_parts.append(
                    f"[0:a]volume={bg_music.original_audio_volume:.3f}[orig_mix]"
                )
                filter_parts.append(
                    "[orig_mix][bg_ready]amix=inputs=2:duration=first:normalize=0[a_base]"
                )
            base_audio_label = "[a_base]"
        elif vo_ready_label is not None:
            filter_parts.append(
                f"[0:a]{vo_ready_label}amix=inputs=2:duration=first:normalize=0[a_base]"
            )
            base_audio_label = "[a_base]"

        # Mix timed SFX events when present
        sfx_labels: list[str] = []
        if sfx_events and work_dir is not None:
            for s_idx, ev in enumerate(sfx_events):
                if ev.time_sec >= video_dur - 0.05:
                    continue
                sfx_wav = work_dir / f"sfx_{ev.sfx_type}_{s_idx}.wav"
                if self._generate_sfx_wav(ev.sfx_type, ev.duration_sec, sfx_wav):
                    has_custom_audio_mix = True
                    cmd.extend(["-i", str(sfx_wav)])
                    delay_ms = max(0, int(round(ev.time_sec * 1000)))
                    lbl = f"[sfx{s_idx}]"
                    filter_parts.append(
                        f"[{next_input_idx}:a]adelay={delay_ms}|{delay_ms},volume={ev.volume:.3f}{lbl}"
                    )
                    sfx_labels.append(lbl)
                    next_input_idx += 1

        if sfx_labels:
            all_inputs = base_audio_label + "".join(sfx_labels)
            filter_parts.append(
                f"{all_inputs}amix=inputs={1 + len(sfx_labels)}:duration=first:normalize=0,"
                f"atrim=0:{video_dur:.3f}[aout]"
            )
            a_map = "[aout]"
            a_encode = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
        elif has_custom_audio_mix:
            a_map = base_audio_label
            a_encode = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
        else:
            a_map = "0:a"
            a_encode = ["-c:a", "copy"]

        if filter_parts:
            cmd.extend(["-filter_complex", ";".join(filter_parts)])

        cmd.extend(["-map", v_map, "-map", a_map])
        cmd.extend(v_encode)
        cmd.extend(a_encode)
        cmd.extend(
            [
                "-shortest",
                "-movflags",
                "+faststart",
                "-progress",
                "pipe:1",
                "-nostats",
                str(output_path),
            ]
        )

        self._run_ffmpeg_with_progress(
            cmd=cmd,
            expected_duration_sec=video_dur,
            timeout_seconds=timeout_seconds,
            on_fraction=None,
            is_cancelled=is_cancelled,
        )

    def _run_ffmpeg_with_progress(
        self,
        *,
        cmd: list[str],
        expected_duration_sec: float,
        timeout_seconds: int,
        on_fraction: Callable[[float], None] | None,
        is_cancelled: Callable[[], bool] | None,
    ) -> None:
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except FileNotFoundError as exc:
            raise AppException(
                "FFmpeg is not installed or unavailable on PATH.",
                status_code=503,
                error_code="ffmpeg_unavailable",
            ) from exc

        start_wall = time.monotonic()
        last_reported_frac = -1.0

        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if time.monotonic() - start_wall > timeout_seconds:
                    proc.kill()
                    raise AppException(
                        "FFmpeg rendering timed out.",
                        status_code=504,
                        error_code="render_timeout",
                    )

                if is_cancelled is not None and is_cancelled():
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    raise RenderCancelledError()

                line = raw_line.strip()
                if line.startswith("out_time_us=") and on_fraction is not None:
                    val = line.split("=", 1)[1]
                    if val.isdigit() and expected_duration_sec > 0:
                        out_sec = int(val) / 1_000_000.0
                        frac = min(1.0, max(0.0, out_sec / expected_duration_sec))
                        if frac - last_reported_frac >= 0.05:
                            last_reported_frac = frac
                            on_fraction(frac)

            stderr_output = proc.stderr.read() if proc.stderr else ""
            ret = proc.wait(timeout=10)
        except RenderCancelledError:
            raise
        except AppException:
            raise
        except Exception as exc:
            proc.kill()
            raise AppException(
                f"FFmpeg execution failed: {exc}",
                status_code=500,
                error_code="ffmpeg_failed",
            ) from exc

        if ret != 0:
            tail = (stderr_output or "").strip()[-400:]
            raise AppException(
                f"FFmpeg exited with code {ret}: {tail}",
                status_code=500,
                error_code="ffmpeg_failed",
            )

    def _validate_rendered_output(
        self,
        *,
        output_path: Path,
        expected_width: int,
        expected_height: int,
    ) -> dict[str, Any]:
        if not output_path.is_file() or output_path.stat().st_size <= 0:
            raise ValidationError("Rendered MP4 file is missing or empty.")

        meta = self.analyzer.probe_metadata(output_path)
        if meta.get("width") != expected_width or meta.get("height") != expected_height:
            raise ValidationError(
                f"Rendered resolution {meta.get('width')}x{meta.get('height')} "
                f"does not match expected {expected_width}x{expected_height}."
            )
        if not meta.get("duration_seconds") or meta["duration_seconds"] <= 0:
            raise ValidationError("Rendered MP4 has invalid or zero duration.")
        if "mp4" not in (meta.get("container_format") or "").lower():
            raise ValidationError("Rendered output is not a valid MP4 container.")
        return meta
