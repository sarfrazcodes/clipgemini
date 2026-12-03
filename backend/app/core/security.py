import re
from pathlib import Path

from app.core.config import get_settings
from app.core.exceptions import ValidationError

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(filename: str) -> str:
    """Normalize an uploaded filename to prevent path traversal or unsafe characters."""
    base_name = Path(filename).name.strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base_name).strip("._")
    if not cleaned:
        raise ValidationError("Invalid filename provided.")
    return cleaned


def validate_media_extension(filename: str) -> str:
    """Validate that the file extension is an allowed video or audio format."""
    settings = get_settings()
    ext = Path(filename).suffix.lower()
    allowed = settings.ALLOWED_VIDEO_EXTENSIONS + settings.ALLOWED_AUDIO_EXTENSIONS
    if ext not in allowed:
        raise ValidationError(
            f"Unsupported media extension '{ext}'. Allowed: {', '.join(allowed)}"
        )
    return ext


def resolve_safe_path(base_dir: Path, relative_path: str) -> Path:
    """Resolve a relative storage key safely inside base_dir, rejecting path traversal."""
    resolved_base = base_dir.resolve()
    target = (resolved_base / relative_path).resolve()
    if resolved_base != target and resolved_base not in target.parents:
        raise ValidationError("Invalid storage path: directory traversal detected.")
    return target
