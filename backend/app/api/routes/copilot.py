from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.copilot import (
    CopilotChatRequest,
    CopilotChatResponse,
    CopilotMessageRead,
)
from app.services.ai import copilot_service
from app.services.ai.copilot_service import CopilotService

router = APIRouter(tags=["copilot"])


def get_copilot_service() -> CopilotService:
    return CopilotService()


@router.get("/projects/{project_id}/copilot/history", response_model=list[CopilotMessageRead])
def get_copilot_history(
    project_id: str,
    db: Session = Depends(get_db),
) -> list[CopilotMessageRead]:
    return copilot_service.list_copilot_history(db, project_id)


@router.post("/projects/{project_id}/copilot", response_model=CopilotChatResponse)
def send_copilot_message(
    project_id: str,
    payload: CopilotChatRequest,
    db: Session = Depends(get_db),
    service: CopilotService = Depends(get_copilot_service),
) -> CopilotChatResponse:
    return copilot_service.handle_copilot_chat(
        db,
        project_id=project_id,
        message=payload.message,
        client_request_id=payload.client_request_id,
        copilot_service=service,
    )
