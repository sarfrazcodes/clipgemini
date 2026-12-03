from abc import ABC, abstractmethod
from typing import Any

from app.schemas.editing_plan import EditingPlanDocument


class AIIntelligenceProvider(ABC):
    """Interface for AI editing-plan generation (e.g., Google Gemini)."""

    @abstractmethod
    async def generate_editing_plan(
        self,
        prompt: str,
        asset_analyses: list[dict[str, Any]],
        previous_plan: EditingPlanDocument | None = None,
    ) -> EditingPlanDocument:
        """Return a strictly validated EditingPlanDocument from natural language."""
