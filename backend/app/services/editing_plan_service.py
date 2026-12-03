from typing import Callable

from fastapi import BackgroundTasks
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException, NotFoundError, ValidationError
from app.core.logging import get_logger
from app.database.session import SessionLocal
from app.models.editing_plan import (
    EditingPlan,
    PlanGenerationStage,
    PlanGenerationStatus,
)
from app.models.media_asset import MediaAsset
from app.models.project import Project
from app.models.video_analysis import AnalysisStatus, VideoAnalysis
from app.schemas.editing_plan import (
    OUTPUT_PROFILES,
    EditingPlanDocument,
    EditingPlanGenerateRequest,
    EditingPlanRead,
    EditingPlanSaveRequest,
    EditingPlanStatusRead,
)
from app.services.ai.editing_plan_generator import EditingPlanGenerator
from app.services.analysis_service import get_latest_analysis
from app.services.project_service import get_project_or_404
from app.services.video.candidate_segments import CandidateSegmentService

logger = get_logger(__name__)


def to_plan_read(record: EditingPlan) -> EditingPlanRead:
    plan_doc: EditingPlanDocument | None = None
    if record.plan_json:
        try:
            plan_doc = EditingPlanDocument.model_validate(record.plan_json)
        except Exception:
            plan_doc = None

    return EditingPlanRead(
        id=record.id,
        project_id=record.project_id,
        version=record.version,
        prompt=record.prompt,
        editing_style=record.editing_style,
        aspect_ratio=record.aspect_ratio,
        target_duration_seconds=record.target_duration_seconds,
        status=record.status,
        stage=record.stage,
        progress_percent=record.progress_percent,
        summary=record.summary,
        plan=plan_doc,
        model_used=record.model_used,
        error_message=record.error_message,
        is_active=record.is_active,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _update_plan_progress(
    db: Session,
    record: EditingPlan,
    *,
    status: PlanGenerationStatus | None = None,
    stage: PlanGenerationStage | None = None,
    progress: int | None = None,
    error_message: str | None = None,
) -> None:
    if status is not None:
        record.status = status.value
    if stage is not None:
        record.stage = stage.value
    if progress is not None:
        record.progress_percent = progress
    if error_message is not None:
        record.error_message = error_message
    db.commit()
    db.refresh(record)


def _collect_project_context(
    db: Session,
    project_id: str,
) -> tuple[Project, list[tuple[MediaAsset, VideoAnalysis]]]:
    project = get_project_or_404(db, project_id)
    assets = list(
        db.scalars(
            select(MediaAsset)
            .where(MediaAsset.project_id == project_id)
            .order_by(MediaAsset.created_at.asc())
        ).all()
    )
    if not assets:
        raise ValidationError(
            "Upload at least one video clip before generating an editing plan."
        )

    unanalyzed_names: list[str] = []
    analyzed_pairs: list[tuple[MediaAsset, VideoAnalysis]] = []
    for asset in assets:
        latest = get_latest_analysis(db, asset.id)
        if latest is None or latest.status != AnalysisStatus.COMPLETED.value:
            unanalyzed_names.append(asset.original_filename)
        else:
            analyzed_pairs.append((asset, latest))

    if unanalyzed_names:
        raise AppException(
            f"All uploaded videos must be analyzed first. Pending analysis for: {', '.join(unanalyzed_names)}",
            status_code=400,
            error_code="unanalyzed_assets",
        )

    return project, analyzed_pairs


def execute_plan_generation_job(
    plan_id: str,
    request_data: dict,
    session_factory: Callable[[], Session],
    candidate_service: CandidateSegmentService,
    plan_generator: EditingPlanGenerator,
) -> None:
    """Background worker function that builds candidates, calls Gemini, and saves the plan."""
    db = session_factory()
    try:
        record = db.get(EditingPlan, plan_id)
        if record is None:
            return

        request = EditingPlanGenerateRequest.model_validate(request_data)

        _update_plan_progress(
            db,
            record,
            status=PlanGenerationStatus.PROCESSING,
            stage=PlanGenerationStage.LOADING_CONTEXT,
            progress=25,
        )
        project, analyzed_pairs = _collect_project_context(db, record.project_id)
        candidates = candidate_service.build_candidates(analyzed_pairs)
        if not candidates:
            raise ValidationError(
                "No valid candidate segments could be extracted from the analyzed videos."
            )

        _update_plan_progress(
            db,
            record,
            stage=PlanGenerationStage.GENERATING_PLAN,
            progress=65,
        )
        plan_doc, model_used = plan_generator.generate_plan(
            project_id=project.id,
            project_name=project.name,
            project_description=project.description,
            request=request,
            candidates=candidates,
            revision_number=record.version,
        )

        _update_plan_progress(
            db,
            record,
            stage=PlanGenerationStage.VALIDATING_PLAN,
            progress=85,
        )
        validated_doc = EditingPlanDocument.model_validate(plan_doc.model_dump())

        _update_plan_progress(
            db,
            record,
            stage=PlanGenerationStage.SAVING_PLAN,
            progress=95,
        )

        # Deactivate previous active plans only after new plan succeeds
        prev_active = list(
            db.scalars(
                select(EditingPlan).where(
                    EditingPlan.project_id == record.project_id,
                    EditingPlan.id != record.id,
                    EditingPlan.is_active.is_(True),
                )
            ).all()
        )
        for prev in prev_active:
            prev.is_active = False

        record.summary = validated_doc.plan_summary
        record.plan_json = validated_doc.model_dump()
        record.model_used = model_used
        record.error_message = None
        record.is_active = True
        record.status = PlanGenerationStatus.COMPLETED.value
        record.stage = PlanGenerationStage.COMPLETED.value
        record.progress_percent = 100
        db.commit()
    except AppException as exc:
        db.rollback()
        record = db.get(EditingPlan, plan_id)
        if record is not None:
            record.is_active = False
            _update_plan_progress(
                db,
                record,
                status=PlanGenerationStatus.FAILED,
                stage=PlanGenerationStage.FAILED,
                error_message=exc.message,
            )
    except Exception as exc:
        db.rollback()
        logger.exception("Unhandled error in plan generation job %s", plan_id)
        record = db.get(EditingPlan, plan_id)
        if record is not None:
            record.is_active = False
            _update_plan_progress(
                db,
                record,
                status=PlanGenerationStatus.FAILED,
                stage=PlanGenerationStage.FAILED,
                error_message=f"Plan generation failed: {exc}",
            )
    finally:
        db.close()


def enqueue_plan_generation(
    db: Session,
    project_id: str,
    payload: EditingPlanGenerateRequest,
    background_tasks: BackgroundTasks,
    candidate_service: CandidateSegmentService,
    plan_generator: EditingPlanGenerator,
    *,
    session_factory: Callable[[], Session] | None = None,
) -> EditingPlan:
    settings = get_settings()

    # Check in-progress plan generation
    in_progress = db.scalar(
        select(EditingPlan).where(
            EditingPlan.project_id == project_id,
            EditingPlan.status.in_(
                [PlanGenerationStatus.PENDING.value, PlanGenerationStatus.PROCESSING.value]
            ),
        )
    )
    if in_progress is not None:
        raise AppException(
            "An editing plan is already being generated for this project.",
            status_code=409,
            error_code="plan_generation_in_progress",
        )

    # Validate project & all assets analyzed before queuing
    _collect_project_context(db, project_id)

    if not settings.GEMINI_API_KEY.strip():
        raise AppException(
            "GEMINI_API_KEY is not configured. Add it to backend/.env to generate editing plans.",
            status_code=400,
            error_code="missing_gemini_credentials",
        )

    max_version = db.scalar(
        select(func.coalesce(func.max(EditingPlan.version), 0)).where(
            EditingPlan.project_id == project_id
        )
    ) or 0

    record = EditingPlan(
        project_id=project_id,
        version=int(max_version) + 1,
        prompt=payload.prompt,
        editing_style=payload.editing_style,
        aspect_ratio=payload.aspect_ratio,
        target_duration_seconds=payload.target_duration_seconds,
        status=PlanGenerationStatus.PENDING.value,
        stage=PlanGenerationStage.QUEUED.value,
        progress_percent=0,
        plan_json={},
        is_active=False,
    )
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
    except SQLAlchemyError as exc:
        db.rollback()
        raise AppException(
            "Failed to create editing plan job.",
            status_code=500,
            error_code="database_error",
        ) from exc

    background_tasks.add_task(
        execute_plan_generation_job,
        record.id,
        payload.model_dump(),
        session_factory or SessionLocal,
        candidate_service,
        plan_generator,
    )
    return record


def list_project_plans(db: Session, project_id: str) -> list[EditingPlan]:
    get_project_or_404(db, project_id)
    stmt = (
        select(EditingPlan)
        .where(EditingPlan.project_id == project_id)
        .order_by(EditingPlan.version.desc())
    )
    return list(db.scalars(stmt).all())


def get_latest_completed_plan_or_404(db: Session, project_id: str) -> EditingPlan:
    get_project_or_404(db, project_id)
    stmt = (
        select(EditingPlan)
        .where(
            EditingPlan.project_id == project_id,
            EditingPlan.status == PlanGenerationStatus.COMPLETED.value,
        )
        .order_by(EditingPlan.version.desc())
        .limit(1)
    )
    plan = db.scalar(stmt)
    if plan is None:
        raise NotFoundError(f"No completed editing plan found for project '{project_id}'.")
    return plan


def get_plan_or_404(db: Session, plan_id: str) -> EditingPlan:
    plan = db.get(EditingPlan, plan_id)
    if plan is None:
        raise NotFoundError(f"Editing plan '{plan_id}' not found.")
    return plan


def get_plan_status(db: Session, plan_id: str) -> EditingPlanStatusRead:
    plan = get_plan_or_404(db, plan_id)
    return EditingPlanStatusRead(
        id=plan.id,
        project_id=plan.project_id,
        version=plan.version,
        status=plan.status,
        stage=plan.stage,
        progress_percent=plan.progress_percent,
        error_message=plan.error_message,
        updated_at=plan.updated_at,
    )


def save_manual_plan_revision(
    db: Session,
    project_id: str,
    payload: EditingPlanSaveRequest,
) -> EditingPlan:
    """Persist manual timeline/caption edits as a new versioned EditingPlan."""
    get_project_or_404(db, project_id)

    current_active = db.scalar(
        select(EditingPlan)
        .where(
            EditingPlan.project_id == project_id,
            EditingPlan.is_active.is_(True),
            EditingPlan.status == PlanGenerationStatus.COMPLETED.value,
        )
        .order_by(EditingPlan.version.desc())
        .limit(1)
    )

    if (
        payload.base_version is not None
        and current_active is not None
        and current_active.version != payload.base_version
    ):
        raise AppException(
            f"Editing plan conflict: expected version {payload.base_version}, "
            f"but active version is {current_active.version}.",
            status_code=409,
            error_code="plan_version_conflict",
        )

    plan_doc = payload.plan.model_copy(deep=True)
    plan_doc.project_id = project_id

    # Validate all referenced asset_ids belong to this project
    referenced_ids = {
        c.asset_id for c in (*plan_doc.clips, *plan_doc.overlay_clips, *plan_doc.audio_clips)
    }
    if referenced_ids:
        valid_assets = {
            a.id: a
            for a in db.scalars(
                select(MediaAsset).where(
                    MediaAsset.project_id == project_id,
                    MediaAsset.id.in_(referenced_ids),
                )
            ).all()
        }
        missing = referenced_ids - set(valid_assets.keys())
        if missing:
            raise ValidationError(
                f"Referenced media asset(s) not found in project: {', '.join(sorted(missing))}"
            )

    # Normalize sequence indices, clip durations, and timeline offsets deterministically
    running_t = 0.0
    ordered_clips = sorted(plan_doc.clips, key=lambda c: c.sequence_index)
    for idx, clip in enumerate(ordered_clips):
        clip.sequence_index = idx
        clip.clip_duration_seconds = round(
            (clip.source_end_sec - clip.source_start_sec) / clip.playback_speed, 3
        )
        clip.timeline_start_sec = round(running_t, 3)
        if clip.enabled:
            running_t = round(running_t + clip.clip_duration_seconds, 3)
    plan_doc.clips = ordered_clips
    plan_doc.estimated_duration_seconds = round(running_t, 3)

    if plan_doc.aspect_ratio in OUTPUT_PROFILES:
        w, h = OUTPUT_PROFILES[plan_doc.aspect_ratio]
        plan_doc.width = w
        plan_doc.height = h

    max_version = db.scalar(
        select(func.coalesce(func.max(EditingPlan.version), 0)).where(
            EditingPlan.project_id == project_id
        )
    ) or 0
    next_version = int(max_version) + 1
    plan_doc.revision_number = next_version

    prev_active = list(
        db.scalars(
            select(EditingPlan).where(
                EditingPlan.project_id == project_id,
                EditingPlan.is_active.is_(True),
            )
        ).all()
    )
    for prev in prev_active:
        prev.is_active = False

    record = EditingPlan(
        project_id=project_id,
        version=next_version,
        prompt=payload.change_summary or plan_doc.user_prompt or "Manual timeline edit",
        editing_style=plan_doc.editing_style,
        aspect_ratio=plan_doc.aspect_ratio,
        target_duration_seconds=plan_doc.target_duration_seconds,
        status=PlanGenerationStatus.COMPLETED.value,
        stage=PlanGenerationStage.COMPLETED.value,
        progress_percent=100,
        summary=plan_doc.plan_summary or "Manual timeline edit",
        plan_json=plan_doc.model_dump(),
        is_active=True,
    )
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
        return record
    except SQLAlchemyError as exc:
        db.rollback()
        raise AppException(
            "Failed to save editing plan revision.",
            status_code=500,
            error_code="database_error",
        ) from exc


def activate_plan_revision(db: Session, plan_id: str) -> EditingPlan:
    plan = get_plan_or_404(db, plan_id)
    if plan.status != PlanGenerationStatus.COMPLETED.value:
        raise ValidationError("Only completed editing plans can be activated.")

    prev_active = list(
        db.scalars(
            select(EditingPlan).where(
                EditingPlan.project_id == plan.project_id,
                EditingPlan.is_active.is_(True),
            )
        ).all()
    )
    for prev in prev_active:
        prev.is_active = False
    plan.is_active = True
    db.commit()
    db.refresh(plan)
    return plan
