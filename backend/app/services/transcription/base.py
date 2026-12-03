from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class TranscriptionProvider(ABC):
    """Interface for speech-to-text transcription (e.g., ElevenLabs Scribe)."""

    @abstractmethod
    async def transcribe(self, audio_path: Path) -> list[dict[str, Any]]:
        """Return word- or segment-level timestamped transcript entries."""
