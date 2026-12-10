from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.creative_director import (
    CreativeDirectorRequest,
    CreativeDirectorResponse,
)
from app.services.ai.agent_connector import (
    GeminiAgentProvider,
    LocalMCPAgentBridge,
    OpenAIAgentProvider,
)
from app.services.ai.creative_director import AICreativeDirector
from app.services.ai.motion_recipes import list_motion_recipes
from app.services.storage.base import StorageProvider
from app.services.storage.factory import get_storage_provider

router = APIRouter(tags=["creative-director"])


@router.get("/ai/providers")
def list_ai_providers() -> list[dict]:
    return [
        GeminiAgentProvider().capabilities(),
        OpenAIAgentProvider().capabilities(),
        LocalMCPAgentBridge().capabilities(),
    ]


@router.get("/ai/motion-recipes")
def get_motion_recipes() -> list[dict]:
    return list_motion_recipes()


@router.post(
    "/projects/{project_id}/creative-director/plan",
    response_model=CreativeDirectorResponse,
)
def run_creative_director(
    project_id: str,
    payload: CreativeDirectorRequest,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> CreativeDirectorResponse:
    return AICreativeDirector().generate_plan(
        db=db,
        project_id=project_id,
        request=payload,
        storage=storage,
    )
