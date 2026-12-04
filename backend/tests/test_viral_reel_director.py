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
from app.models.transcription import Transcription, TranscriptionStatus
from app.rendering.ffmpeg_renderer import FFmpegRenderer
from app.schemas.editing_plan import (
    AudioEnvelopeSpec,
    AudioTrackSpec,
    CaptionItemSpec,
    ClipTransitionSpec,
    EditingPlanDocument,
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
from app.services.ai.viral_reel_director import (
    ViralReelDirector,
    _GeminiViralClipDecision,
    _GeminiViralReelPlan,
)
from app.services.audio.dialogue_analysis_service import DialogueAnalysisService
from app.services.audio.music_analysis_service import MusicAnalysisService
from app.services.audio.music_structure_service import MusicStructureService
from app.services.storage.factory import get_storage_provider
from app.services.storage.local import LocalStorageProvider


def _make_buildup_drop_wav(path: Path, *, duration: float = 6.0) -> Path:
    """Quiet intro (0-2.5s), rising buildup (2.5-3.5s), high-energy 120 BPM drop (3.5-6.0s)."""
    sr = 11025
    n = int(sr * duration)
    buf = array("h", [0] * n)
    for i in range(n):
        t = i / sr
        if t < 2.2:
            amp = 800.0
        elif t < 3.5:
            amp = 800.0 + ((t - 2.2) / 1.3) * 14000.0
        else:
            phase = t % 0.5
            amp = 26000.0 * math.exp(-phase * 12.0)
        buf[i] = max(-32767, min(32767, int(amp * math.sin(2.0 * math.pi * 90.0 * t))))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(buf.tobytes())
    return path


def _make_image(path: Path, *, width: int = 360, height: int = 640, color: str = "crimson") -> Path:
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}:d=0.1", "-frames:v", "1", str(path)],
        check=True, capture_output=True,
    )
    return path


def _make_video(path: Path, *, width: int = 360, height: int = 640, duration: float = 2.0, color: str = "navy") -> Path:
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}:d={duration}:r=24",
            "-f", "lavfi", "-i", f"sine=frequency=220:duration={duration}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(path),
        ],
        check=True, capture_output=True,
    )
    return path


@pytest.fixture()
def test_env(tmp_path: Path):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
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


def test_dialogue_intelligence_music_structure_and_viral_reel_planning(test_env):
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=_GeminiViralReelPlan,
    )
    assert cfg.response_schema is not None

    SessionLocal, storage, client, _tmp = test_env
    db = SessionLocal()
    proj = Project(id=str(uuid.uuid4()), name="ViralDialogueEdit")
    db.add(proj)

    uploads = storage.root_dir / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    diag_wav = _make_buildup_drop_wav(uploads / "dialogue.wav", duration=2.2)
    music_wav = _make_buildup_drop_wav(uploads / "soundtrack.wav", duration=6.0)
    vid_path = _make_video(uploads / "clip.mp4", duration=2.5)
    img_path = _make_image(uploads / "char.png")

    diag = MediaAsset(
        id=str(uuid.uuid4()), project_id=proj.id, original_filename="dialogue.wav",
        storage_key="uploads/dialogue.wav", content_type="audio/wav",
        file_size_bytes=diag_wav.stat().st_size, duration_seconds=2.2, asset_role="dialogue",
    )
    bgm = MediaAsset(
        id=str(uuid.uuid4()), project_id=proj.id, original_filename="soundtrack.wav",
        storage_key="uploads/soundtrack.wav", content_type="audio/wav",
        file_size_bytes=music_wav.stat().st_size, duration_seconds=6.0, asset_role="soundtrack",
    )
    vid = MediaAsset(
        id=str(uuid.uuid4()), project_id=proj.id, original_filename="clip.mp4",
        storage_key="uploads/clip.mp4", content_type="video/mp4",
        file_size_bytes=vid_path.stat().st_size, duration_seconds=2.5, width=360, height=640, asset_role="raw_footage",
    )
    img = MediaAsset(
        id=str(uuid.uuid4()), project_id=proj.id, original_filename="char.png",
        storage_key="uploads/char.png", content_type="image/png",
        file_size_bytes=img_path.stat().st_size, width=360, height=640, asset_role="character_image",
    )
    db.add_all([diag, bgm, vid, img])
    db.add(
        Transcription(
            id=str(uuid.uuid4()), asset_id=diag.id,
            status=TranscriptionStatus.COMPLETED.value, detected_language="hi",
            full_text="मेरा सनम आ रहा है", romanized_text="mera sanam aa raha hai",
            words_json=[
                {"text": "मेरा", "start": 0.1, "end": 0.45},
                {"text": "सनम", "start": 0.5, "end": 0.9},
                {"text": "आ", "start": 0.95, "end": 1.15},
                {"text": "रहा", "start": 1.2, "end": 1.55},
                {"text": "है", "start": 1.6, "end": 1.9},
            ],
            romanized_words_json=[
                {"text": "mera", "start": 0.1, "end": 0.45},
                {"text": "sanam", "start": 0.5, "end": 0.9},
                {"text": "aa", "start": 0.95, "end": 1.15},
                {"text": "raha", "start": 1.2, "end": 1.55},
                {"text": "hai", "start": 1.6, "end": 1.9},
            ],
        )
    )
    db.commit()

    # 1. DialogueAnalysisService reuses cached Hindi + Romanized transcript
    diag_res = DialogueAnalysisService().analyze_asset_dialogue(db, diag)
    assert diag_res.has_dialogue is True
    assert diag_res.dialogue_end_sec == 1.9
    assert diag_res.phrases[0].romanized_text == "mera sanam aa raha hai"

    # 2. MusicStructureService detects drop candidate after buildup
    ma = MusicAnalysisService().analyze_asset(db, bgm, storage)
    struct = MusicStructureService().analyze_structure(ma)
    assert struct.best_drop_sec is not None
    assert struct.best_drop_sec >= 2.0

    # 3. ViralReelDirector endpoint builds dialogue-first + flash_white + Roman Hindi captions + envelope
    img_batch = _GeminiBrandBatchResponse(
        assets=[_GeminiAssetInsight(asset_id=img.id, summary="Character portrait", recommended_motion="zoom_punch")]
    )
    viral_mock = _GeminiViralReelPlan(
        narrative_structure="dialogue_first",
        plan_summary="Dialogue-led edit with beat drop flash montage",
        storytelling_approach="Quiet music under dialogue, then drop montage",
        music_intro_volume=0.08,
        clips=[
            _GeminiViralClipDecision(
                asset_id=vid.id, source_start_sec=0.0, source_end_sec=2.0,
                motion_effect="zoom_in", transition_type="flash_white", transition_duration_seconds=0.18,
            ),
            _GeminiViralClipDecision(
                asset_id=img.id, source_start_sec=0.0, source_end_sec=2.0,
                motion_effect="zoom_punch", transition_type="cut", transition_duration_seconds=0.0,
            ),
        ],
    )
    with patch.object(BrandAssetAnalyzer, "_call_gemini_batch", return_value=img_batch), \
         patch.object(ViralReelDirector, "_call_gemini_viral_director", return_value=viral_mock):
        resp = client.post(
            f"/api/v1/projects/{proj.id}/viral-reel",
            json={
                "prompt": "Start with dialogue, keep music low, drop into flash montage",
                "aspect_ratio": "9:16",
                "target_duration_seconds": 15.0,
                "dialogue_asset_id": diag.id,
                "soundtrack_asset_id": bgm.id,
                "caption_style": "bold",
                "caption_script": "roman",
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    plan_json = body["plan"]["plan"]
    assert body["narrative_structure"] == "dialogue_first"
    assert plan_json["audio_envelope"]["enabled"] is True
    assert plan_json["audio_envelope"]["music_intro_volume"] == 0.08
    assert plan_json["clips"][0]["transition"]["type"] == "flash_white"
    assert plan_json["captions"][0]["text"] == "mera sanam aa raha hai"
    db.close()


@pytest.mark.parametrize("flash_type", ["flash_white", "flash_black"])
def test_ffmpeg_dialogue_first_flash_envelope_and_roman_captions_render(tmp_path: Path, flash_type: str):
    vid = _make_video(tmp_path / "v.mp4", duration=2.0, color="navy")
    img = _make_image(tmp_path / "i.png", color="crimson")
    diag = _make_buildup_drop_wav(tmp_path / "diag.wav", duration=2.0)
    bgm = _make_buildup_drop_wav(tmp_path / "bgm.wav", duration=5.0)

    plan = EditingPlanDocument(
        project_id="p_viral",
        aspect_ratio="9:16",
        width=360,
        height=640,
        target_fps=24,
        estimated_duration_seconds=3.42,
        clips=[
            TimelineClipSpec(
                id="c1", sequence_index=0, asset_id="vid", item_type="video",
                source_start_sec=0.0, source_end_sec=1.8, clip_duration_seconds=1.8,
                timeline_start_sec=0.0,
                transition=ClipTransitionSpec(type=flash_type, duration_seconds=0.18, enabled=True),
            ),
            TimelineClipSpec(
                id="c2", sequence_index=1, asset_id="img", item_type="image",
                source_start_sec=0.0, source_end_sec=1.8, clip_duration_seconds=1.8,
                timeline_start_sec=1.62,
                motion=MotionSpec(effect="ken_burns", intensity=0.5),
            ),
        ],
        voiceover=VoiceoverTrackSpec(asset_id="diag", volume=1.0, duck_music_under_voiceover=True),
        background_music=AudioTrackSpec(asset_id="bgm", volume=0.65, fade_in_seconds=0.2, fade_out_seconds=0.3),
        audio_envelope=AudioEnvelopeSpec(
            enabled=True, dialogue_end_sec=1.5, music_intro_volume=0.08,
            buildup_start_sec=1.5, drop_sec=2.2, music_target_volume=0.7,
        ),
        captions=[
            CaptionItemSpec(
                caption_id="c_rom", text="mera sanam aa raha hai",
                start_time=0.1, end_time=1.6, style_id="bold", position="bottom",
            )
        ],
        subtitles=SubtitleStyleSpec(enabled=True, style_id="bold", caption_script="roman"),
    )

    storage = LocalStorageProvider(tmp_path / "storage")
    res = FFmpegRenderer().render_job(
        job_id=f"viral_{flash_type}",
        project_id="p_viral",
        plan=plan,
        asset_paths={"vid": vid, "img": img, "diag": diag, "bgm": bgm},
        storage=storage,
        captions_enabled=True,
    )
    exported = storage.get_file_path(res["output_storage_key"])
    assert exported.is_file()
    assert res["output_width"] == 360
    assert res["output_height"] == 640
    assert abs(res["output_duration"] - 3.42) <= 0.35
    assert not (storage.root_dir / "temp" / "renders" / f"viral_{flash_type}").exists()
