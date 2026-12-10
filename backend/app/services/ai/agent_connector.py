from abc import ABC, abstractmethod
import os
from typing import Any

from app.core.config import get_settings


class AIAgentProvider(ABC):
    """Future-compatible provider abstraction for Gemini, OpenAI, and local MCP agents."""

    name: str

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def capabilities(self) -> dict[str, Any]: ...


class GeminiAgentProvider(AIAgentProvider):
    name = "gemini"

    def is_available(self) -> bool:
        return bool(get_settings().GEMINI_API_KEY.strip())

    def capabilities(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "configured": self.is_available(),
            "model": get_settings().GEMINI_MODEL,
            "structured_outputs": True,
            "multimodal_vision": True,
        }


class OpenAIAgentProvider(AIAgentProvider):
    """Interface stub for future BYO OpenAI API key integration (not active in zero-budget mode)."""

    name = "openai"

    def is_available(self) -> bool:
        return bool(os.getenv("OPENAI_API_KEY", "").strip())

    def capabilities(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "configured": self.is_available(),
            "note": "Provider abstraction interface ready; set OPENAI_API_KEY to enable future adapter.",
        }


class LocalMCPAgentBridge(AIAgentProvider):
    """Represents the workspace-scoped stdio MCP companion for external agent apps."""

    name = "clipgemini_mcp_companion"

    def is_available(self) -> bool:
        return bool(os.getenv("CLIPGEMINI_PROJECT_ID", "").strip())

    def capabilities(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "configured": self.is_available(),
            "transport": "stdio_jsonrpc",
            "allowlisted_tools": [
                "get_project_context",
                "list_source_videos",
                "get_reference_profile",
                "search_stock_assets",
                "inspect_media",
                "get_editing_plan",
                "propose_timeline_changes",
                "validate_editing_plan",
                "render_preview",
                "render_final_export",
            ],
            "sandboxed_to_workspace": True,
        }
