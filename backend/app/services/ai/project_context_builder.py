import hashlib
import json
from typing import Any
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.editing_plan import EditingPlan, PlanGenerationStatus
from app.models.github_repo import GitHubRepositoryReference
from app.models.media_asset import MediaAsset
from app.models.music_analysis import MusicAnalysis
from app.models.reference_style import ReferenceStyleProfile
from app.models.stock_media import StockMediaRecord
from app.models.studio_asset_request import StudioAssetRequest
from app.models.transcription import TranscriptionStatus
from app.models.video_analysis import AnalysisStatus, VideoAnalysis
from app.services.creative_brief_service import get_or_create_brief
from app.services.project_service import get_project_or_404
from app.services.studio_conversation_service import (
    get_or_create_conversation,
    list_studio_messages,
)
from app.services.transcription_service import get_latest_transcription

BRAND_PROMO_SYSTEM_INSTRUCTION = (
    "You are the ClipGemini BRAND PROMO DIRECTOR.\n"
    "Prioritize:\n"
    "- Brand identity, product understanding, and clear feature communication.\n"
    "- Promotional storytelling: problem/hook -> product showcase -> key benefits -> clear call to action.\n"
    "- Voiceover/narration alignment, product imagery, website/feature screenshots, and screen recordings.\n"
    "- Crisp text callouts, brand consistency, and preserving all manual user edits and captions."
)

VIRAL_REEL_SYSTEM_INSTRUCTION = (
    "You are the ClipGemini VIRAL REEL DIRECTOR.\n"
    "Prioritize:\n"
    "- An immediate visual opening hook within the first 1.5 seconds.\n"
    "- Dialogue context, musical structure, beat alignment, and emotional progression.\n"
    "- Strong visual moments, dynamic editing rhythm, purposeful transitions, captions, and a memorable ending.\n"
    "- Preserving all manual user edits, manually edited captions, and existing timeline choices."
)

_MAX_CATALOGUE_ASSETS_IN_PROMPT = 35


class ProjectContextSnapshot(BaseModel):
    """Structured, versioned project context reconstructed before every Gemini call."""

    context_version: str = "1.0"
    context_fingerprint: str = ""
    creative_mode: str = "viral_reel"
    system_instruction: str = ""
    project: dict[str, Any] = Field(default_factory=dict)
    creative_brief: dict[str, Any] = Field(default_factory=dict)
    asset_catalogue_summary: dict[str, Any] = Field(default_factory=dict)
    asset_catalogue: list[dict[str, Any]] = Field(default_factory=list)
    visual_analyses: list[dict[str, Any]] = Field(default_factory=list)
    audio_context: dict[str, Any] = Field(default_factory=dict)
    editing_state: dict[str, Any] = Field(default_factory=dict)
    conversation_history: dict[str, Any] = Field(default_factory=dict)
    asset_requests: list[dict[str, Any]] = Field(default_factory=list)
    github_product_brief: dict[str, Any] = Field(default_factory=dict)
    reference_style_profile: dict[str, Any] = Field(default_factory=dict)
    stock_media_provenance: list[dict[str, Any]] = Field(default_factory=list)
    constraints: dict[str, Any] = Field(default_factory=dict)


class ProjectContextBuilder:
    """
    Reconstructs complete, bounded project memory before every Gemini request.
    Ensures Gemini never depends on cross-request memory and never receives 100+ raw images.
    """

    def build_context(
        self,
        db: Session,
        project_id: str,
        *,
        selected_asset_ids: list[str] | None = None,
    ) -> ProjectContextSnapshot:
        project = get_project_or_404(db, project_id)
        brief = get_or_create_brief(db, project_id)
        conv = get_or_create_conversation(db, project_id)
        messages = list_studio_messages(db, project_id)

        assets = list(
            db.scalars(
                select(MediaAsset)
                .where(MediaAsset.project_id == project_id)
                .order_by(MediaAsset.created_at.desc())
            ).all()
        )
        selected_set = set(selected_asset_ids or [])

        # Catalogue summary + bounded role-prioritized items (never dump 100 full images)
        counts_by_type = {"video": 0, "image": 0, "audio": 0}
        counts_by_role: dict[str, int] = {}
        for a in assets:
            mtype = (
                "image"
                if a.content_type.startswith("image/")
                else ("audio" if a.content_type.startswith("audio/") else "video")
            )
            counts_by_type[mtype] += 1
            role = a.asset_role or "other"
            counts_by_role[role] = counts_by_role.get(role, 0) + 1

        prioritized_assets = sorted(
            [a for a in assets if (a.asset_role or "other") != "reference_reel"],
            key=lambda a: (
                0 if a.id in selected_set else 1,
                0 if a.asset_role == "brand_logo" else (1 if (a.asset_role and a.asset_role != "other") else 2),
                0 if not a.content_type.startswith("image/") else 1,
            ),
        )[:_MAX_CATALOGUE_ASSETS_IN_PROMPT]

        catalogue_items = [
            {
                "asset_id": a.id,
                "filename": a.original_filename,
                "media_type": (
                    "image"
                    if a.content_type.startswith("image/")
                    else ("audio" if a.content_type.startswith("audio/") else "video")
                ),
                "asset_role": a.asset_role or "other",
                "duration_seconds": a.duration_seconds,
                "resolution": f"{a.width}x{a.height}" if a.width and a.height else None,
                "has_thumbnail": bool(a.thumbnail_key),
                "selected": a.id in selected_set,
            }
            for a in prioritized_assets
        ]

        # Visual analyses (for prioritized/selected assets)
        visual_analyses: list[dict[str, Any]] = []
        for a in prioritized_assets:
            if a.content_type.startswith("audio/"):
                continue
            va = db.scalar(
                select(VideoAnalysis)
                .where(
                    VideoAnalysis.asset_id == a.id,
                    VideoAnalysis.status == AnalysisStatus.COMPLETED.value,
                )
                .order_by(VideoAnalysis.created_at.desc())
                .limit(1)
            )
            if va is not None and va.analysis_json:
                aj = va.analysis_json
                visual_analyses.append(
                    {
                        "asset_id": a.id,
                        "filename": a.original_filename,
                        "summary": aj.get("summary", ""),
                        "interesting_moments": (aj.get("interesting_moments") or [])[:6],
                        "scenes_count": len(aj.get("scenes") or []),
                    }
                )

        # Latest active editing plan
        active_plan = db.scalar(
            select(EditingPlan)
            .where(
                EditingPlan.project_id == project_id,
                EditingPlan.is_active.is_(True),
                EditingPlan.status == PlanGenerationStatus.COMPLETED.value,
            )
            .order_by(EditingPlan.version.desc())
            .limit(1)
        )
        editing_state: dict[str, Any] = {"has_active_plan": False}
        plan_doc_dict: dict[str, Any] = {}
        if active_plan and active_plan.plan_json:
            plan_doc_dict = active_plan.plan_json
            clips = plan_doc_dict.get("clips") or []
            captions = plan_doc_dict.get("captions") or []
            editing_state = {
                "has_active_plan": True,
                "plan_id": active_plan.id,
                "version": active_plan.version,
                "aspect_ratio": plan_doc_dict.get("aspect_ratio"),
                "estimated_duration_seconds": plan_doc_dict.get("estimated_duration_seconds"),
                "clips_count": len(clips),
                "clips": [
                    {
                        "clip_id": c.get("id"),
                        "asset_id": c.get("asset_id"),
                        "filename": c.get("original_filename"),
                        "source_start_sec": c.get("source_start_sec"),
                        "source_end_sec": c.get("source_end_sec"),
                        "timeline_start_sec": c.get("timeline_start_sec"),
                        "playback_speed": c.get("playback_speed"),
                        "transition": c.get("transition"),
                    }
                    for c in clips[:25]
                ],
                "manually_edited_captions": [
                    {
                        "caption_id": cap.get("caption_id"),
                        "text": cap.get("text"),
                        "start_time": cap.get("start_time"),
                        "end_time": cap.get("end_time"),
                    }
                    for cap in captions
                    if cap.get("manually_edited")
                ][:15],
                "background_music": plan_doc_dict.get("background_music"),
            }

        # Audio context (soundtrack + music analysis + dialogue transcripts)
        soundtrack_id = (
            brief.soundtrack_asset_id
            or (plan_doc_dict.get("background_music") or {}).get("asset_id")
        )
        music_summary: dict[str, Any] | None = None
        if soundtrack_id:
            ma = db.scalar(
                select(MusicAnalysis)
                .where(MusicAnalysis.asset_id == soundtrack_id)
                .order_by(MusicAnalysis.created_at.desc())
                .limit(1)
            )
            if ma is not None:
                music_summary = {
                    "asset_id": soundtrack_id,
                    "duration": ma.duration,
                    "estimated_bpm": ma.estimated_bpm,
                    "confidence": ma.confidence,
                    "is_reliable": ma.is_reliable,
                    "sections": ma.musical_sections[:10],
                }

        transcripts_summary: list[dict[str, Any]] = []
        for a in prioritized_assets[:10]:
            if a.content_type.startswith("image/"):
                continue
            tr = get_latest_transcription(db, a.id)
            if tr and tr.status == TranscriptionStatus.COMPLETED.value:
                transcripts_summary.append(
                    {
                        "asset_id": a.id,
                        "filename": a.original_filename,
                        "language": tr.detected_language,
                        "text_excerpt": (tr.full_text or "")[:300],
                        "romanized_excerpt": (tr.romanized_text or "")[:300],
                    }
                )

        recent_msgs = [
            {
                "role": m.role,
                "content": m.content[:300],
                "operations_count": len(m.operation_json or []),
                "plan_revision": m.related_plan_revision,
            }
            for m in messages[-10:]
        ]

        mode = brief.creative_mode or "viral_reel"
        sys_inst = (
            BRAND_PROMO_SYSTEM_INSTRUCTION
            if mode == "brand_promo"
            else VIRAL_REEL_SYSTEM_INSTRUCTION
        )

        pending_requests = db.scalars(
            select(StudioAssetRequest)
            .where(
                StudioAssetRequest.project_id == project_id,
                StudioAssetRequest.status == "pending",
            )
            .order_by(StudioAssetRequest.created_at.desc())
        ).all()
        asset_requests_summary = [
            {
                "id": r.id,
                "requested_media_type": r.requested_media_type,
                "requested_asset_role": r.requested_asset_role,
                "title": r.title,
                "reason": r.reason,
                "required_or_optional": r.required_or_optional,
            }
            for r in pending_requests[:10]
        ]

        github_ref = db.scalar(
            select(GitHubRepositoryReference).where(
                GitHubRepositoryReference.project_id == project_id
            )
        )
        github_brief = (
            dict(github_ref.analysis_json or {})
            if github_ref and github_ref.analysis_status == "completed"
            else {}
        )

        ref_row = db.scalar(
            select(ReferenceStyleProfile).where(
                ReferenceStyleProfile.project_id == project_id,
                ReferenceStyleProfile.status == "completed",
            )
        )
        ref_profile_summary = (
            {
                "id": ref_row.id,
                "human_summary": ref_row.human_summary,
                **(ref_row.profile_json or {}),
            }
            if ref_row
            else {}
        )

        stock_rows = db.scalars(
            select(StockMediaRecord)
            .where(StockMediaRecord.project_id == project_id)
            .order_by(StockMediaRecord.downloaded_at.desc())
        ).all()
        stock_summary = [
            {
                "asset_id": s.asset_id,
                "provider": s.provider,
                "creator": s.creator,
                "license_name": s.license_name,
                "attribution": s.attribution_requirements,
            }
            for s in stock_rows[:20]
        ]

        snapshot_payload: dict[str, Any] = {
            "context_version": "1.0",
            "creative_mode": mode,
            "project": {
                "id": project.id,
                "name": project.name,
                "description": project.description or "",
            },
            "creative_brief": {
                "creative_mode": mode,
                "project_purpose": brief.project_purpose,
                "brand_name": brief.brand_name,
                "product_name": brief.product_name,
                "product_description": brief.product_description,
                "target_audience": brief.target_audience,
                "platform": brief.platform,
                "desired_duration": brief.desired_duration,
                "aspect_ratio": brief.aspect_ratio,
                "editing_style": brief.editing_style,
                "tone": brief.tone,
                "key_messages": brief.key_messages,
                "product_benefits": brief.product_benefits,
                "call_to_action": brief.call_to_action,
                "preferred_language": brief.preferred_language,
                "caption_script": brief.caption_script,
                "soundtrack_asset_id": brief.soundtrack_asset_id,
                "dialogue_asset_id": brief.dialogue_asset_id,
                "additional_instructions": brief.additional_instructions,
            },
            "asset_catalogue_summary": {
                "total_assets": len(assets),
                "shown_in_catalogue": len(catalogue_items),
                "counts_by_type": counts_by_type,
                "counts_by_role": counts_by_role,
            },
            "asset_catalogue": catalogue_items,
            "visual_analyses": visual_analyses,
            "audio_context": {
                "soundtrack_asset_id": soundtrack_id,
                "dialogue_asset_id": brief.dialogue_asset_id,
                "music_analysis": music_summary,
                "transcripts": transcripts_summary,
            },
            "editing_state": editing_state,
            "conversation_history": {
                "context_summary": conv.context_summary,
                "recent_messages": recent_msgs,
            },
            "asset_requests": asset_requests_summary,
            "github_product_brief": github_brief,
            "reference_style_profile": ref_profile_summary,
            "stock_media_provenance": stock_summary,
            "constraints": {
                "supported_aspect_ratios": ["9:16", "16:9", "1:1", "4:5"],
                "supported_transitions": [
                    "cut",
                    "cross_dissolve",
                    "fade_through_black",
                    "wipe_left",
                    "slide_left",
                    "slide_right",
                    "circle_open",
                    "radial",
                    "flash_white",
                    "flash_black",
                    "zoom_transition",
                    "whip_pan",
                    "blur_transition",
                    "glitch",
                ],
                "preserve_manual_edits": True,
            },
        }

        fp = hashlib.sha256(
            json.dumps(snapshot_payload, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        conv.context_fingerprint = fp
        db.commit()

        return ProjectContextSnapshot(
            context_version="1.0",
            context_fingerprint=fp,
            creative_mode=mode,
            system_instruction=sys_inst,
            **{
                k: v
                for k, v in snapshot_payload.items()
                if k not in ("context_version", "creative_mode")
            },
        )
