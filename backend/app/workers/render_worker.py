from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import time
from typing import Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.models.media_asset import MediaAsset
from app.models.render_job import RenderJob, RenderJobStage, RenderJobStatus
from app.models.transcription import TranscriptionStatus
from app.rendering.creative_pipeline import CreativeRenderPipeline
from app.rendering.ffmpeg_renderer import FFmpegRenderer, RenderCancelledError
from app.rendering.validator import RenderValidator
from app.schemas.editing_plan import EditingPlanDocument
from app.schemas.transcription import TranscriptWord
from app.services.storage.base import StorageProvider
from app.services.transcription.subtitle_service import SubtitleStyleConfig
from app.services.transcription_service import get_latest_transcription

logger = get_logger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def recover_stale_jobs(
    db: Session,
    storage: StorageProvider,
    *,
    force_all_processing: bool = False,
) -> int:
    """Mark interrupted processing jobs as failed and clean up their temp dirs."""
    settings = get_settings()
    cutoff = _utc_now() - timedelta(minutes=settings.RENDER_STALE_JOB_MINUTES)

    stmt = select(RenderJob).where(RenderJob.status == RenderJobStatus.PROCESSING.value)
    if not force_all_processing:
        stmt = stmt.where(RenderJob.updated_at < cutoff)

    stale_jobs = list(db.scalars(stmt).all())
    for job in stale_jobs:
        job.status = RenderJobStatus.FAILED.value
        job.stage = RenderJobStage.FAILED.value
        job.error_message = "Render interrupted before completion; please retry."
        job.completed_at = _utc_now()
        work_dir = storage.allocate_temp_path(f"renders/{job.id}/placeholder").parent
        shutil.rmtree(work_dir, ignore_errors=True)

    if stale_jobs:
        db.commit()
    return len(stale_jobs)


def claim_next_pending_job(db: Session) -> RenderJob | None:
    """Atomically claim the oldest pending render job (one active render at a time)."""
    active_count = db.scalar(
        select(RenderJob.id).where(RenderJob.status == RenderJobStatus.PROCESSING.value).limit(1)
    )
    if active_count is not None:
        return None

    candidate = db.scalar(
        select(RenderJob)
        .where(RenderJob.status == RenderJobStatus.PENDING.value)
        .order_by(RenderJob.created_at.asc())
        .limit(1)
    )
    if candidate is None:
        return None

    now = _utc_now()
    result = db.execute(
        update(RenderJob)
        .where(
            RenderJob.id == candidate.id,
            RenderJob.status == RenderJobStatus.PENDING.value,
        )
        .values(
            status=RenderJobStatus.PROCESSING.value,
            stage=RenderJobStage.PREPARING_CLIPS.value,
            started_at=now,
            updated_at=now,
        )
    )
    db.commit()
    if result.rowcount != 1:
        return None

    db.expire_all()
    return db.get(RenderJob, candidate.id)


def process_next_render_job(
    session_factory: Callable[[], Session],
    storage: StorageProvider,
    renderer: FFmpegRenderer | None = None,
    validator: RenderValidator | None = None,
) -> str | None:
    """Claim and execute a single pending render job. Returns job_id if one ran."""
    custom_renderer = renderer
    renderer = renderer or FFmpegRenderer()
    validator = validator or RenderValidator()

    db = session_factory()
    job_id: str | None = None
    try:
        job = claim_next_pending_job(db)
        if job is None:
            return None
        job_id = job.id

        plan_doc = EditingPlanDocument.model_validate(job.plan_snapshot_json)
        asset_ids = {clip.asset_id for clip in plan_doc.clips}
        if plan_doc.background_music and plan_doc.background_music.asset_id:
            asset_ids.add(plan_doc.background_music.asset_id)
        if plan_doc.voiceover and plan_doc.voiceover.asset_id:
            asset_ids.add(plan_doc.voiceover.asset_id)
        if plan_doc.logo_overlay and plan_doc.logo_overlay.asset_id:
            asset_ids.add(plan_doc.logo_overlay.asset_id)
        assets = list(
            db.scalars(select(MediaAsset).where(MediaAsset.id.in_(asset_ids))).all()
        )
        assets_by_id = {a.id: a for a in assets}
        asset_paths: dict[str, Path] = {
            a.id: storage.get_file_path(a.storage_key) for a in assets
        }

        storage_root = Path(getattr(storage, "root_dir", "."))
        validator.validate(
            plan=plan_doc,
            project_id=job.project_id,
            assets_by_id=assets_by_id,
            asset_paths=asset_paths,
            storage_root=storage_root,
        )

        last_write = 0.0
        last_stage = job.stage

        def on_progress(stage: RenderJobStage, pct: int) -> None:
            nonlocal last_write, last_stage
            now_mono = time.monotonic()
            if stage.value == last_stage and (now_mono - last_write) < 0.4 and pct < 100:
                return
            last_write = now_mono
            last_stage = stage.value
            db.execute(
                update(RenderJob)
                .where(
                    RenderJob.id == job_id,
                    RenderJob.status == RenderJobStatus.PROCESSING.value,
                )
                .values(
                    stage=stage.value,
                    progress_percent=pct,
                    updated_at=_utc_now(),
                )
            )
            db.commit()

        def is_cancelled() -> bool:
            status_val = db.scalar(
                select(RenderJob.status).where(RenderJob.id == job_id)
            )
            return status_val == RenderJobStatus.CANCELLED.value

        transcripts_by_asset_id: dict[str, list[TranscriptWord]] = {}
        subtitle_style: SubtitleStyleConfig | None = None
        if job.captions_enabled:
            if job.subtitle_style_json:
                subtitle_style = SubtitleStyleConfig.model_validate(job.subtitle_style_json)
            else:
                subtitle_style = SubtitleStyleConfig()

            for aid in asset_ids:
                latest_trans = get_latest_transcription(db, aid)
                if (
                    latest_trans is not None
                    and latest_trans.status == TranscriptionStatus.COMPLETED.value
                    and latest_trans.words_json
                ):
                    use_roman = (
                        subtitle_style.caption_script == "roman"
                        or (
                            subtitle_style.caption_script == "auto"
                            and latest_trans.romanization_status == "completed"
                        )
                    ) and bool(latest_trans.romanized_words_json)
                    chosen_words = (
                        latest_trans.romanized_words_json
                        if use_roman
                        else latest_trans.words_json
                    )
                    transcripts_by_asset_id[aid] = [
                        TranscriptWord.model_validate(w) for w in chosen_words
                    ]

        if custom_renderer is not None:
            output_info = renderer.render_job(
                job_id=job.id,
                project_id=job.project_id,
                plan=plan_doc,
                asset_paths=asset_paths,
                storage=storage,
                captions_enabled=job.captions_enabled,
                subtitle_style=subtitle_style,
                transcripts_by_asset_id=transcripts_by_asset_id,
                on_progress=on_progress,
                is_cancelled=is_cancelled,
            )
        else:
            output_info = CreativeRenderPipeline(
                validator=validator,
                ffmpeg_renderer=renderer,
            ).execute_render(
                job_id=job.id,
                project_id=job.project_id,
                plan=plan_doc,
                assets_by_id=assets_by_id,
                asset_paths=asset_paths,
                storage=storage,
                captions_enabled=job.captions_enabled,
                subtitle_style=subtitle_style,
                transcripts_by_asset_id=transcripts_by_asset_id,
                on_progress=on_progress,
                is_cancelled=is_cancelled,
            )

        if is_cancelled():
            storage.delete_file(output_info["output_storage_key"])
            raise RenderCancelledError()

        db.execute(
            update(RenderJob)
            .where(RenderJob.id == job_id)
            .values(
                status=RenderJobStatus.COMPLETED.value,
                stage=RenderJobStage.COMPLETED.value,
                progress_percent=100,
                output_storage_key=output_info["output_storage_key"],
                output_filename=output_info["output_filename"],
                output_file_size=output_info["output_file_size"],
                output_duration=output_info["output_duration"],
                output_width=output_info["output_width"],
                output_height=output_info["output_height"],
                error_message=None,
                completed_at=_utc_now(),
                updated_at=_utc_now(),
            )
        )
        db.commit()
        return job_id
    except RenderCancelledError:
        db.rollback()
        if job_id:
            db.execute(
                update(RenderJob)
                .where(RenderJob.id == job_id)
                .values(
                    status=RenderJobStatus.CANCELLED.value,
                    stage=RenderJobStage.CANCELLED.value,
                    error_message="Cancelled by user.",
                    completed_at=_utc_now(),
                    updated_at=_utc_now(),
                )
            )
            db.commit()
        return job_id
    except AppException as exc:
        db.rollback()
        if job_id:
            db.execute(
                update(RenderJob)
                .where(RenderJob.id == job_id)
                .values(
                    status=RenderJobStatus.FAILED.value,
                    stage=RenderJobStage.FAILED.value,
                    error_message=exc.message,
                    completed_at=_utc_now(),
                    updated_at=_utc_now(),
                )
            )
            db.commit()
        return job_id
    except Exception as exc:
        db.rollback()
        logger.exception("Unhandled render worker error for job %s", job_id)
        if job_id:
            db.execute(
                update(RenderJob)
                .where(RenderJob.id == job_id)
                .values(
                    status=RenderJobStatus.FAILED.value,
                    stage=RenderJobStage.FAILED.value,
                    error_message=f"Render failed: {exc}",
                    completed_at=_utc_now(),
                    updated_at=_utc_now(),
                )
            )
            db.commit()
        return job_id
    finally:
        db.close()
