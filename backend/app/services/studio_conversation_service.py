from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.creative_brief import ProjectCreativeBrief
from app.models.studio_conversation import StudioConversation, StudioMessage
from app.services.project_service import get_project_or_404

_SUMMARIZE_THRESHOLD = 20
_KEEP_RECENT = 10


def get_or_create_conversation(
    db: Session, project_id: str
) -> StudioConversation:
    """Return the project's persistent StudioConversation, creating if needed."""
    get_project_or_404(db, project_id)
    conv = db.scalar(
        select(StudioConversation).where(
            StudioConversation.project_id == project_id
        )
    )
    if conv is not None:
        return conv

    brief = db.scalar(
        select(ProjectCreativeBrief).where(
            ProjectCreativeBrief.project_id == project_id
        )
    )
    conv = StudioConversation(
        project_id=project_id,
        creative_mode=brief.creative_mode if brief else "viral_reel",
        context_summary="",
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def list_studio_messages(db: Session, project_id: str) -> list[StudioMessage]:
    """List persisted Studio messages for a project ordered chronologically."""
    conv = get_or_create_conversation(db, project_id)
    return list(
        db.scalars(
            select(StudioMessage)
            .where(StudioMessage.conversation_id == conv.id)
            .order_by(StudioMessage.created_at.asc())
        ).all()
    )


def find_messages_by_client_request_id(
    db: Session, project_id: str, client_request_id: str
) -> list[StudioMessage]:
    return list(
        db.scalars(
            select(StudioMessage)
            .where(
                StudioMessage.project_id == project_id,
                StudioMessage.client_request_id == client_request_id,
            )
            .order_by(StudioMessage.created_at.asc())
        ).all()
    )


def append_studio_message(
    db: Session,
    *,
    project_id: str,
    role: str,
    content: str,
    message_type: str = "chat",
    operation_json: list[dict[str, Any]] | None = None,
    execution_status: str = "completed",
    related_plan_revision: int | None = None,
    client_request_id: str | None = None,
) -> StudioMessage:
    conv = get_or_create_conversation(db, project_id)
    msg = StudioMessage(
        conversation_id=conv.id,
        project_id=project_id,
        role=role,
        content=content,
        message_type=message_type,
        operation_json=operation_json or [],
        execution_status=execution_status,
        related_plan_revision=related_plan_revision,
        client_request_id=client_request_id,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    summarize_if_needed(db, conv)
    return msg


def summarize_if_needed(
    db: Session,
    conv: StudioConversation,
    *,
    threshold: int = _SUMMARIZE_THRESHOLD,
    keep_recent: int = _KEEP_RECENT,
) -> bool:
    """Compress older conversation turns into conv.context_summary when history grows long."""
    messages = list(
        db.scalars(
            select(StudioMessage)
            .where(StudioMessage.conversation_id == conv.id)
            .order_by(StudioMessage.created_at.asc())
        ).all()
    )
    if len(messages) <= threshold:
        return False

    older = messages[:-keep_recent]
    if len(older) <= conv.summary_message_count:
        return False

    newly_summarized = older[conv.summary_message_count :]
    lines: list[str] = [conv.context_summary] if conv.context_summary else []
    for m in newly_summarized:
        op_note = (
            f" [{len(m.operation_json)} ops -> v{m.related_plan_revision}]"
            if m.operation_json
            else ""
        )
        snippet = m.content.strip().replace("\n", " ")[:140]
        lines.append(f"{m.role}: {snippet}{op_note}")

    conv.context_summary = "\n".join(lines[-20:])
    conv.summary_message_count = len(older)
    db.commit()
    return True
