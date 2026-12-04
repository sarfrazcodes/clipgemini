from datetime import datetime
from typing import Any
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.database.session import get_db
from app.models.github_repo import GitHubRepositoryReference
from app.services.ai.github_repo_analyzer import GitHubRepoAnalyzer
from app.services.project_service import get_project_or_404

router = APIRouter(tags=["github-repo"])


class GitHubRepoAnalyzeRequest(BaseModel):
    repo_url: str = Field(min_length=10, max_length=500)


class GitHubRepoReferenceRead(BaseModel):
    id: str
    project_id: str
    repo_url: str
    owner: str
    repo_name: str
    default_branch: str
    visibility: str
    last_analyzed_commit_sha: str | None = None
    analysis_status: str
    analysis_json: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    analyzed_at: datetime | None = None


@router.post(
    "/projects/{project_id}/github-repo",
    response_model=GitHubRepoReferenceRead,
)
def analyze_project_github_repo(
    project_id: str,
    payload: GitHubRepoAnalyzeRequest,
    db: Session = Depends(get_db),
) -> GitHubRepoReferenceRead:
    row = GitHubRepoAnalyzer().analyze_repository(db, project_id, payload.repo_url)
    return GitHubRepoReferenceRead.model_validate(row, from_attributes=True)


@router.get(
    "/projects/{project_id}/github-repo",
    response_model=GitHubRepoReferenceRead,
)
def get_project_github_repo(
    project_id: str,
    db: Session = Depends(get_db),
) -> GitHubRepoReferenceRead:
    get_project_or_404(db, project_id)
    row = db.scalar(
        select(GitHubRepositoryReference).where(
            GitHubRepositoryReference.project_id == project_id
        )
    )
    if row is None:
        raise NotFoundError("No GitHub repository linked to this project.")
    return GitHubRepoReferenceRead.model_validate(row, from_attributes=True)
