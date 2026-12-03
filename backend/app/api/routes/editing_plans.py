from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.editing_plan import (
    EditingPlanGenerateRequest,
    EditingPlanRead,
    EditingPlanSaveRequest,
    EditingPlanStatusRead,
)
from app.services import editing_plan_service
from app.services.ai.editing_plan_generator import EditingPlanGenerator
from app.services.video.candidate_segments import CandidateSegmentService

router = APIRouter(tags=["editing-plans"])


def get_candidate_service() -> CandidateSegmentService:
    return CandidateSegmentService()


def get_plan_generator() -> EditingPlanGenerator:
    return EditingPlanGenerator()


@router.post(
    "/projects/{project_id}/editing-plans/generate",
    response_model=EditingPlanRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def generate_editing_plan(
    project_id: str,
    payload: EditingPlanGenerateRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    candidate_service: CandidateSegmentService = Depends(get_candidate_service),
    plan_generator: EditingPlanGenerator = Depends(get_plan_generator),
) -> EditingPlanRead:
    record = editing_plan_service.enqueue_plan_generation(
        db=db,
        project_id=project_id,
        payload=payload,
        background_tasks=background_tasks,
        candidate_service=candidate_service,
        plan_generator=plan_generator,
    )
    return editing_plan_service.to_plan_read(record)


@router.get(
    "/projects/{project_id}/editing-plans",
    response_model=list[EditingPlanRead],
)
def list_project_editing_plans(
    project_id: str,
    db: Session = Depends(get_db),
) -> list[EditingPlanRead]:
    records = editing_plan_service.list_project_plans(db, project_id)
    return [editing_plan_service.to_plan_read(r) for r in records]


@router.get(
    "/projects/{project_id}/editing-plans/latest",
    response_model=EditingPlanRead,
)
def get_latest_editing_plan(
    project_id: str,
    db: Session = Depends(get_db),
) -> EditingPlanRead:
    record = editing_plan_service.get_latest_completed_plan_or_404(db, project_id)
    return editing_plan_service.to_plan_read(record)


@router.get("/editing-plans/{plan_id}", response_model=EditingPlanRead)
def get_editing_plan(
    plan_id: str,
    db: Session = Depends(get_db),
) -> EditingPlanRead:
    record = editing_plan_service.get_plan_or_404(db, plan_id)
    return editing_plan_service.to_plan_read(record)


@router.get("/editing-plans/{plan_id}/status", response_model=EditingPlanStatusRead)
def get_editing_plan_status(
    plan_id: str,
    db: Session = Depends(get_db),
) -> EditingPlanStatusRead:
    return editing_plan_service.get_plan_status(db, plan_id)


@router.put("/projects/{project_id}/editing-plans/current", response_model=EditingPlanRead)
def save_current_editing_plan(
    project_id: str,
    payload: EditingPlanSaveRequest,
    db: Session = Depends(get_db),
) -> EditingPlanRead:
    record = editing_plan_service.save_manual_plan_revision(db, project_id, payload)
    return editing_plan_service.to_plan_read(record)


@router.post("/editing-plans/{plan_id}/activate", response_model=EditingPlanRead)
def activate_editing_plan(
    plan_id: str,
    db: Session = Depends(get_db),
) -> EditingPlanRead:
    record = editing_plan_service.activate_plan_revision(db, plan_id)
    return editing_plan_service.to_plan_read(record)
