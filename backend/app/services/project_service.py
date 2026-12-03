from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.exceptions import AppException, NotFoundError
from app.core.logging import get_logger
from app.models.project import Project
from app.schemas.project import ProjectCreate, ProjectUpdate
from app.services.storage.factory import get_storage_provider

logger = get_logger(__name__)


def list_projects(db: Session) -> list[Project]:
    """Return all projects ordered by most recently updated."""
    try:
        stmt = select(Project).order_by(Project.updated_at.desc())
        return list(db.scalars(stmt).all())
    except SQLAlchemyError as exc:
        logger.exception("Database error while listing projects")
        raise AppException("Database unavailable while listing projects.", status_code=503, error_code="database_error") from exc


def get_project_or_404(db: Session, project_id: str) -> Project:
    """Fetch a project by ID or raise NotFoundError."""
    try:
        project = db.get(Project, project_id)
    except SQLAlchemyError as exc:
        logger.exception("Database error while fetching project %s", project_id)
        raise AppException("Database error while fetching project.", status_code=503, error_code="database_error") from exc
    if project is None:
        raise NotFoundError(f"Project '{project_id}' not found.")
    return project


def create_project(db: Session, payload: ProjectCreate) -> Project:
    """Create and persist a new project."""
    project = Project(name=payload.name, description=payload.description)
    try:
        db.add(project)
        db.commit()
        db.refresh(project)
        return project
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Database error while creating project")
        raise AppException("Failed to create project.", status_code=500, error_code="database_error") from exc


def update_project(db: Session, project_id: str, payload: ProjectUpdate) -> Project:
    """Update mutable fields of an existing project."""
    project = get_project_or_404(db, project_id)
    update_data = payload.model_dump(exclude_unset=True)
    if "status" in update_data and update_data["status"] is not None:
        update_data["status"] = update_data["status"].value

    for field, value in update_data.items():
        setattr(project, field, value)

    try:
        db.commit()
        db.refresh(project)
        return project
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Database error while updating project %s", project_id)
        raise AppException("Failed to update project.", status_code=500, error_code="database_error") from exc


def delete_project(db: Session, project_id: str) -> None:
    """Delete a project, cascade-remove its dependent records, and clean its stored files."""
    project = get_project_or_404(db, project_id)
    file_keys = [asset.storage_key for asset in project.media_assets]
    thumb_keys = [asset.thumbnail_key for asset in project.media_assets if asset.thumbnail_key]
    try:
        db.delete(project)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Database error while deleting project %s", project_id)
        raise AppException("Failed to delete project.", status_code=500, error_code="database_error") from exc

    storage = get_storage_provider()
    for key in (*file_keys, *thumb_keys):
        storage.delete_file(key)
    storage.cleanup_temporary(project_id)
