from pathlib import Path
import shutil

from app.core.config import get_settings
from app.core.exceptions import ValidationError
from app.models.media_asset import MediaAsset
from app.schemas.editing_plan import (
    ALLOWED_MOTION_EFFECTS,
    ALLOWED_TRANSITION_TYPES,
    OUTPUT_PROFILES,
    EditingPlanDocument,
)


class RenderValidator:
    """Validates editing plans, source assets, transitions, and disk space before rendering."""

    def validate(
        self,
        *,
        plan: EditingPlanDocument,
        project_id: str,
        assets_by_id: dict[str, MediaAsset],
        asset_paths: dict[str, Path],
        storage_root: Path,
    ) -> None:
        settings = get_settings()

        if not plan.clips:
            raise ValidationError("Editing plan contains no clips to render.")

        if plan.aspect_ratio not in OUTPUT_PROFILES:
            raise ValidationError(f"Unsupported aspect ratio '{plan.aspect_ratio}'.")

        expected_w, expected_h = OUTPUT_PROFILES[plan.aspect_ratio]
        if plan.width != expected_w or plan.height != expected_h:
            raise ValidationError(
                f"Output dimensions {plan.width}x{plan.height} do not match aspect ratio {plan.aspect_ratio}."
            )

        # Check available disk space
        storage_root.mkdir(parents=True, exist_ok=True)
        free_bytes = shutil.disk_usage(storage_root).free
        min_bytes = settings.RENDER_MIN_FREE_DISK_MB * 1024 * 1024
        if free_bytes < min_bytes:
            raise ValidationError(
                f"Insufficient disk space for rendering (requires at least {settings.RENDER_MIN_FREE_DISK_MB} MB free)."
            )

        ordered_clips = sorted(
            [c for c in plan.clips if c.enabled],
            key=lambda c: c.sequence_index,
        )
        if not ordered_clips:
            raise ValidationError("Editing plan has no enabled clips to render.")

        for clip in ordered_clips:
            if clip.transition_in != "none":
                raise ValidationError(
                    "Legacy transition_in is not supported; use structured clip.transition."
                )
            if clip.transition.type not in ALLOWED_TRANSITION_TYPES:
                raise ValidationError(
                    f"Unsupported transition type '{clip.transition.type}'."
                )
            if clip.motion.effect not in ALLOWED_MOTION_EFFECTS:
                raise ValidationError(
                    f"Unsupported motion effect '{clip.motion.effect}'."
                )
            if clip.transition.duration_seconds < 0.0 or clip.transition.duration_seconds > 2.0:
                raise ValidationError(
                    f"Transition duration {clip.transition.duration_seconds}s must be between 0.0s and 2.0s."
                )

            if not (0.5 <= clip.playback_speed <= 2.0):
                raise ValidationError(
                    f"Unsupported playback speed {clip.playback_speed}x (allowed: 0.5x to 2.0x)."
                )

            asset = assets_by_id.get(clip.asset_id)
            if asset is None:
                raise ValidationError(f"Source asset '{clip.asset_id}' does not exist.")
            if asset.project_id != project_id:
                raise ValidationError(
                    f"Source asset '{clip.asset_id}' does not belong to project '{project_id}'."
                )
            if (asset.asset_role or "other") == "reference_reel":
                raise ValidationError(
                    f"Asset '{asset.original_filename}' is a style reference reel and cannot be rendered as source footage unless explicitly converted."
                )

            source_path = asset_paths.get(clip.asset_id)
            if source_path is None or not source_path.is_file():
                raise ValidationError(
                    f"Source media file for '{asset.original_filename}' is missing from storage."
                )

            if clip.source_start_sec < 0.0 or clip.source_end_sec <= clip.source_start_sec:
                raise ValidationError(
                    f"Invalid trim interval ({clip.source_start_sec}s - {clip.source_end_sec}s)."
                )

            if (
                clip.item_type == "video"
                and asset.duration_seconds is not None
                and clip.source_end_sec > asset.duration_seconds + 0.05
            ):
                raise ValidationError(
                    f"Clip end time {clip.source_end_sec}s exceeds source duration {asset.duration_seconds}s."
                )

        if plan.background_music and plan.background_music.asset_id:
            bg_id = plan.background_music.asset_id
            bg_asset = assets_by_id.get(bg_id)
            if bg_asset is None:
                raise ValidationError(f"Background music asset '{bg_id}' does not exist.")
            if bg_asset.project_id != project_id:
                raise ValidationError(
                    f"Background music asset '{bg_id}' does not belong to project '{project_id}'."
                )
            if (bg_asset.asset_role or "other") == "reference_reel":
                raise ValidationError(
                    "Reference reel audio cannot be used in the final rendered output."
                )
            bg_path = asset_paths.get(bg_id)
            if bg_path is None or not bg_path.is_file():
                raise ValidationError("Background music file is missing from storage.")

        for extra_label, extra_id in (
            ("Voiceover", plan.voiceover.asset_id if plan.voiceover else None),
            ("Logo overlay", plan.logo_overlay.asset_id if plan.logo_overlay else None),
        ):
            if extra_id:
                extra_asset = assets_by_id.get(extra_id)
                if extra_asset is None:
                    raise ValidationError(f"{extra_label} asset '{extra_id}' does not exist.")
                if extra_asset.project_id != project_id:
                    raise ValidationError(
                        f"{extra_label} asset '{extra_id}' does not belong to project '{project_id}'."
                    )
                ep = asset_paths.get(extra_id)
                if ep is None or not ep.is_file():
                    raise ValidationError(f"{extra_label} file is missing from storage.")
