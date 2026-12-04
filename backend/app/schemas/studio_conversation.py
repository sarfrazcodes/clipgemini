from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class StudioMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    conversation_id: str
    project_id: str
    role: str
    content: str
    message_type: str
    operation_json: list[dict[str, Any]] = Field(default_factory=list)
    execution_status: str
    related_plan_revision: int | None = None
    client_request_id: str | None = None
    created_at: datetime


class StudioConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    creative_mode: str
    context_summary: str
    context_fingerprint: str | None = None
    summary_message_count: int
    created_at: datetime
    updated_at: datetime
    messages: list[StudioMessageRead] = Field(default_factory=list)
