from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.creative_brief import (
    CreativeModeUpdateRequest,
    ProjectCreativeBriefRead,
    ProjectCreativeBriefUpdate,
)
from app.schemas.studio_conversation import StudioConversationRead, StudioMessageRead
from app.services import creative_brief_service, studio_conversation_service
from app.services.ai.project_context_builder import (
    ProjectContextBuilder,
    ProjectContextSnapshot,
)

router = APIRouter(tags=["creative-memory"])


@router.get(
    "/projects/{project_id}/creative-brief",
    response_model=ProjectCreativeBriefRead,
)
def get_project_creative_brief(
    project_id: str,
    db: Session = Depends(get_db),
) -> ProjectCreativeBriefRead:
    brief = creative_brief_service.get_or_create_brief(db, project_id)
    return ProjectCreativeBriefRead.model_validate(brief)


@router.put(
    "/projects/{project_id}/creative-brief",
    response_model=ProjectCreativeBriefRead,
)
def update_project_creative_brief(
    project_id: str,
    payload: ProjectCreativeBriefUpdate,
    db: Session = Depends(get_db),
) -> ProjectCreativeBriefRead:
    brief = creative_brief_service.update_brief(db, project_id, payload)
    return ProjectCreativeBriefRead.model_validate(brief)


@router.patch(
    "/projects/{project_id}/creative-mode",
    response_model=ProjectCreativeBriefRead,
)
def update_project_creative_mode(
    project_id: str,
    payload: CreativeModeUpdateRequest,
    db: Session = Depends(get_db),
) -> ProjectCreativeBriefRead:
    brief = creative_brief_service.set_creative_mode(
        db, project_id, payload.creative_mode
    )
    return ProjectCreativeBriefRead.model_validate(brief)


@router.get(
    "/projects/{project_id}/studio-conversation",
    response_model=StudioConversationRead,
)
def get_studio_conversation(
    project_id: str,
    db: Session = Depends(get_db),
) -> StudioConversationRead:
    conv = studio_conversation_service.get_or_create_conversation(db, project_id)
    msgs = studio_conversation_service.list_studio_messages(db, project_id)
    return StudioConversationRead(
        id=conv.id,
        project_id=conv.project_id,
        creative_mode=conv.creative_mode,
        context_summary=conv.context_summary,
        context_fingerprint=conv.context_fingerprint,
        summary_message_count=conv.summary_message_count,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=[StudioMessageRead.model_validate(m) for m in msgs],
    )


@router.get(
    "/projects/{project_id}/context-summary",
    response_model=ProjectContextSnapshot,
)
def get_project_context_summary(
    project_id: str,
    db: Session = Depends(get_db),
) -> ProjectContextSnapshot:
    return ProjectContextBuilder().build_context(db, project_id)
