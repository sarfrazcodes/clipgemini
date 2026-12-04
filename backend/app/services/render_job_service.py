from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.exceptions import AppException, NotFoundError, ValidationError
from app.core.logging import get_logger
from app.models.editing_plan import EditingPlan, PlanGenerationStatus
from app.models.media_asset import MediaAsset
from app.models.render_job import RenderJob, RenderJobStage, RenderJobStatus
from app.models.transcription import TranscriptionStatus
from app.rendering.validator import RenderValidator
from app.schemas.editing_plan import EditingPlanDocument
from app.schemas.render_job import RenderJobCreateRequest
from app.services.project_service import get_project_or_404
from app.services.storage.base import StorageProvider
from app.services.transcription.subtitle_service import SubtitleStyleConfig
from app.services.transcription_service import get_latest_transcription

logger = get_logger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def create_render_job(
    db: Session,
    plan_id: str,
    storage: StorageProvider,
    validator: RenderValidator,
    options: RenderJobCreateRequest | None = None,
) -> RenderJob:
    """Validate an editing plan and enqueue a persistent pending RenderJob."""
    plan = db.get(EditingPlan, plan_id)
    if plan is None:
        raise NotFoundError(f"Editing plan '{plan_id}' not found.")

    if plan.status != PlanGenerationStatus.COMPLETED.value or not plan.plan_json:
        raise ValidationError("Only completed editing plans can be rendered.")

    existing_active = db.scalar(
        select(RenderJob).where(
            RenderJob.editing_plan_id == plan.id,
            RenderJob.status.in_(
                [RenderJobStatus.PENDING.value, RenderJobStatus.PROCESSING.value]
            ),
        )
    )
    if existing_active is not None:
        raise AppException(
            "A render job is already pending or processing for this editing plan.",
            status_code=409,
            error_code="render_already_in_progress",
        )

    plan_doc = EditingPlanDocument.model_validate(plan.plan_json)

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
        project_id=plan.project_id,
        assets_by_id=assets_by_id,
        asset_paths=asset_paths,
        storage_root=storage_root,
    )

    captions_enabled = bool(options.captions_enabled) if options else False
    subtitle_style = (
        (options.subtitle_style or SubtitleStyleConfig()).model_dump()
        if captions_enabled
        else None
    )

    if captions_enabled and not (
        plan_doc.captions and any(c.enabled and c.text.strip() for c in plan_doc.captions)
    ):
        missing_transcripts: list[str] = []
        for asset in assets:
            if not asset.audio_codec:
                continue
            latest_trans = get_latest_transcription(db, asset.id)
            if latest_trans is None or latest_trans.status not in (
                TranscriptionStatus.COMPLETED.value,
                TranscriptionStatus.NO_AUDIO.value,
                TranscriptionStatus.NO_SPEECH_DETECTED.value,
            ):
                missing_transcripts.append(asset.original_filename)
        if missing_transcripts:
            raise AppException(
                f"Transcribe all audio clips before rendering with subtitles. Missing: {', '.join(missing_transcripts)}",
                status_code=400,
                error_code="missing_transcriptions",
            )

    job = RenderJob(
        project_id=plan.project_id,
        editing_plan_id=plan.id,
        plan_snapshot_json=plan_doc.model_dump(),
        status=RenderJobStatus.PENDING.value,
        stage=RenderJobStage.QUEUED.value,
        progress_percent=0,
        captions_enabled=captions_enabled,
        subtitle_style_json=subtitle_style,
        model_used=plan.model_used,
    )
    try:
        db.add(job)
        db.commit()
        db.refresh(job)
        return job
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Database error creating render job for plan %s", plan_id)
        raise AppException(
            "Failed to create render job.",
            status_code=500,
            error_code="database_error",
        ) from exc


def get_render_job_or_404(db: Session, render_job_id: str) -> RenderJob:
    job = db.get(RenderJob, render_job_id)
    if job is None:
        raise NotFoundError(f"Render job '{render_job_id}' not found.")
    return job


def list_project_render_jobs(db: Session, project_id: str) -> list[RenderJob]:
    get_project_or_404(db, project_id)
    stmt = (
        select(RenderJob)
        .where(RenderJob.project_id == project_id)
        .order_by(RenderJob.created_at.desc())
    )
    return list(db.scalars(stmt).all())


def cancel_render_job(db: Session, render_job_id: str) -> RenderJob:
    job = get_render_job_or_404(db, render_job_id)
    if job.status in (
        RenderJobStatus.COMPLETED.value,
        RenderJobStatus.FAILED.value,
        RenderJobStatus.CANCELLED.value,
    ):
        raise ValidationError(f"Cannot cancel a render job in '{job.status}' state.")

    job.status = RenderJobStatus.CANCELLED.value
    job.stage = RenderJobStage.CANCELLED.value
    job.error_message = "Cancelled by user."
    if job.completed_at is None:
        job.completed_at = _utc_now()
    db.commit()
    db.refresh(job)
    return job
