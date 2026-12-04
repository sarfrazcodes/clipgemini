from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationError
from app.models.media_asset import MediaAsset
from app.models.studio_asset_request import StudioAssetRequest
from app.schemas.asset_request import StudioAssetRequestCreate
from app.services.project_service import get_project_or_404
from app.services.studio_conversation_service import get_or_create_conversation


def list_asset_requests(db: Session, project_id: str) -> list[StudioAssetRequest]:
    get_project_or_404(db, project_id)
    return list(
        db.scalars(
            select(StudioAssetRequest)
            .where(StudioAssetRequest.project_id == project_id)
            .order_by(StudioAssetRequest.created_at.desc())
        ).all()
    )


def create_asset_request(
    db: Session,
    project_id: str,
    payload: StudioAssetRequestCreate,
) -> StudioAssetRequest:
    conv = get_or_create_conversation(db, project_id)
    # Prevent duplicate pending request for same role & media type
    existing = db.scalar(
        select(StudioAssetRequest).where(
            StudioAssetRequest.project_id == project_id,
            StudioAssetRequest.requested_media_type == payload.requested_media_type,
            StudioAssetRequest.requested_asset_role == payload.requested_asset_role,
            StudioAssetRequest.status == "pending",
        )
    )
    if existing is not None:
        return existing

    formats = payload.accepted_formats or (
        ["PNG", "JPG", "WebP"]
        if payload.requested_media_type == "image"
        else (
            ["MP3", "WAV", "AAC", "M4A"]
            if payload.requested_media_type == "audio"
            else ["MP4", "MOV", "WebM"]
        )
    )
    row = StudioAssetRequest(
        project_id=project_id,
        conversation_id=conv.id,
        requested_media_type=payload.requested_media_type,
        requested_asset_role=payload.requested_asset_role,
        title=payload.title,
        reason=payload.reason,
        detailed_description=payload.detailed_description,
        recommended_content=payload.recommended_content,
        required_or_optional=payload.required_or_optional,
        accepted_formats=formats,
        status="pending",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def fulfill_asset_request(
    db: Session,
    request_id: str,
    asset_ids: list[str],
) -> StudioAssetRequest:
    row = db.get(StudioAssetRequest, request_id)
    if row is None:
        raise NotFoundError("Asset request not found.")
    assets = list(
        db.scalars(
            select(MediaAsset).where(
                MediaAsset.id.in_(asset_ids),
                MediaAsset.project_id == row.project_id,
            )
        ).all()
    )
    if len(assets) != len(asset_ids):
        raise ValidationError("One or more assets do not belong to this project.")

    for a in assets:
        if row.requested_asset_role and row.requested_asset_role != "other":
            a.asset_role = row.requested_asset_role

    row.status = "fulfilled"
    row.fulfilled_asset_ids = list(dict.fromkeys([*(row.fulfilled_asset_ids or []), *asset_ids]))
    db.commit()
    db.refresh(row)
    return row


def skip_asset_request(db: Session, request_id: str) -> StudioAssetRequest:
    row = db.get(StudioAssetRequest, request_id)
    if row is None:
        raise NotFoundError("Asset request not found.")
    if row.required_or_optional == "required":
        raise ValidationError("Required asset request cannot be skipped; upload or select an asset.")
    row.status = "skipped"
    db.commit()
    db.refresh(row)
    return row


def build_smart_prompt_suggestions(db: Session, project_id: str) -> list[str]:
    """Generate context-aware Copilot prompt shortcuts based on actual project assets and state."""
    from app.services.ai.project_context_builder import ProjectContextBuilder

    ctx = ProjectContextBuilder().build_context(db, project_id)
    counts = ctx.asset_catalogue_summary.get("counts_by_type", {})
    roles = ctx.asset_catalogue_summary.get("counts_by_role", {})
    has_video = counts.get("video", 0) > 0
    has_image = counts.get("image", 0) > 0
    has_audio = counts.get("audio", 0) > 0
    has_plan = bool(ctx.editing_state.get("has_active_plan"))
    has_transcripts = len(ctx.audio_context.get("transcripts") or []) > 0

    suggestions: list[str] = []
    if ctx.creative_mode == "brand_promo":
        if roles.get("website_screenshot", 0) > 0 or has_image:
            suggestions.append("Showcase the dashboard and animate my product screenshots")
        if has_video:
            suggestions.append("Create a product launch video from my screen recordings")
        suggestions.append("Highlight key features and add a clear call to action")
        if not has_audio:
            suggestions.append("Add a professional voiceover")
    else:
        if has_video and not has_plan:
            suggestions.append("Find the strongest moments and create a cinematic 30-second reel")
        if has_audio:
            suggestions.append("Sync the montage with the soundtrack beat drop")
        if has_transcripts:
            suggestions.append("Start with the dialogue and add Roman Hindi captions")
        if has_plan:
            suggestions.append("Make the transitions more dramatic after the drop")

    if not suggestions:
        suggestions = [
            "Analyze my uploaded media and propose an editing plan",
            "Create a 30-second vertical 9:16 edit",
        ]
    return suggestions[:5]
