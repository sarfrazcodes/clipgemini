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

from app.core.exceptions import ValidationError
from app.database.session import Base, get_db
from app.main import app
from app.models.media_asset import MediaAsset
from app.models.project import Project
from app.models.video_analysis import AnalysisStatus, VideoAnalysis
from app.rendering.ffmpeg_renderer import FFmpegRenderer
from app.rendering.validator import RenderValidator
from app.schemas.auto_edit import AutoEditRequest
from app.schemas.editing_plan import (
    AudioTrackSpec,
    CaptionItemSpec,
    ClipTransitionSpec,
    EditingPlanDocument,
    SfxEventSpec,
    SubtitleStyleSpec,
    TimelineClipSpec,
)
from app.services.ai.auto_edit_director import (
    AutoEditDirector,
    _GeminiAutoEditDecision,
    _GeminiAutoEditPlan,
)
from app.services.audio.music_analysis_service import MusicAnalysisService
from app.services.storage.factory import get_storage_provider
from app.services.storage.local import LocalStorageProvider


def _make_synthetic_beat_wav(path: Path, *, bpm: float = 120.0, duration: float = 6.0) -> Path:
    """Generate a deterministic 120 BPM kick-pulse WAV fixture (mono 11025 Hz)."""
    sr = 11025
    n_samples = int(sr * duration)
    period = 60.0 / bpm
    buf = array("h", [0] * n_samples)
    for i in range(n_samples):
        t = i / sr
        phase = t % period
        if phase < 0.08:
            env = math.exp(-phase * 45.0)
            val = int(26000 * env * math.sin(2.0 * math.pi * 80.0 * phase))
            buf[i] = max(-32767, min(32767, val))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(buf.tobytes())
    return path


def _make_irregular_wav(path: Path, *, duration: float = 4.0) -> Path:
    """Generate a flat quiet hum without rhythmic beats."""
    sr = 11025
    n_samples = int(sr * duration)
    buf = array("h", [int(400 * math.sin(2.0 * math.pi * 220.0 * (i / sr))) for i in range(n_samples)])
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(buf.tobytes())
    return path


def _make_test_video(path: Path, *, width: int = 320, height: int = 240, duration: float = 2.5, color: str = "blue") -> Path:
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


def _make_test_image(path: Path, *, width: int = 320, height: int = 240) -> Path:
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"color=c=green:s={width}x{height}:d=0.1",
            "-frames:v", "1",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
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


def test_music_analysis_regular_irregular_caching_and_corrupt(test_env):
    SessionLocal, storage, _client, tmp_path = test_env
    db = SessionLocal()
    proj = Project(id=str(uuid.uuid4()), name="MusicTest")
    db.add(proj)
    db.commit()

    # 1. Regular 120 BPM beat fixture
    wav_120 = storage.root_dir / "uploads" / "beat120.wav"
    wav_120.parent.mkdir(parents=True, exist_ok=True)
    _make_synthetic_beat_wav(wav_120, bpm=120.0, duration=6.0)
    asset_120 = MediaAsset(
        id=str(uuid.uuid4()),
        project_id=proj.id,
        original_filename="beat120.wav",
        storage_key="uploads/beat120.wav",
        content_type="audio/wav",
        file_size_bytes=wav_120.stat().st_size,
        duration_seconds=6.0,
    )
    db.add(asset_120)
    db.commit()

    svc = MusicAnalysisService()
    res1 = svc.analyze_asset(db, asset_120, storage)
    assert res1.estimated_bpm is not None
    assert 112.0 <= res1.estimated_bpm <= 128.0
    assert res1.is_reliable is True
    assert len(res1.beat_timestamps) >= 6
    assert all(0.0 <= b <= res1.duration for b in res1.beat_timestamps)

    # 2. Fingerprint caching returns same record
    res2 = svc.analyze_asset(db, asset_120, storage)
    assert res2.id == res1.id

    # 3. Irregular/flat audio -> low confidence
    wav_flat = storage.root_dir / "uploads" / "flat.wav"
    _make_irregular_wav(wav_flat, duration=4.0)
    asset_flat = MediaAsset(
        id=str(uuid.uuid4()),
        project_id=proj.id,
        original_filename="flat.wav",
        storage_key="uploads/flat.wav",
        content_type="audio/wav",
        file_size_bytes=wav_flat.stat().st_size,
        duration_seconds=4.0,
    )
    db.add(asset_flat)
    db.commit()
    res_flat = svc.analyze_asset(db, asset_flat, storage)
    assert res_flat.is_reliable is False
    assert res_flat.confidence < 0.45

    # 4. Corrupt soundtrack raises ValidationError
    corrupt_path = storage.root_dir / "uploads" / "corrupt.mp3"
    corrupt_path.write_bytes(b"not-a-valid-audio-file")
    asset_corrupt = MediaAsset(
        id=str(uuid.uuid4()),
        project_id=proj.id,
        original_filename="corrupt.mp3",
        storage_key="uploads/corrupt.mp3",
        content_type="audio/mpeg",
        file_size_bytes=22,
    )
    db.add(asset_corrupt)
    db.commit()
    with pytest.raises(ValidationError):
        svc.analyze_asset(db, asset_corrupt, storage)
    db.close()


def test_auto_edit_director_gemini_schema_and_beat_sync(test_env):
    # Ensure Gemini REST API schema accepts _GeminiAutoEditPlan without extra/exclusiveMinimum errors
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=_GeminiAutoEditPlan,
    )
    assert cfg.response_schema is not None

    SessionLocal, storage, client, _tmp = test_env
    db = SessionLocal()
    proj = Project(id=str(uuid.uuid4()), name="AutoEditProj")
    db.add(proj)

    v1 = storage.root_dir / "uploads" / "v1.mp4"
    v1.parent.mkdir(parents=True, exist_ok=True)
    _make_test_video(v1, duration=3.0, color="red")
    a1 = MediaAsset(
        id=str(uuid.uuid4()),
        project_id=proj.id,
        original_filename="v1.mp4",
        storage_key="uploads/v1.mp4",
        content_type="video/mp4",
        file_size_bytes=v1.stat().st_size,
        duration_seconds=3.0,
        width=320,
        height=240,
        audio_codec="aac",
    )
    db.add(a1)
    db.add(
        VideoAnalysis(
            id=str(uuid.uuid4()),
            asset_id=a1.id,
            status=AnalysisStatus.COMPLETED.value,
            analysis_json={
                "summary": "Red action clip",
                "interesting_moments": [
                    {"start_time": 0.0, "end_time": 2.6, "description": "Opening", "visual_importance_score": 0.9}
                ],
                "scenes": [],
            },
        )
    )

    music_wav = storage.root_dir / "uploads" / "music.wav"
    _make_synthetic_beat_wav(music_wav, bpm=120.0, duration=6.0)
    m_asset = MediaAsset(
        id=str(uuid.uuid4()),
        project_id=proj.id,
        original_filename="music.wav",
        storage_key="uploads/music.wav",
        content_type="audio/wav",
        file_size_bytes=music_wav.stat().st_size,
        duration_seconds=6.0,
    )
    db.add(m_asset)
    db.commit()

    mocked_director_output = _GeminiAutoEditPlan(
        plan_summary="Beat-synced red reel",
        storytelling_approach="Energetic opening",
        decisions=[
            _GeminiAutoEditDecision(
                candidate_id="cand_0_m0",
                source_start_sec=0.0,
                source_end_sec=2.5,
                transition_type="cross_dissolve",
                transition_duration_seconds=0.4,
                selection_reason="Strong hook",
            )
        ],
    )

    with patch.object(
        AutoEditDirector, "_call_gemini_director", return_value=mocked_director_output
    ):
        resp = client.post(
            f"/api/v1/projects/{proj.id}/auto-edit",
            json={
                "prompt": "Make an energetic beat-synced reel",
                "video_asset_ids": [a1.id],
                "soundtrack_asset_id": m_asset.id,
                "target_duration_seconds": 15.0,
                "aspect_ratio": "9:16",
                "editing_style": "viral",
                "transition_intensity": "balanced",
                "beat_sync_enabled": True,
                "caption_style": "off",
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["plan"]["plan"]["background_music"]["asset_id"] == m_asset.id
    assert body["plan"]["plan"]["beat_sync"]["is_reliable"] is True
    assert len(body["notices"]) >= 1  # insufficient footage notice (2.5s vs 15s)

    # Reject unknown candidate_id
    bad_output = _GeminiAutoEditPlan(
        plan_summary="Invalid",
        storytelling_approach="Bad",
        decisions=[
            _GeminiAutoEditDecision(
                candidate_id="cand_nonexistent",
                source_start_sec=0.0,
                source_end_sec=2.0,
            )
        ],
    )
    with patch.object(AutoEditDirector, "_call_gemini_director", return_value=bad_output):
        bad_resp = client.post(
            f"/api/v1/projects/{proj.id}/auto-edit",
            json={
                "prompt": "Invalid candidate test",
                "video_asset_ids": [a1.id],
                "target_duration_seconds": 15.0,
            },
        )
    assert bad_resp.status_code == 422
    db.close()


@pytest.mark.parametrize("trans_type", ["cut", "cross_dissolve", "fade_through_black", "wipe_left", "slide_left"])
def test_ffmpeg_transitions_mixed_resolutions_images_music_and_captions(tmp_path: Path, trans_type: str):
    v1 = _make_test_video(tmp_path / "v1.mp4", width=320, height=240, duration=2.2, color="red")
    v2 = _make_test_video(tmp_path / "v2.mp4", width=480, height=360, duration=2.2, color="blue")
    img = _make_test_image(tmp_path / "img.png", width=400, height=300)
    bgm = _make_synthetic_beat_wav(tmp_path / "bgm.wav", bpm=120.0, duration=8.0)

    trans_dur = 0.4 if trans_type != "cut" else 0.0
    plan = EditingPlanDocument(
        project_id="p1",
        aspect_ratio="16:9",
        width=640,
        height=360,
        target_fps=24,
        estimated_duration_seconds=5.4 if trans_type == "cut" else 4.6,
        clips=[
            TimelineClipSpec(
                id="c1",
                sequence_index=0,
                asset_id="v1",
                item_type="video",
                source_start_sec=0.0,
                source_end_sec=1.8,
                clip_duration_seconds=1.8,
                timeline_start_sec=0.0,
                transition=ClipTransitionSpec(
                    type=trans_type, duration_seconds=trans_dur, enabled=trans_type != "cut"
                ),
            ),
            TimelineClipSpec(
                id="c2",
                sequence_index=1,
                asset_id="v2",
                item_type="video",
                source_start_sec=0.0,
                source_end_sec=1.8,
                clip_duration_seconds=1.8,
                timeline_start_sec=1.8 - trans_dur,
                transition=ClipTransitionSpec(
                    type=trans_type, duration_seconds=trans_dur, enabled=trans_type != "cut"
                ),
            ),
            TimelineClipSpec(
                id="c3",
                sequence_index=2,
                asset_id="img",
                item_type="image",
                source_start_sec=0.0,
                source_end_sec=1.8,
                clip_duration_seconds=1.8,
                timeline_start_sec=3.6 - 2 * trans_dur,
                transition=ClipTransitionSpec(type="cut", duration_seconds=0.0, enabled=False),
            ),
        ],
        background_music=AudioTrackSpec(
            asset_id="bgm",
            volume=0.35,
            original_audio_volume=0.8,
            mute_original_audio=False,
            preserve_speech=True,
            duck_under_speech=True,
            fade_in_seconds=0.3,
            fade_out_seconds=0.3,
        ),
        sfx_events=[
            SfxEventSpec(time_sec=0.0, sfx_type="bass_drop", duration_sec=0.45, volume=0.4),
            SfxEventSpec(time_sec=1.4, sfx_type="whoosh", duration_sec=0.4, volume=0.35),
        ],
        captions=[
            CaptionItemSpec(
                caption_id="cap1",
                text="Auto Edit Test",
                start_time=0.2,
                end_time=1.5,
                style_id="bold",
                position="bottom",
                position_x=50.0,
                position_y=85.0,
            )
        ],
        subtitles=SubtitleStyleSpec(enabled=True, style_id="bold"),
    )

    out_mp4 = tmp_path / f"out_{trans_type}.mp4"
    renderer = FFmpegRenderer()
    storage = LocalStorageProvider(tmp_path / "storage")
    result = renderer.render_job(
        job_id=f"job_{trans_type}",
        project_id="p1",
        plan=plan,
        asset_paths={"v1": v1, "v2": v2, "img": img, "bgm": bgm},
        storage=storage,
        captions_enabled=True,
        subtitle_style=None,
    )
    exported = storage.get_file_path(result["output_storage_key"])
    assert exported.is_file()
    assert result["output_width"] == 640
    assert result["output_height"] == 360
    expected_dur = 5.4 - 2 * trans_dur
    assert abs(result["output_duration"] - expected_dur) <= 0.35

    # Verify temporary render directory was cleaned up
    assert not (storage.root_dir / "temp" / "renders" / f"job_{trans_type}").exists()


def test_validator_rejects_unsupported_transition(tmp_path: Path):
    v1 = _make_test_video(tmp_path / "v1.mp4", duration=2.0)
    asset = MediaAsset(
        id="v1",
        project_id="p1",
        original_filename="v1.mp4",
        storage_key="v1.mp4",
        content_type="video/mp4",
        file_size_bytes=v1.stat().st_size,
        duration_seconds=2.0,
    )
    clip = TimelineClipSpec.model_construct(
        id="c1",
        sequence_index=0,
        asset_id="v1",
        item_type="video",
        track_type="V1",
        source_start_sec=0.0,
        source_end_sec=1.5,
        clip_duration_seconds=1.5,
        timeline_start_sec=0.0,
        playback_speed=1.0,
        transition_after="cut",
        transition_in="none",
        transition=ClipTransitionSpec.model_construct(
            type="invalid_3d_spin", duration_seconds=0.5, transition_alignment="center", enabled=True
        ),
        volume=1.0,
        muted=False,
        enabled=True,
        fit_mode="cover",
    )
    plan = EditingPlanDocument.model_construct(
        project_id="p1",
        aspect_ratio="9:16",
        width=1080,
        height=1920,
        target_fps=30,
        clips=[clip],
        background_music=None,
    )
    with pytest.raises(ValidationError):
        RenderValidator().validate(
            plan=plan,
            project_id="p1",
            assets_by_id={"v1": asset},
            asset_paths={"v1": v1},
            storage_root=tmp_path,
        )
