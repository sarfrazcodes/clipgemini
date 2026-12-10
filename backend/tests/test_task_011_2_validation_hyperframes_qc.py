import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.exceptions import AppException, ValidationError
from app.database.session import Base, get_db
from app.main import app
from app.mcp_companion.server import ClipGeminiMCPCompanion
from app.models.editing_plan import EditingPlan
from app.models.media_asset import MediaAsset
from app.models.transcription import Transcription, TranscriptionStatus
from app.rendering.creative_pipeline import CreativeRenderPipeline
from app.rendering.hyperframes_adapter import HyperFramesCompositionAdapter
from app.rendering.qc_service import RenderQCService
from app.schemas.creative_director import (
    CREATIVE_DIRECTOR_SCHEMA_VERSION,
    CreativeDirectorGeminiOutput,
    CreativeDirectorRequest,
)
from app.schemas.editing_plan import (
    CaptionItemSpec,
    ClipTransitionSpec,
    EditingPlanDocument,
    EditingPlanSaveRequest,
    MotionSpec,
    OverlayGraphicSpec,
    SubtitleStyleSpec,
    TimelineClipSpec,
)
from app.services import editing_plan_service
from app.services.ai.creative_director import AICreativeDirector
from app.services.ai.copilot_service import _GeminiCopilotPlan, handle_copilot_chat
from app.services.ai.structured_output import (
    extract_json_payload,
    run_gemini_structured_with_recovery,
)
from app.services.stock.base import OpenverseStockProvider
from app.services.storage.factory import get_storage_provider
from app.services.storage.local import LocalStorageProvider


def _make_clip(path: Path, color: str = "navy", dur: float = 2.0, with_audio: bool = True) -> Path:
    cmd = ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=640x360:d={dur}"]
    if with_audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=520:duration={dur}", "-shortest"])
    cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30"])
    if with_audio:
        cmd.extend(["-c:a", "aac", "-ar", "48000"])
    cmd.append(str(path))
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return path


@pytest.fixture
def env_ctx(tmp_path):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    storage = LocalStorageProvider(tmp_path / "storage")

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def _build_client() -> TestClient:
        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_storage_provider] = lambda: storage
        return TestClient(app)

    yield _build_client, SessionLocal, storage, tmp_path
    app.dependency_overrides.clear()
    engine.dispose()


class _FakeGeminiClient:
    """Deterministic fake Gemini client returning scripted sequence of texts."""

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []
        self.models = self

    def generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        txt = self._responses.pop(0) if self._responses else ""
        return SimpleNamespace(text=txt)


def _valid_director_payload(asset_id: str, **overrides) -> dict:
    base = {
        "schema_version": CREATIVE_DIRECTOR_SCHEMA_VERSION,
        "plan_summary": "Dynamic creator edit with push-in and stat callout",
        "opening_strategy": "Hook with push-in and headline overlay",
        "ending_strategy": "Clean close",
        "pacing": "dynamic",
        "storytelling_notes": "Tight beats",
        "segments": [
            {
                "shot_id": "s1",
                "asset_id": asset_id,
                "candidate_id": "c1",
                "source_start_sec": 0.0,
                "source_end_sec": 1.6,
                "playback_speed": 1.0,
                "track_type": "V1",
                "creative_purpose": "hook",
                "motion_recipe": "speaker_push_in",
                "motion_effect": "push_in",
                "motion_intensity": 0.45,
                "transition_type": "cut",
                "transition_duration_seconds": 0.0,
                "rationale": "Strong opener",
            }
        ],
        "text_overlays": [
            {
                "text": "CORE INSIGHT",
                "start_time": 0.0,
                "end_time": 1.4,
                "text_role": "headline",
                "position": "top",
                "text_color": "#FFFFFF",
                "entry_animation": "pop",
            }
        ],
        "overlay_graphics": [
            {
                "recipe_id": "stat_counter",
                "title": "Faster Workflow",
                "subtitle": "Automated Editing",
                "metric_value": "3.2x",
                "start_time": 0.2,
                "end_time": 1.5,
                "position": "center",
                "asset_id": asset_id,
            }
        ],
    }
    base.update(overrides)
    return base


def test_structured_output_validation_and_recovery_cases():
    # 1. Valid output (inside Markdown fence) parses strictly with response_json_schema check
    raw_fenced = f"```json\n{json.dumps(_valid_director_payload('asset-1'))}\n```"
    client_ok = _FakeGeminiClient([raw_fenced])
    parsed, corr = run_gemini_structured_with_recovery(
        client=client_ok,  # type: ignore[arg-type]
        model_name="gemini-2.5-flash",
        contents=["test"],
        response_model=CreativeDirectorGeminiOutput,
    )
    assert len(parsed.segments) == 1
    assert parsed.overlay_graphics[0].metric_value == "3.2x"
    assert corr

    # 2. Missing required field -> fails with exact diagnostic location & correlation_id
    bad_missing = _valid_director_payload("asset-1")
    del bad_missing["plan_summary"]
    client_missing = _FakeGeminiClient([json.dumps(bad_missing), json.dumps(bad_missing)])
    with pytest.raises(AppException) as exc_missing:
        run_gemini_structured_with_recovery(
            client=client_missing,  # type: ignore[arg-type]
            model_name="gemini-2.5-flash",
            contents=["test"],
            response_model=CreativeDirectorGeminiOutput,
        )
    assert exc_missing.value.status_code == 422
    assert exc_missing.value.details is not None
    assert any(
        ve["field_location"] == "plan_summary"
        for ve in exc_missing.value.details["validation_errors"]
    )
    assert exc_missing.value.details["attempts"] == 2

    # 3. Incorrect field type
    bad_type = _valid_director_payload("asset-1", segments="invalid-string")
    client_type = _FakeGeminiClient([json.dumps(bad_type), json.dumps(bad_type)])
    with pytest.raises(AppException) as exc_type:
        run_gemini_structured_with_recovery(
            client=client_type,  # type: ignore[arg-type]
            model_name="gemini-2.5-flash",
            contents=["test"],
            response_model=CreativeDirectorGeminiOutput,
        )
    assert any(
        ve["field_location"] == "segments"
        for ve in exc_type.value.details["validation_errors"]  # type: ignore[index]
    )

    # 4. Unknown Copilot operation rejected strictly
    bad_op = {"assistant_reply": "ok", "operations": [{"op": "destroy_timeline"}]}
    client_op = _FakeGeminiClient([json.dumps(bad_op), json.dumps(bad_op)])
    with pytest.raises(AppException) as exc_op:
        run_gemini_structured_with_recovery(
            client=client_op,  # type: ignore[arg-type]
            model_name="gemini-2.5-flash",
            contents=["test"],
            response_model=_GeminiCopilotPlan,
        )
    assert exc_op.value.details is not None
    assert exc_op.value.details["recovery_exhausted"] is True

    # 5. Invalid timestamp (end <= start)
    bad_ts = _valid_director_payload("asset-1")
    bad_ts["segments"][0]["source_start_sec"] = 2.0
    bad_ts["segments"][0]["source_end_sec"] = 1.0
    client_ts = _FakeGeminiClient([json.dumps(bad_ts), json.dumps(bad_ts)])
    with pytest.raises(AppException):
        run_gemini_structured_with_recovery(
            client=client_ts,  # type: ignore[arg-type]
            model_name="gemini-2.5-flash",
            contents=["test"],
            response_model=CreativeDirectorGeminiOutput,
        )

    # 6. Missing / forbidden asset ID semantic validator
    bad_asset = json.dumps(_valid_director_payload("forbidden-ref-id"))
    client_asset = _FakeGeminiClient([bad_asset, bad_asset])
    with pytest.raises(AppException) as exc_asset:
        run_gemini_structured_with_recovery(
            client=client_asset,  # type: ignore[arg-type]
            model_name="gemini-2.5-flash",
            contents=["test"],
            response_model=CreativeDirectorGeminiOutput,
            semantic_validator=lambda out: (_ for _ in ()).throw(ValidationError("Forbidden asset_id")),
        )
    assert "Forbidden asset_id" in exc_asset.value.message

    # 7. Truncated JSON detection
    with pytest.raises(ValueError, match="Malformed or truncated JSON"):
        extract_json_payload('{"plan_summary": "cut off mid json')

    # 8. Invalid nested overlay graphic range
    bad_nested = _valid_director_payload("asset-1")
    bad_nested["overlay_graphics"][0]["start_time"] = 3.0
    bad_nested["overlay_graphics"][0]["end_time"] = 2.0
    client_nested = _FakeGeminiClient([json.dumps(bad_nested), json.dumps(bad_nested)])
    with pytest.raises(AppException):
        run_gemini_structured_with_recovery(
            client=client_nested,  # type: ignore[arg-type]
            model_name="gemini-2.5-flash",
            contents=["test"],
            response_model=CreativeDirectorGeminiOutput,
        )

    # 9. Corrected Attempt-2 recovery succeeds seamlessly
    recovered_client = _FakeGeminiClient(
        [json.dumps(bad_missing), json.dumps(_valid_director_payload("asset-1"))]
    )
    rec_out, _ = run_gemini_structured_with_recovery(
        client=recovered_client,  # type: ignore[arg-type]
        model_name="gemini-2.5-flash",
        contents=["test"],
        response_model=CreativeDirectorGeminiOutput,
    )
    assert len(recovered_client.calls) == 2
    assert rec_out.plan_summary.startswith("Dynamic creator edit")


def test_retry_failure_preserves_existing_timeline_and_copilot_caption_truth(env_ctx):
    build_client, SessionLocal, storage, tmp_path = env_ctx
    clip = _make_clip(tmp_path / "src.mp4", color="teal", dur=3.0, with_audio=True)

    with build_client() as client:
        pid = client.post("/api/v1/projects", json={"name": "Preservation Test"}).json()["id"]
        with clip.open("rb") as f:
            a1 = client.post(
                f"/api/v1/projects/{pid}/assets?asset_role=raw_footage",
                files={"file": ("src.mp4", f, "video/mp4")},
            ).json()

        with SessionLocal() as db:
            # Save initial canonical timeline plan v1
            init_doc = EditingPlanDocument(
                project_id=pid,
                plan_summary="Original baseline timeline v1",
                clips=[
                    TimelineClipSpec(
                        sequence_index=0,
                        asset_id=a1["id"],
                        original_filename="src.mp4",
                        source_start_sec=0.0,
                        source_end_sec=2.5,
                        clip_duration_seconds=2.5,
                    )
                ],
                captions=[
                    # Ensure placeholder "New caption" is filtered & NOT counted as real synced speech
                    CaptionItemSpec(
                        text="New caption",
                        start_time=0.1,
                        end_time=1.0,
                        manually_edited=True,
                    )
                ],
            )
            saved = editing_plan_service.save_manual_plan_revision(
                db, pid, EditingPlanSaveRequest(plan=init_doc, change_summary="Init v1")
            )
            assert saved.version == 1

            # 10. Creative Director failure on retry must preserve v1 timeline completely uncorrupted
            with patch(
                "app.services.ai.creative_director.AICreativeDirector._call_gemini_director",
                side_effect=AppException(
                    "AI Creative Director returned invalid structured output: 2 validation errors",
                    status_code=422,
                    error_code="invalid_director_output",
                    details={"correlation_id": "corr-fail-test", "validation_errors": [{"field_location": "segments.0.source_end_sec"}]},
                ),
            ):
                resp = client.post(
                    f"/api/v1/projects/{pid}/creative-director/plan",
                    json={"prompt": "Make viral edit", "mode": "guided"},
                )
                assert resp.status_code == 422
                err_body = resp.json()["error"]
                assert err_body["details"]["correlation_id"] == "corr-fail-test"

            active_plans = editing_plan_service.list_project_plans(db, pid)
            assert len(active_plans) == 1
            assert active_plans[0].plan_json["plan_summary"] == "Original baseline timeline v1"

            # Copilot add_captions_from_transcripts must refuse to claim success when NO transcripts exist
            class _CapCopilot:
                def propose_operations(self, **kwargs):
                    from app.schemas.copilot import CopilotOperation

                    return ("Adding captions from transcript.", [CopilotOperation(op="add_captions_from_transcripts")])

            with pytest.raises(ValidationError, match="none of the clips on the timeline have a completed speech transcription"):
                handle_copilot_chat(
                    db,
                    project_id=pid,
                    message="Add captions",
                    copilot_service=_CapCopilot(),
                )

            # Now attach real word-timed transcript & test exact speed-adjusted formula mapping
            tr = Transcription(
                asset_id=a1["id"],
                status=TranscriptionStatus.COMPLETED.value,
                detected_language="en",
                full_text="hello world AI editing works cleanly",
                words_json=[
                    {"text": "hello", "start": 0.2, "end": 0.45, "type": "word"},
                    {"text": "world", "start": 0.6, "end": 0.95, "type": "word"},
                    {"text": "AI", "start": 1.0, "end": 1.4, "type": "word"},
                    {"text": "works", "start": 1.5, "end": 1.9, "type": "word"},
                ],
            )
            db.add(tr)
            db.commit()

            # Speed-adjusted clip: source_start=0.5, playback_speed=1.25 -> word "world" at 0.6s => (0.6-0.5)/1.25 = 0.08s
            init_doc.clips[0].source_start_sec = 0.5
            init_doc.clips[0].playback_speed = 1.25
            editing_plan_service.save_manual_plan_revision(
                db, pid, EditingPlanSaveRequest(plan=init_doc, change_summary="Speed 1.25x")
            )

            chat_res = handle_copilot_chat(
                db,
                project_id=pid,
                message="Sync real speech captions",
                copilot_service=_CapCopilot(),
            )
            assert chat_res.plan is not None
            synced_caps = chat_res.plan.plan.captions
            assert len(synced_caps) >= 1
            assert all(c.text.lower() != "new caption" for c in synced_caps)
            first_word = synced_caps[0].words[0]
            assert first_word.text == "world"
            assert abs(first_word.start - 0.08) < 0.02


def test_openverse_mocked_and_hyperframes_plus_end_to_end_qc_render(env_ctx, tmp_path):
    build_client, SessionLocal, storage, _ = env_ctx

    # Verify OpenverseStockProvider with mocked httpx transport (anonymous API check without relying on flaky upstream 504)
    def _mock_openverse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "ov-99",
                        "title": "Modern Circuit Wafer",
                        "creator": "Tech Contributor",
                        "foreign_landing_url": "https://openverse.org/image/ov-99",
                        "thumbnail": "https://api.openverse.org/v1/images/ov-99/thumb/",
                        "url": "https://example.org/wafer.jpg",
                        "width": 1600,
                        "height": 900,
                        "license": "by",
                        "license_version": "4.0",
                        "license_url": "https://creativecommons.org/licenses/by/4.0/",
                        "attribution": '"Modern Circuit Wafer" by Tech Contributor (CC BY 4.0)',
                    }
                ]
            },
        )

    orig_client = httpx.Client

    def _patched_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(_mock_openverse)
        return orig_client(*args, **kwargs)

    with patch("app.services.stock.base.httpx.Client", side_effect=_patched_client):
        ov_items = OpenverseStockProvider().search(
            query="circuit chip",
            media_type="image",
            orientation="landscape",
            limit=3,
        )
        assert len(ov_items) == 1
        assert ov_items[0].provider == "openverse"
        assert "BY 4.0" in ov_items[0].license_name
        assert "Tech Contributor" in ov_items[0].attribution_requirements

    # Upload 3 real source clips + 1 separate reference reel & test full E2E render + QC frame extraction
    v1 = _make_clip(tmp_path / "v1.mp4", color="darkblue", dur=2.0, with_audio=True)
    v2 = _make_clip(tmp_path / "v2.mp4", color="darkgreen", dur=2.0, with_audio=True)
    v3 = _make_clip(tmp_path / "v3.mp4", color="darkred", dur=2.0, with_audio=True)
    vref = _make_clip(tmp_path / "ref.mp4", color="yellow", dur=2.0, with_audio=True)

    with build_client() as client:
        pid = client.post("/api/v1/projects", json={"name": "E2E Task 011.2"}).json()["id"]
        ids = []
        for idx, p in enumerate((v1, v2, v3)):
            with p.open("rb") as f:
                r = client.post(
                    f"/api/v1/projects/{pid}/assets?asset_role=source_footage",
                    files={"file": (f"clip_{idx}.mp4", f, "video/mp4")},
                )
                assert r.status_code == 201
                ids.append(r.json()["id"])

        with vref.open("rb") as f:
            ref_res = client.post(
                f"/api/v1/projects/{pid}/reference-reel",
                files={"file": ("ref.mp4", f, "video/mp4")},
            )
            assert ref_res.status_code == 201
            ref_id = ref_res.json()["reference_asset"]["id"]

        with SessionLocal() as db:
            # Build canonical editing plan across all 3 source clips using blur_bg + push_in + whip_pan + overlay_graphics + real caption
            plan = EditingPlanDocument(
                project_id=pid,
                pipeline_mode="ffmpeg",
                aspect_ratio="9:16",
                width=1080,
                height=1920,
                target_fps=30,
                clips=[
                    TimelineClipSpec(
                        sequence_index=0,
                        asset_id=ids[0],
                        original_filename="clip_0.mp4",
                        source_start_sec=0.0,
                        source_end_sec=1.5,
                        timeline_start_sec=0.0,
                        fit_mode="blur_bg",
                        motion=MotionSpec(effect="push_in", intensity=0.45),
                        transition=ClipTransitionSpec(
                            type="whip_pan", duration_seconds=0.35, enabled=True
                        ),
                    ),
                    TimelineClipSpec(
                        sequence_index=1,
                        asset_id=ids[1],
                        original_filename="clip_1.mp4",
                        source_start_sec=0.0,
                        source_end_sec=1.5,
                        timeline_start_sec=1.15,
                        motion=MotionSpec(effect="zoom_out", intensity=0.4),
                        transition=ClipTransitionSpec(
                            type="zoom_transition", duration_seconds=0.35, enabled=True
                        ),
                    ),
                    TimelineClipSpec(
                        sequence_index=2,
                        asset_id=ids[2],
                        original_filename="clip_2.mp4",
                        source_start_sec=0.0,
                        source_end_sec=1.5,
                        timeline_start_sec=2.3,
                        motion=MotionSpec(effect="ken_burns", intensity=0.35),
                        transition=ClipTransitionSpec(type="cut", duration_seconds=0.0, enabled=False),
                    ),
                ],
                overlay_graphics=[
                    OverlayGraphicSpec(
                        recipe_id="stat_counter",
                        title="Verified Speedup",
                        subtitle="AI Editing Workflow",
                        metric_value="3.2x",
                        start_time=0.2,
                        end_time=1.8,
                        position="top",
                        accent_color="#3B82F6",
                    )
                ],
                captions=[
                    CaptionItemSpec(
                        text="Three real source clips merged cleanly",
                        start_time=0.2,
                        end_time=2.5,
                        style_id="bold",
                        position="bottom",
                        font_size=50,
                    )
                ],
                subtitles=SubtitleStyleSpec(enabled=True, style_id="bold"),
            )

            assets_rows = {
                a.id: a
                for a in db.query(MediaAsset).filter(MediaAsset.project_id == pid).all()
            }
            assert ref_id in assets_rows
            asset_paths = {
                aid: storage.get_file_path(row.storage_key)
                for aid, row in assets_rows.items()
            }

            # Verify HyperFrames composition workspace generator + real CLI lint check
            hf_dir = tmp_path / "hf_proj"
            HyperFramesCompositionAdapter().write_project(
                plan=plan, asset_paths=asset_paths, output_dir=hf_dir
            )
            lint_res = HyperFramesCompositionAdapter().run_lint(hf_dir)
            assert lint_res["ok"] is True
            assert lint_res["errorCount"] == 0

            # Execute real end-to-end render via CreativeRenderPipeline + RenderQCService
            result_info = CreativeRenderPipeline().execute_render(
                job_id="e2e-job-0112",
                project_id=pid,
                plan=plan,
                assets_by_id=assets_rows,
                asset_paths=asset_paths,
                storage=storage,
                captions_enabled=True,
                run_qc=True,
            )
            assert result_info["qc_ok"] is True
            assert result_info["output_width"] == 1080
            assert result_info["output_height"] == 1920
            assert result_info["output_duration"] > 3.0

            # Extract proof frames + contact sheet via RenderQCService and inspect via MCP verify tool pattern
            final_mp4 = storage.get_file_path(result_info["output_storage_key"])
            qc_scratch = Path(
                "/home/aegis/.gemini/antigravity/brain/cc4ae407-84ac-4cde-b279-6f51101bffca/scratch/qc_verify_frames"
            )
            qc_report = RenderQCService().verify_and_extract_frames(
                video_path=final_mp4,
                expected_width=1080,
                expected_height=1920,
                work_dir=qc_scratch,
                num_frames=5,
            )
            assert qc_report.ok is True
            assert len(qc_report.extracted_frames) == 5
            assert qc_report.contact_sheet_path is not None
            assert Path(qc_report.contact_sheet_path).is_file()
            assert qc_report.has_audio is True
            assert all(b1 - b0 < 0.35 or b0 > 0.05 for b0, b1 in qc_report.black_intervals)

            # Verify MCP companion sandboxed QC & list tools
            mcp = ClipGeminiMCPCompanion(pid, session_factory=SessionLocal)
            srcs = mcp.call_tool("list_source_videos")
            assert len(srcs["assets"]) == 3
            assert all(a["id"] != ref_id for a in srcs["assets"])
