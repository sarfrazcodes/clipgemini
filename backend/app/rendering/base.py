from abc import ABC, abstractmethod
from pathlib import Path

from app.schemas.editing_plan import EditingPlanDocument


class VideoRenderer(ABC):
    """Interface for deterministic video rendering from a validated EditingPlanDocument."""

    @abstractmethod
    def render(
        self,
        plan: EditingPlanDocument,
        asset_paths: dict[str, Path],
        output_path: Path,
    ) -> Path:
        """Execute validated rendering operations and return the output file path."""
