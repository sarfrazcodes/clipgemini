from pathlib import Path
import subprocess

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.api.routes.copilot import get_copilot_service
from app.core.exceptions import ValidationError
from app.database.session import Base, get_db
from app.main import create_app
import app.models  # noqa: F401
from app.models.render_job import RenderJob
from app.models.transcription import Transcription, TranscriptionStage, TranscriptionStatus
from app.schemas.copilot import CopilotOperation
from app.schemas.editing_plan import (
    CaptionItemSpec,
    CaptionWordTiming,
    EditingPlanDocument,
    TimelineClipSpec,
)
from app.services.ai.copilot_service import CopilotService
from app.services.storage.factory import get_storage_provider
from app.services.storage.local import LocalStorageProvider
from app.services.transcription.subtitle_service import SubtitleSyncService
from app.services.video.ffmpeg_analyzer import FFmpegVideoAnalyzer
from app.workers.render_worker import process_next_render_job


def _make_video(target: Path, duration: float = 3.0) -> Path:
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"color=c=teal:size=320x240:rate=24:duration={duration}",
        "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={duration}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        str(target),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    assert res.returncode == 0
    return target


def _make_image(target: Path) -> Path:
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "color=c=orange:size=320x240:duration=1",
        "-frames:v", "1", str(target),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    assert res.returncode == 0
    return target


def _make_audio(target: Path) -> Path:
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "sine=frequency=520:sample_rate=44100:duration=2.0",
        str(target),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    assert res.returncode == 0
    return target


class _MockCopilot(CopilotService):
    def __init__(self, ops: list[CopilotOperation], reply: str = "Updated timeline.") -> None:
        self.ops = ops
        self.reply = reply

    def propose_operations(self, *, message, current_plan, assets):
        return self.reply, self.ops


@pytest.fixture()
def studio_env(tmp_path: Path):
    db_file = tmp_path / "studio_test.db"
    storage_dir = tmp_path / "storage"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _rec) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    storage = LocalStorageProvider(root_dir=storage_dir)

    def build_client(copilot: CopilotService | None = None) -> TestClient:
        app = create_app()

        def override_get_db():
            db: Session = TestingSessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_storage_provider] = lambda: storage
        if copilot is not None:
            app.dependency_overrides[get_copilot_service] = lambda: copilot
        return TestClient(app)

    yield build_client, TestingSessionLocal, storage
    engine.dispose()


def test_five_caption_presets_and_karaoke_ass_generation() -> None:
    svc = SubtitleSyncService()
    for preset in ("classic", "bold", "karaoke", "minimal", "pop"):
        cap = CaptionItemSpec(
            text="mera sanam",
            start_time=0.0,
            end_time=1.5,
            style_id=preset,  # type: ignore[arg-type]
            words=[
                CaptionWordTiming(text="mera", start=0.0, end=0.7),
                CaptionWordTiming(text="sanam", start=0.7, end=1.5),
            ],
        )
        ass = svc.render_caption_items_ass([cap], play_res_x=1080, play_res_y=1920)
        assert "Dialogue: 0," in ass
        if preset == "karaoke":
            assert "\\kf" in ass


def test_studio_timeline_save_image_audio_upload_copilot_and_render(
    studio_env, tmp_path: Path
) -> None:
    build_client, SessionLocal, storage = studio_env
    vid_path = _make_video(tmp_path / "clip.mp4", duration=3.0)
    img_path = _make_image(tmp_path / "photo.png")
    aud_path = _make_audio(tmp_path / "music.wav")

    with build_client() as client:
        proj_id = client.post("/api/v1/projects", json={"name": "Studio E2E"}).json()["id"]

        # 1. Upload video, image, and audio assets
        with vid_path.open("rb") as f:
            vid = client.post(
                f"/api/v1/projects/{proj_id}/assets",
                files={"file": ("clip.mp4", f, "video/mp4")},
            )
        assert vid.status_code == 201 and vid.json()["media_type"] == "video"
        vid_id = vid.json()["id"]

        with img_path.open("rb") as f:
            img = client.post(
                f"/api/v1/projects/{proj_id}/assets",
                files={"file": ("photo.png", f, "image/png")},
            )
        assert img.status_code == 201 and img.json()["media_type"] == "image"
        img_id = img.json()["id"]

        with aud_path.open("rb") as f:
            aud = client.post(
                f"/api/v1/projects/{proj_id}/assets",
                files={"file": ("music.wav", f, "audio/wav")},
            )
        assert aud.status_code == 201 and aud.json()["media_type"] == "audio"

        # 2. Manual timeline save (video + image + manually edited karaoke caption)
        manual_plan = EditingPlanDocument(
            project_id=proj_id,
            aspect_ratio="9:16",
            width=1080,
            height=1920,
            clips=[
                TimelineClipSpec(
                    id="clip-1",
                    sequence_index=0,
                    asset_id=vid_id,
                    original_filename="clip.mp4",
                    item_type="video",
                    source_start_sec=0.0,
                    source_end_sec=2.0,
                    clip_duration_seconds=2.0,
                    timeline_start_sec=0.0,
                    playback_speed=1.0,
                    volume=0.8,
                ),
                TimelineClipSpec(
                    id="clip-2",
                    sequence_index=1,
                    asset_id=img_id,
                    original_filename="photo.png",
                    item_type="image",
                    source_start_sec=0.0,
                    source_end_sec=1.5,
                    clip_duration_seconds=1.5,
                    timeline_start_sec=2.0,
                ),
            ],
            captions=[
                CaptionItemSpec(
                    caption_id="cap-manual-1",
                    text="Manually corrected Hinglish",
                    start_time=0.2,
                    end_time=1.8,
                    style_id="karaoke",
                    manually_edited=True,
                    words=[
                        CaptionWordTiming(text="Manually", start=0.2, end=0.7),
                        CaptionWordTiming(text="corrected", start=0.7, end=1.2),
                        CaptionWordTiming(text="Hinglish", start=1.2, end=1.8),
                    ],
                )
            ],
        )
        save_resp = client.put(
            f"/api/v1/projects/{proj_id}/editing-plans/current",
            json={"plan": manual_plan.model_dump(), "base_version": None, "change_summary": "Manual edit"},
        )
        assert save_resp.status_code == 200
        v1 = save_resp.json()
        assert v1["version"] == 1
        assert v1["plan"]["estimated_duration_seconds"] == 3.5

        # Stale base_version conflict returns 409
        conflict = client.put(
            f"/api/v1/projects/{proj_id}/editing-plans/current",
            json={"plan": manual_plan.model_dump(), "base_version": 99},
        )
        assert conflict.status_code == 409

    # 3. AI Copilot modifies shared timeline & preserves manual caption
    copilot = _MockCopilot(
        ops=[
            CopilotOperation(op="trim_clip", clip_id="clip-1", source_start_sec=0.0, source_end_sec=1.5),
            CopilotOperation(op="set_caption_style", style_id="pop", position="center"),
        ],
        reply="Trimmed first clip to 1.5s and switched captions to Pop style.",
    )
    with build_client(copilot) as copilot_client:
        chat_resp = copilot_client.post(
            f"/api/v1/projects/{proj_id}/copilot",
            json={"message": "Make first clip shorter and use Pop captions"},
        )
        assert chat_resp.status_code == 200
        chat_data = chat_resp.json()
        v2_plan = chat_data["plan"]["plan"]
        assert chat_data["plan"]["version"] == 2
        assert v2_plan["estimated_duration_seconds"] == 3.0  # 1.5s video + 1.5s image
        assert v2_plan["captions"][0]["text"] == "Manually corrected Hinglish"
        assert v2_plan["captions"][0]["manually_edited"] is True
        assert v2_plan["captions"][0]["style_id"] == "pop"

        hist = copilot_client.get(f"/api/v1/projects/{proj_id}/copilot/history").json()
        assert len(hist) == 2

        # 4. Render shared v2 plan (video + image + burned-in Pop caption) via genuine FFmpeg
        rj = copilot_client.post(
            f"/api/v1/editing-plans/{chat_data['plan']['id']}/render",
            json={"captions_enabled": True},
        ).json()
        assert process_next_render_job(SessionLocal, storage) == rj["id"]
        done = copilot_client.get(f"/api/v1/render-jobs/{rj['id']}").json()
        assert done["status"] == "completed"
        assert 2.7 <= done["output_duration"] <= 3.3
        assert done["output_width"] == 1080 and done["output_height"] == 1920

    # 5. Invalid Copilot command (unknown asset_id) rejected with 422
    bad_copilot = _MockCopilot(ops=[CopilotOperation(op="add_clip", asset_id="fake-asset")])
    with build_client(bad_copilot) as bad_client:
        bad_resp = bad_client.post(
            f"/api/v1/projects/{proj_id}/copilot",
            json={"message": "Add fake clip"},
        )
        assert bad_resp.status_code == 422

    # 6. Duplicate client_request_id is idempotent (no duplicate messages/operations)
    idem_copilot = _MockCopilot(
        ops=[CopilotOperation(op="set_aspect_ratio", aspect_ratio="16:9")],
        reply="Switched to 16:9.",
    )
    with build_client(idem_copilot) as idem_client:
        r1 = idem_client.post(
            f"/api/v1/projects/{proj_id}/copilot",
            json={"message": "Switch to 16:9", "client_request_id": "req-abc-123"},
        )
        r2 = idem_client.post(
            f"/api/v1/projects/{proj_id}/copilot",
            json={"message": "Switch to 16:9", "client_request_id": "req-abc-123"},
        )
        assert r1.status_code == 200 and r2.status_code == 200
        assert r1.json()["assistant_message"]["id"] == r2.json()["assistant_message"]["id"]
        assert r2.json()["applied_operations"] == []

    # 7. Gemini response_schema accepts _GeminiCopilotPlan without exclusiveMinimum errors
    from google.genai import types
    from app.services.ai.copilot_service import _GeminiCopilotPlan
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=_GeminiCopilotPlan,
    )
    assert cfg.response_schema is not None
