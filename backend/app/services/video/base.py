from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class VideoAnalyzer(ABC):
    """Interface for inspecting media metadata, scenes, and thumbnails (FFprobe/OpenCV)."""

    @abstractmethod
    def probe_metadata(self, file_path: Path) -> dict[str, Any]:
        """Extract technical metadata (duration, resolution, fps, codecs)."""

    @abstractmethod
    def generate_thumbnail(self, file_path: Path, output_path: Path, timestamp_sec: float = 0.0) -> Path:
        """Generate a preview thumbnail image at the requested timestamp."""
