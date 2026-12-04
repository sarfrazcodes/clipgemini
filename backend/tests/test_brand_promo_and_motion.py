from array import array
import math
from pathlib import Path
import subprocess
from unittest.mock import patch
import uuid
import wave

from fastapi.testclient import TestClient
from google.genai import types
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.session import Base, get_db
from app.main import app
from app.models.media_asset import MediaAsset
from app.models.project import Project
from app.rendering.ffmpeg_renderer import FFmpegRenderer
from app.schemas.editing_plan import (
    AudioTrackSpec,
    CaptionItemSpec,
    ClipTransitionSpec,
    EditingPlanDocument,
    LogoOverlaySpec,
    MotionSpec,
    SubtitleStyleSpec,
    TimelineClipSpec,
    VoiceoverTrackSpec,
)
from app.services.ai.brand_asset_analyzer import (
    BrandAssetAnalyzer,
    _GeminiAssetInsight,
    _GeminiBrandBatchResponse,
)
from app.services.ai.brand_promo_director import (
    BrandPromoDirector,
    _GeminiBrandPromoStoryboard,
    _GeminiPromoScene,
)
from app.services.storage.factory import get_storage_provider
from app.services.storage.local import LocalStorageProvider


def _make_image(path: Path, *, width: int = 640, height: int = 360, color: str = "navy") -> Path:
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}:d=0.1",
            "-frames:v", "1",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path


def _make_video(path: Path, *, width: int = 640, height: int = 360, duration: float = 2.0, color: str = "teal") -> Path:
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}:d={duration}:r=24",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path


def _make_wav(path: Path, *, duration: float = 4.0, freq: float = 330.0) -> Path:
    sr = 11025
    n = int(sr * duration)
    buf = array("h", [int(14000 * math.sin(2 * math.pi * freq * (i / sr))) for i in range(n)])
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(buf.tobytes())
    return path


@pytest.fixture()
def test_env(tmp_path: Path):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    storage = LocalStorageProvider(tmp_path / "storage")

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_storage_provider] = lambda: storage
    try:
        yield TestingSessionLocal, storage, TestClient(app), tmp_path
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_brand_promo_schemas_caching_and_storyboard_workflow(test_env):
    # Verify Gemini schemas validate cleanly
    cfg_batch = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=_GeminiBrandBatchResponse,
    )
    cfg_story = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=_GeminiBrandPromoStoryboard,
    )
    assert cfg_batch.response_schema is not None
    assert cfg_story.response_schema is not None

    SessionLocal, storage, client, _tmp = test_env
    db = SessionLocal()
    proj = Project(id=str(uuid.uuid4()), name="ClipGemini Promo")
    db.add(proj)

    uploads = storage.root_dir / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    logo_path = _make_image(uploads / "logo.png", width=200, height=200, color="blue")
    shot_path = _make_image(uploads / "dashboard.png", width=1280, height=720, color="black")
    prod_path = _make_image(uploads / "product.png", width=800, height=800, color="purple")
    vo_path = _make_wav(uploads / "vo.wav", duration=5.0, freq=280.0)
    bgm_path = _make_wav(uploads / "bgm.wav", duration=6.0, freq=140.0)

    logo = MediaAsset(
        id=str(uuid.uuid4()), project_id=proj.id, original_filename="logo.png",
        storage_key="uploads/logo.png", content_type="image/png",
        file_size_bytes=logo_path.stat().st_size, width=200, height=200, asset_role="brand_logo",
    )
    shot = MediaAsset(
        id=str(uuid.uuid4()), project_id=proj.id, original_filename="dashboard.png",
        storage_key="uploads/dashboard.png", content_type="image/png",
        file_size_bytes=shot_path.stat().st_size, width=1280, height=720, asset_role="website_screenshot",
    )
    prod = MediaAsset(
        id=str(uuid.uuid4()), project_id=proj.id, original_filename="product.png",
        storage_key="uploads/product.png", content_type="image/png",
        file_size_bytes=prod_path.stat().st_size, width=800, height=800, asset_role="product_image",
    )
    vo = MediaAsset(
        id=str(uuid.uuid4()), project_id=proj.id, original_filename="vo.wav",
        storage_key="uploads/vo.wav", content_type="audio/wav",
        file_size_bytes=vo_path.stat().st_size, duration_seconds=5.0, asset_role="narration",
    )
    bgm = MediaAsset(
        id=str(uuid.uuid4()), project_id=proj.id, original_filename="bgm.wav",
        storage_key="uploads/bgm.wav", content_type="audio/wav",
        file_size_bytes=bgm_path.stat().st_size, duration_seconds=6.0, asset_role="soundtrack",
    )
    db.add_all([logo, shot, prod, vo, bgm])
    db.commit()

    batch_mock = _GeminiBrandBatchResponse(
        brand_visual_language="Dark navy & electric blue",
        assets=[
            _GeminiAssetInsight(asset_id=logo.id, summary="Brand logo", is_screenshot=False, recommended_motion="logo_reveal"),
            _GeminiAssetInsight(asset_id=shot.id, summary="Dashboard UI", is_screenshot=True, recommended_motion="screenshot_feature_zoom"),
            _GeminiAssetInsight(asset_id=prod.id, summary="Product visual", is_screenshot=False, recommended_motion="zoom_in"),
        ],
    )
    story_mock = _GeminiBrandPromoStoryboard(
        plan_summary="Product launch promo",
        storytelling_approach="Problem -> Dashboard UI -> CTA",
        scenes=[
            _GeminiPromoScene(
                scene_id="scene_1", purpose="Product intro", duration_seconds=2.5,
                asset_id=prod.id, on_screen_text="Meet ClipGemini", text_role="headline",
                motion_effect="zoom_in", transition_type="cross_dissolve", transition_duration_seconds=0.4,
            ),
            _GeminiPromoScene(
                scene_id="scene_2", purpose="Dashboard showcase", duration_seconds=3.0,
                asset_id=shot.id, on_screen_text="Edit in One Studio", text_role="feature_title",
                motion_effect="screenshot_feature_zoom", focus_x=0.6, focus_y=0.4,
                transition_type="cut", transition_duration_seconds=0.0,
            ),
        ],
    )

    with patch.object(BrandAssetAnalyzer, "_call_gemini_batch", return_value=batch_mock) as m_batch, \
         patch.object(BrandPromoDirector, "_call_gemini_storyboard", return_value=story_mock):
        resp = client.post(
            f"/api/v1/projects/{proj.id}/brand-promo",
            json={
                "prompt": "Create a product launch promo",
                "aspect_ratio": "16:9",
                "target_duration_seconds": 15.0,
                "editing_style": "product_launch",
                "typography_preset": "premium_tech",
                "voiceover_asset_id": vo.id,
                "soundtrack_asset_id": bgm.id,
                "logo_asset_id": logo.id,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["storyboard_scene_count"] == 2
        assert body["selected_asset_count"] == 2
        assert body["plan"]["plan"]["logo_overlay"]["asset_id"] == logo.id
        assert body["plan"]["plan"]["voiceover"]["asset_id"] == vo.id
        assert body["plan"]["plan"]["clips"][1]["is_screenshot"] is True

        # Second call reuses cached BrandAssetAnalysis (batch analyzer not called again)
        resp2 = client.post(
            f"/api/v1/projects/{proj.id}/brand-promo",
            json={"prompt": "Create v2 promo", "aspect_ratio": "16:9", "target_duration_seconds": 15.0},
        )
        assert resp2.status_code == 200
        assert resp2.json()["plan"]["version"] == 2
        assert m_batch.call_count == 1
    db.close()


@pytest.mark.parametrize("motion_effect", ["zoom_in", "pan_left", "screenshot_feature_zoom"])
def test_ffmpeg_motion_screenshot_logo_voiceover_and_music_render(tmp_path: Path, motion_effect: str):
    img = _make_image(tmp_path / "shot.png", width=640, height=360, color="navy")
    vid = _make_video(tmp_path / "demo.mp4", width=640, height=360, duration=2.0, color="teal")
    logo = _make_image(tmp_path / "logo.png", width=128, height=128, color="white")
    vo = _make_wav(tmp_path / "vo.wav", duration=4.0, freq=300.0)
    bgm = _make_wav(tmp_path / "bgm.wav", duration=5.0, freq=120.0)

    plan = EditingPlanDocument(
        project_id="p_promo",
        aspect_ratio="16:9",
        width=640,
        height=360,
        target_fps=24,
        estimated_duration_seconds=3.2,
        clips=[
            TimelineClipSpec(
                id="c1", sequence_index=0, asset_id="img", item_type="image",
                source_start_sec=0.0, source_end_sec=1.8, clip_duration_seconds=1.8,
                timeline_start_sec=0.0,
                is_screenshot=(motion_effect == "screenshot_feature_zoom"),
                fit_mode="contain" if motion_effect == "screenshot_feature_zoom" else "cover",
                motion=MotionSpec(effect=motion_effect, intensity=0.5, focus_x=0.6, focus_y=0.4),
                transition=ClipTransitionSpec(type="cross_dissolve", duration_seconds=0.4, enabled=True),
            ),
            TimelineClipSpec(
                id="c2", sequence_index=1, asset_id="vid", item_type="video",
                source_start_sec=0.0, source_end_sec=1.8, clip_duration_seconds=1.8,
                timeline_start_sec=1.4,
            ),
        ],
        logo_overlay=LogoOverlaySpec(asset_id="logo", position="top_right", scale_ratio=0.14, opacity=0.9),
        voiceover=VoiceoverTrackSpec(asset_id="vo", volume=1.0, duck_music_under_voiceover=True),
        background_music=AudioTrackSpec(asset_id="bgm", volume=0.3, fade_in_seconds=0.2, fade_out_seconds=0.2),
        captions=[
            CaptionItemSpec(
                caption_id="t1", text="Launch Smarter", start_time=0.2, end_time=1.5,
                style_id="bold", position="top", position_x=50.0, position_y=18.0,
            )
        ],
        subtitles=SubtitleStyleSpec(enabled=True, style_id="bold", typography_preset="premium_tech"),
    )

    storage = LocalStorageProvider(tmp_path / "storage")
    res = FFmpegRenderer().render_job(
        job_id=f"promo_{motion_effect}",
        project_id="p_promo",
        plan=plan,
        asset_paths={"img": img, "vid": vid, "logo": logo, "vo": vo, "bgm": bgm},
        storage=storage,
        captions_enabled=True,
    )
    exported = storage.get_file_path(res["output_storage_key"])
    assert exported.is_file()
    assert res["output_width"] == 640
    assert res["output_height"] == 360
    assert abs(res["output_duration"] - 3.2) <= 0.35
    assert not (storage.root_dir / "temp" / "renders" / f"promo_{motion_effect}").exists()
