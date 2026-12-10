from __future__ import annotations

from pathlib import Path
import shutil
from typing import Any, Callable

from app.core.config import get_settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.models.media_asset import MediaAsset
from app.models.render_job import RenderJobStage
from app.rendering.ffmpeg_renderer import FFmpegRenderer
from app.rendering.hyperframes_adapter import HyperFramesCompositionAdapter
from app.rendering.qc_service import RenderQCReport, RenderQCService
from app.rendering.validator import RenderValidator
from app.schemas.editing_plan import EditingPlanDocument
from app.services.storage.base import StorageCategory, StorageProvider
from app.services.transcription.subtitle_service import SubtitleStyleConfig

logger = get_logger(__name__)


class CreativeRenderPipeline:
    """
    Single unified rendering orchestrator operating exclusively from the canonical EditingPlanDocument.
    Supports controlled FFmpeg rendering, optional feature-flagged HyperFrames composition rendering,
    rollback to FFmpeg on unsupported HyperFrames flags, and post-render RenderQCService verification.
    """

    def __init__(
        self,
        *,
        validator: RenderValidator | None = None,
        ffmpeg_renderer: FFmpegRenderer | None = None,
        hyperframes_adapter: HyperFramesCompositionAdapter | None = None,
        qc_service: RenderQCService | None = None,
    ) -> None:
        self.validator = validator or RenderValidator()
        self.ffmpeg_renderer = ffmpeg_renderer or FFmpegRenderer()
        self.hyperframes_adapter = hyperframes_adapter or HyperFramesCompositionAdapter()
        self.qc_service = qc_service or RenderQCService()

    def execute_render(
        self,
        *,
        job_id: str,
        project_id: str,
        plan: EditingPlanDocument,
        assets_by_id: dict[str, MediaAsset],
        asset_paths: dict[str, Path],
        storage: StorageProvider,
        captions_enabled: bool = False,
        subtitle_style: SubtitleStyleConfig | None = None,
        transcripts_by_asset_id: dict[str, list[Any]] | None = None,
        on_progress: Callable[[RenderJobStage, int], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
        run_qc: bool = True,
    ) -> dict[str, Any]:
        settings = get_settings()
        storage_root = Path(getattr(storage, "root_dir", "."))

        self.validator.validate(
            plan=plan,
            project_id=project_id,
            assets_by_id=assets_by_id,
            asset_paths=asset_paths,
            storage_root=storage_root,
        )

        # Controlled feature-flagged HyperFrames execution path
        use_hf = (
            plan.pipeline_mode == "hyperframes_hybrid"
            and settings.ENABLE_HYPERFRAMES_RENDER
            and shutil.which("npx") is not None
        )

        output_info: dict[str, Any]
        if use_hf:
            work_dir = storage.allocate_temp_path(f"renders/{job_id}_hf/placeholder").parent
            work_dir.mkdir(parents=True, exist_ok=True)
            hf_mp4 = work_dir / f"clipgemini_{job_id[:8]}_hf.mp4"
            try:
                if on_progress:
                    on_progress(RenderJobStage.PREPARING_CLIPS, 15)
                self.hyperframes_adapter.write_project(
                    plan=plan,
                    asset_paths=asset_paths,
                    output_dir=work_dir / "hf_workspace",
                )
                lint_report = self.hyperframes_adapter.run_lint(work_dir / "hf_workspace")
                if int(lint_report.get("errorCount") or 0) > 0:
                    raise AppException(
                        f"HyperFrames lint errors prevented composition render: {lint_report.get('findings', [])[:2]}",
                        status_code=422,
                        error_code="hyperframes_lint_failed",
                    )
                if on_progress:
                    on_progress(RenderJobStage.ENCODING_FINAL, 65)
                self.hyperframes_adapter.render_mp4(
                    project_dir=work_dir / "hf_workspace",
                    output_mp4=hf_mp4,
                    fps=plan.target_fps or 30,
                    quality="looks",
                )
                meta = self.ffmpeg_renderer.analyzer.probe_metadata(hf_mp4)
                dest_name = f"clipgemini_export_{job_id[:8]}.mp4"
                saved_key = storage.save_local_file(
                    hf_mp4,
                    category=StorageCategory.EXPORTS,
                    project_id=project_id,
                    asset_id=job_id,
                    filename=dest_name,
                )
                output_info = {
                    "output_storage_key": saved_key,
                    "output_filename": dest_name,
                    "output_file_size": hf_mp4.stat().st_size,
                    "output_duration": float(meta.get("duration_seconds") or 0.0),
                    "output_width": int(meta.get("width") or plan.width),
                    "output_height": int(meta.get("height") or plan.height),
                    "renderer_used": "hyperframes_hybrid",
                }
            except AppException:
                raise
            except Exception as exc:
                logger.warning("HyperFrames render rolled back to FFmpegRenderer: %s", exc)
                output_info = self.ffmpeg_renderer.render_job(
                    job_id=job_id,
                    project_id=project_id,
                    plan=plan,
                    asset_paths=asset_paths,
                    storage=storage,
                    captions_enabled=captions_enabled,
                    subtitle_style=subtitle_style,
                    transcripts_by_asset_id=transcripts_by_asset_id,
                    on_progress=on_progress,
                    is_cancelled=is_cancelled,
                )
                output_info["renderer_used"] = "ffmpeg_rollback"
            finally:
                shutil.rmtree(work_dir, ignore_errors=True)
        else:
            output_info = self.ffmpeg_renderer.render_job(
                job_id=job_id,
                project_id=project_id,
                plan=plan,
                asset_paths=asset_paths,
                storage=storage,
                captions_enabled=captions_enabled,
                subtitle_style=subtitle_style,
                transcripts_by_asset_id=transcripts_by_asset_id,
                on_progress=on_progress,
                is_cancelled=is_cancelled,
            )
            output_info["renderer_used"] = "ffmpeg"

        if run_qc:
            if on_progress:
                on_progress(RenderJobStage.VALIDATING_OUTPUT, 96)
            out_path = storage.get_file_path(output_info["output_storage_key"])
            qc_report: RenderQCReport = self.qc_service.verify_and_extract_frames(
                video_path=out_path,
                expected_width=plan.width,
                expected_height=plan.height,
                expected_min_duration=0.2,
                work_dir=None,
                num_frames=0,
            )
            output_info["qc_ok"] = qc_report.ok
            output_info["qc_warnings"] = qc_report.warnings
            if not qc_report.ok:
                raise AppException(
                    f"Render failed post-export QC verification: {'; '.join(qc_report.errors)}",
                    status_code=500,
                    error_code="render_qc_failed",
                )

        return output_info
