import inspect
import json
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.core.logging import get_logger
from app.models.copilot_message import CopilotMessage
from app.models.editing_plan import EditingPlan, PlanGenerationStatus
from app.models.media_asset import MediaAsset
from app.models.transcription import TranscriptionStatus
from app.schemas.copilot import (
    CopilotChatResponse,
    CopilotMessageRead,
    CopilotOperation,
)
from app.schemas.editing_plan import (
    OUTPUT_PROFILES,
    CaptionItemSpec,
    CaptionWordTiming,
    EditingPlanDocument,
    EditingPlanSaveRequest,
    TimelineClipSpec,
)
from app.schemas.transcription import TranscriptWord
from app.services import editing_plan_service
from app.services.ai.project_context_builder import (
    ProjectContextBuilder,
    ProjectContextSnapshot,
)
from app.services.ai.structured_output import run_gemini_structured_with_recovery
from app.services.project_service import get_project_or_404
from app.services.studio_conversation_service import append_studio_message
from app.services.transcription.subtitle_service import SubtitleSyncService
from app.services.transcription_service import get_latest_transcription

logger = get_logger(__name__)


class _GeminiCopilotPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assistant_reply: str = Field(min_length=1)
    operations: list[CopilotOperation] = Field(default_factory=list)


class CopilotService:
    """Conversational AI Copilot that emits validated operations on the shared EditingPlanDocument."""

    def propose_operations(
        self,
        *,
        message: str,
        current_plan: EditingPlanDocument,
        assets: list[MediaAsset],
        context_snapshot: ProjectContextSnapshot | None = None,
    ) -> tuple[str, list[CopilotOperation]]:
        settings = get_settings()
        if not settings.GEMINI_API_KEY.strip():
            raise AppException(
                "GEMINI_API_KEY is not configured. Add it to backend/.env to use AI Copilot.",
                status_code=400,
                error_code="missing_gemini_credentials",
            )

        model_name = settings.GEMINI_MODEL
        client = genai.Client(
            api_key=settings.GEMINI_API_KEY,
            http_options=types.HttpOptions(
                timeout=settings.GEMINI_REQUEST_TIMEOUT_SECONDS * 1000
            ),
        )

        clips_summary = [
            {
                "clip_id": c.id,
                "sequence_index": c.sequence_index,
                "asset_id": c.asset_id,
                "filename": c.original_filename,
                "source_start_sec": c.source_start_sec,
                "source_end_sec": c.source_end_sec,
                "playback_speed": c.playback_speed,
                "volume": c.volume,
                "muted": c.muted,
            }
            for c in current_plan.clips
        ]
        captions_summary = [
            {
                "caption_id": cap.caption_id,
                "text": cap.text,
                "start_time": cap.start_time,
                "end_time": cap.end_time,
                "style_id": cap.style_id,
                "manually_edited": cap.manually_edited,
            }
            for cap in current_plan.captions[:20]
        ]
        assets_summary = [
            {
                "asset_id": a.id,
                "filename": a.original_filename,
                "asset_role": a.asset_role,
                "duration_seconds": a.duration_seconds,
                "content_type": a.content_type,
            }
            for a in assets
            if (a.asset_role or "other") != "reference_reel"
        ]

        mode_instruction = (
            context_snapshot.system_instruction
            if context_snapshot is not None
            else "You are the ClipGemini AI Video Editing Copilot."
        )
        brief_json = (
            json.dumps(context_snapshot.creative_brief)
            if context_snapshot is not None
            else "{}"
        )
        history_json = (
            json.dumps(context_snapshot.conversation_history)
            if context_snapshot is not None
            else "{}"
        )

        prompt = (
            f"{mode_instruction}\n"
            f"User request: {message}\n"
            f"Creative brief: {brief_json}\n"
            f"Conversation memory: {history_json}\n"
            f"Current aspect_ratio: {current_plan.aspect_ratio}, target_duration: {current_plan.target_duration_seconds}s\n"
            f"Current timeline clips: {json.dumps(clips_summary)}\n"
            f"Current captions: {json.dumps(captions_summary)}\n"
            f"Available project assets: {json.dumps(assets_summary)}\n\n"
            "Rules:\n"
            "1. Emit ONLY valid operations from the schema using exact clip_id, asset_id, and caption_id values.\n"
            "2. Do NOT overwrite manually_edited captions unless explicitly asked to edit that caption_id.\n"
            "3. Preserve existing manual clip edits unless explicitly asked to change them.\n"
            "4. Never invent shell commands, FFmpeg flags, or unknown asset IDs."
        )

        valid_clip_ids = {c.id for c in current_plan.clips}
        valid_asset_ids = {
            a.id for a in assets if (a.asset_role or "other") != "reference_reel"
        }
        valid_caption_ids = {c.caption_id for c in current_plan.captions}

        def _validate_ops_semantics(parsed: _GeminiCopilotPlan) -> None:
            for idx, op in enumerate(parsed.operations):
                if op.op == "add_clip" and (not op.asset_id or op.asset_id not in valid_asset_ids):
                    raise ValidationError(
                        f"operations[{idx}].asset_id '{op.asset_id}' is missing or forbidden (e.g. reference_reel)."
                    )
                if op.op in ("remove_clip", "reorder_clip", "trim_clip", "set_playback_speed", "set_clip_volume", "mute_clip"):
                    if not op.clip_id or op.clip_id not in valid_clip_ids:
                        raise ValidationError(
                            f"operations[{idx}].clip_id '{op.clip_id}' does not exist on the active timeline."
                        )
                if op.op == "edit_caption" and (not op.caption_id or op.caption_id not in valid_caption_ids):
                    raise ValidationError(
                        f"operations[{idx}].caption_id '{op.caption_id}' does not exist."
                    )

        parsed, _ = run_gemini_structured_with_recovery(
            client=client,
            model_name=model_name,
            contents=[prompt],
            response_model=_GeminiCopilotPlan,
            temperature=0.2,
            error_code="invalid_gemini_response",
            error_prefix="AI Copilot returned an invalid response",
            semantic_validator=_validate_ops_semantics,
            max_attempts=2,
        )
        return parsed.assistant_reply.strip(), parsed.operations


def list_copilot_history(db: Session, project_id: str) -> list[CopilotMessageRead]:
    get_project_or_404(db, project_id)
    rows = list(
        db.scalars(
            select(CopilotMessage)
            .where(CopilotMessage.project_id == project_id)
            .order_by(CopilotMessage.created_at.asc())
        ).all()
    )
    return [
        CopilotMessageRead(
            id=r.id,
            project_id=r.project_id,
            role=r.role,
            content=r.content,
            operations=r.operations_json or [],
            resulting_plan_version=r.resulting_plan_version,
            status=r.status,
            error_message=r.error_message,
            created_at=r.created_at,
        )
        for r in rows
    ]


def apply_copilot_operations(
    db: Session,
    *,
    project_id: str,
    plan_doc: EditingPlanDocument,
    operations: list[CopilotOperation],
    assets_by_id: dict[str, MediaAsset],
) -> EditingPlanDocument:
    """Deterministically apply validated Copilot operations to the shared EditingPlanDocument."""
    updated = plan_doc.model_copy(deep=True)
    clips = list(updated.clips)
    captions = list(updated.captions)

    for op in operations:
        if op.op == "add_clip":
            if not op.asset_id or op.asset_id not in assets_by_id:
                raise ValidationError(f"Unknown asset_id '{op.asset_id}' in add_clip.")
            asset = assets_by_id[op.asset_id]
            if (asset.asset_role or "other") == "reference_reel":
                raise ValidationError(
                    f"Asset '{asset.original_filename}' is a style reference reel and cannot be added as source footage."
                )
            dur = asset.duration_seconds or 5.0
            s_start = op.source_start_sec if op.source_start_sec is not None else 0.0
            s_end = op.source_end_sec if op.source_end_sec is not None else dur
            if s_end > dur + 0.05 or s_end <= s_start:
                raise ValidationError("Invalid source trim interval in add_clip.")
            item_type = (
                "image"
                if asset.content_type.startswith("image/")
                else "audio"
                if asset.content_type.startswith("audio/")
                else "video"
            )
            clips.append(
                TimelineClipSpec(
                    sequence_index=len(clips),
                    asset_id=asset.id,
                    original_filename=asset.original_filename,
                    item_type=item_type,  # type: ignore[arg-type]
                    track_type="A1" if item_type == "audio" else "V1",
                    source_start_sec=round(s_start, 3),
                    source_end_sec=round(min(s_end, dur), 3),
                    selection_reason="Added by AI Copilot",
                )
            )

        elif op.op == "remove_clip":
            if not op.clip_id:
                raise ValidationError("clip_id is required for remove_clip.")
            before = len(clips)
            clips = [c for c in clips if c.id != op.clip_id]
            if len(clips) == before:
                raise ValidationError(f"Clip '{op.clip_id}' not found on timeline.")

        elif op.op == "reorder_clip":
            if not op.clip_id or op.new_sequence_index is None:
                raise ValidationError("clip_id and new_sequence_index are required.")
            target = next((c for c in clips if c.id == op.clip_id), None)
            if target is None:
                raise ValidationError(f"Clip '{op.clip_id}' not found.")
            clips = [c for c in clips if c.id != op.clip_id]
            idx = max(0, min(op.new_sequence_index, len(clips)))
            clips.insert(idx, target)

        elif op.op == "trim_clip":
            target = next((c for c in clips if c.id == op.clip_id), None)
            if target is None:
                raise ValidationError(f"Clip '{op.clip_id}' not found.")
            asset = assets_by_id.get(target.asset_id)
            max_dur = (asset.duration_seconds if asset and asset.duration_seconds else target.source_end_sec)
            new_s = op.source_start_sec if op.source_start_sec is not None else target.source_start_sec
            new_e = op.source_end_sec if op.source_end_sec is not None else target.source_end_sec
            if new_s < 0 or new_e <= new_s or (target.item_type == "video" and new_e > max_dur + 0.05):
                raise ValidationError("Invalid trim interval.")
            target.source_start_sec = round(new_s, 3)
            target.source_end_sec = round(new_e, 3)

        elif op.op == "set_playback_speed":
            target = next((c for c in clips if c.id == op.clip_id), None)
            if target is None or op.playback_speed is None:
                raise ValidationError("Valid clip_id and playback_speed required.")
            target.playback_speed = op.playback_speed

        elif op.op == "set_clip_volume":
            target = next((c for c in clips if c.id == op.clip_id), None)
            if target is None or op.volume is None:
                raise ValidationError("Valid clip_id and volume required.")
            target.volume = op.volume

        elif op.op == "mute_clip":
            target = next((c for c in clips if c.id == op.clip_id), None)
            if target is None or op.muted is None:
                raise ValidationError("Valid clip_id and muted flag required.")
            target.muted = op.muted

        elif op.op == "set_aspect_ratio":
            if op.aspect_ratio and op.aspect_ratio in OUTPUT_PROFILES:
                updated.aspect_ratio = op.aspect_ratio
                updated.width, updated.height = OUTPUT_PROFILES[op.aspect_ratio]

        elif op.op == "set_target_duration":
            if op.target_duration_seconds:
                updated.target_duration_seconds = op.target_duration_seconds

        elif op.op == "set_caption_style":
            updated.subtitles.enabled = True
            if op.style_id:
                updated.subtitles.style_id = op.style_id
            if op.position:
                updated.subtitles.position = op.position
            if op.font_size:
                updated.subtitles.font_size = op.font_size
            for cap in captions:
                if op.style_id:
                    cap.style_id = op.style_id
                if op.position:
                    cap.position = op.position
                if op.font_size:
                    cap.font_size = op.font_size

        elif op.op == "edit_caption":
            target_cap = next((c for c in captions if c.caption_id == op.caption_id), None)
            if target_cap is None:
                raise ValidationError(f"Caption '{op.caption_id}' not found.")
            if op.text is not None and op.text.strip():
                target_cap.text = op.text.strip()
                target_cap.manually_edited = True

        elif op.op == "add_captions_from_transcripts":
            # Preserve real manually_edited captions (ignore "New caption" placeholders)
            manual_caps = [
                c
                for c in captions
                if c.manually_edited and c.text.strip().lower() != "new caption"
            ]
            sub_svc = SubtitleSyncService()
            generated_caps: list[CaptionItemSpec] = []
            style_id = op.style_id or updated.subtitles.style_id
            pos = op.position or updated.subtitles.position
            fsize = op.font_size or updated.subtitles.font_size

            # Recompute timeline offsets first
            t_run = 0.0
            for idx, clip in enumerate(clips):
                clip.sequence_index = idx
                clip.clip_duration_seconds = round(
                    (clip.source_end_sec - clip.source_start_sec) / clip.playback_speed, 3
                )
                clip.timeline_start_sec = round(t_run, 3)
                if clip.enabled:
                    t_run = round(t_run + clip.clip_duration_seconds, 3)

                latest_tr = get_latest_transcription(db, clip.asset_id)
                if (
                    latest_tr is None
                    or latest_tr.status != TranscriptionStatus.COMPLETED.value
                    or not latest_tr.words_json
                ):
                    continue

                use_rom = (
                    latest_tr.romanization_status == "completed"
                    and bool(latest_tr.romanized_words_json)
                )
                raw_words = [
                    TranscriptWord.model_validate(w)
                    for w in (latest_tr.romanized_words_json if use_rom else latest_tr.words_json)
                ]
                mapped = sub_svc.map_words_for_clip(words=raw_words, clip=clip, clip_local=False)
                cues = sub_svc.group_words_into_cues(mapped)
                for cue in cues:
                    # Skip if overlaps a manually edited caption
                    overlaps_manual = any(
                        not (cue.end <= m.start_time or cue.start >= m.end_time)
                        for m in manual_caps
                    )
                    if overlaps_manual:
                        continue
                    cue_words = [
                        CaptionWordTiming(text=w.text, start=w.start, end=w.end)
                        for w in mapped
                        if w.start >= cue.start - 0.01 and w.end <= cue.end + 0.01
                    ]
                    generated_caps.append(
                        CaptionItemSpec(
                            text=cue.text,
                            romanized_text=cue.text if use_rom else None,
                            original_text=None if use_rom else cue.text,
                            start_time=cue.start,
                            end_time=cue.end,
                            style_id=style_id,
                            position=pos,
                            font_size=fsize,
                            words=cue_words,
                        )
                    )
            if not generated_caps and not manual_caps:
                raise ValidationError(
                    "Cannot populate captions: none of the clips on the timeline have a completed speech transcription. Run transcription first."
                )
            captions = sorted(
                [*manual_caps, *generated_caps],
                key=lambda c: c.start_time,
            )
            updated.subtitles.enabled = True

    updated.clips = clips
    updated.captions = captions
    return updated


def handle_copilot_chat(
    db: Session,
    *,
    project_id: str,
    message: str,
    client_request_id: str | None = None,
    copilot_service: CopilotService | None = None,
) -> CopilotChatResponse:
    get_project_or_404(db, project_id)
    copilot_service = copilot_service or CopilotService()

    assets = list(
        db.scalars(
            select(MediaAsset)
            .where(MediaAsset.project_id == project_id)
            .order_by(MediaAsset.created_at.asc())
        ).all()
    )
    assets_by_id = {a.id: a for a in assets}

    active_plan_row = db.scalar(
        select(EditingPlan)
        .where(
            EditingPlan.project_id == project_id,
            EditingPlan.status == PlanGenerationStatus.COMPLETED.value,
        )
        .order_by(EditingPlan.is_active.desc(), EditingPlan.version.desc())
        .limit(1)
    )

    if active_plan_row and active_plan_row.plan_json:
        current_doc = EditingPlanDocument.model_validate(active_plan_row.plan_json)
    else:
        current_doc = EditingPlanDocument(project_id=project_id)

    # Idempotency guard: prevent duplicate execution if same client_request_id is resent
    if client_request_id:
        existing_user = db.scalar(
            select(CopilotMessage)
            .where(
                CopilotMessage.project_id == project_id,
                CopilotMessage.role == "user",
                CopilotMessage.error_message == f"req:{client_request_id}",
            )
            .limit(1)
        )
        if existing_user is not None:
            latest_assistant = db.scalar(
                select(CopilotMessage)
                .where(
                    CopilotMessage.project_id == project_id,
                    CopilotMessage.role == "assistant",
                    CopilotMessage.created_at >= existing_user.created_at,
                )
                .order_by(CopilotMessage.created_at.desc())
                .limit(1)
            )
            if latest_assistant is not None:
                return CopilotChatResponse(
                    assistant_message=CopilotMessageRead(
                        id=latest_assistant.id,
                        project_id=latest_assistant.project_id,
                        role=latest_assistant.role,
                        content=latest_assistant.content,
                        operations=latest_assistant.operations_json or [],
                        resulting_plan_version=latest_assistant.resulting_plan_version,
                        status=latest_assistant.status,
                        error_message=latest_assistant.error_message,
                        created_at=latest_assistant.created_at,
                    ),
                    plan=editing_plan_service.to_plan_read(active_plan_row)
                    if active_plan_row
                    else None,
                    applied_operations=[],
                )

    user_msg = CopilotMessage(
        project_id=project_id,
        role="user",
        content=message.strip(),
        status="completed",
        error_message=f"req:{client_request_id}" if client_request_id else None,
    )
    db.add(user_msg)
    db.commit()

    append_studio_message(
        db,
        project_id=project_id,
        role="user",
        content=message.strip(),
        message_type="chat",
        execution_status="completed",
        client_request_id=client_request_id,
    )

    context_snapshot = ProjectContextBuilder().build_context(db, project_id)

    try:
        sig = inspect.signature(copilot_service.propose_operations)
        if "context_snapshot" in sig.parameters:
            reply_text, ops = copilot_service.propose_operations(
                message=message.strip(),
                current_plan=current_doc,
                assets=assets,
                context_snapshot=context_snapshot,
            )
        else:
            reply_text, ops = copilot_service.propose_operations(
                message=message.strip(),
                current_plan=current_doc,
                assets=assets,
            )

        saved_plan_read = None
        if ops:
            updated_doc = apply_copilot_operations(
                db,
                project_id=project_id,
                plan_doc=current_doc,
                operations=ops,
                assets_by_id=assets_by_id,
            )
            saved_row = editing_plan_service.save_manual_plan_revision(
                db,
                project_id,
                EditingPlanSaveRequest(
                    plan=updated_doc,
                    change_summary=f"Copilot: {message.strip()[:120]}",
                ),
            )
            saved_plan_read = editing_plan_service.to_plan_read(saved_row)

        assistant_msg = CopilotMessage(
            project_id=project_id,
            role="assistant",
            content=reply_text,
            operations_json=[o.model_dump() for o in ops],
            resulting_plan_version=saved_plan_read.version if saved_plan_read else None,
            status="completed",
        )
        db.add(assistant_msg)
        db.commit()
        db.refresh(assistant_msg)

        append_studio_message(
            db,
            project_id=project_id,
            role="assistant",
            content=reply_text,
            message_type="command" if ops else "chat",
            operation_json=[o.model_dump() for o in ops],
            execution_status="completed",
            related_plan_revision=saved_plan_read.version if saved_plan_read else None,
            client_request_id=client_request_id,
        )

        return CopilotChatResponse(
            assistant_message=CopilotMessageRead(
                id=assistant_msg.id,
                project_id=assistant_msg.project_id,
                role=assistant_msg.role,
                content=assistant_msg.content,
                operations=assistant_msg.operations_json or [],
                resulting_plan_version=assistant_msg.resulting_plan_version,
                status=assistant_msg.status,
                error_message=assistant_msg.error_message,
                created_at=assistant_msg.created_at,
            ),
            plan=saved_plan_read,
            applied_operations=ops,
        )
    except AppException as exc:
        err_msg = CopilotMessage(
            project_id=project_id,
            role="assistant",
            content=exc.message,
            status="failed",
            error_message=exc.message,
        )
        db.add(err_msg)
        db.commit()
        append_studio_message(
            db,
            project_id=project_id,
            role="assistant",
            content=exc.message,
            message_type="error",
            execution_status="failed",
            client_request_id=client_request_id,
        )
        raise
