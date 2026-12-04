from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.creative_brief import ProjectCreativeBrief
from app.models.studio_conversation import StudioConversation
from app.schemas.creative_brief import CreativeMode, ProjectCreativeBriefUpdate
from app.services.project_service import get_project_or_404


def get_or_create_brief(db: Session, project_id: str) -> ProjectCreativeBrief:
    """Return the project's persistent creative brief, creating a default if absent."""
    get_project_or_404(db, project_id)
    brief = db.scalar(
        select(ProjectCreativeBrief).where(
            ProjectCreativeBrief.project_id == project_id
        )
    )
    if brief is not None:
        return brief

    brief = ProjectCreativeBrief(
        project_id=project_id,
        creative_mode="viral_reel",
    )
    db.add(brief)
    db.commit()
    db.refresh(brief)
    return brief


def update_brief(
    db: Session,
    project_id: str,
    payload: ProjectCreativeBriefUpdate,
) -> ProjectCreativeBrief:
    """Partially update a project's persistent creative brief."""
    brief = get_or_create_brief(db, project_id)
    updates = payload.model_dump(exclude_unset=True)
    for key, value in updates.items():
        setattr(brief, key, value)

    if "creative_mode" in updates and updates["creative_mode"]:
        conv = db.scalar(
            select(StudioConversation).where(
                StudioConversation.project_id == project_id
            )
        )
        if conv is not None:
            conv.creative_mode = updates["creative_mode"]

    db.commit()
    db.refresh(brief)
    return brief


def set_creative_mode(
    db: Session,
    project_id: str,
    creative_mode: CreativeMode,
) -> ProjectCreativeBrief:
    """Switch the project's active creative mode while preserving all brief fields."""
    return update_brief(
        db,
        project_id,
        ProjectCreativeBriefUpdate(creative_mode=creative_mode),
    )
