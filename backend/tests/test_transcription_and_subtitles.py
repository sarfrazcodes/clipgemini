from pathlib import Path
import subprocess

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.database.session import Base, get_db
from app.main import create_app
import app.models  # noqa: F401
from app.models.editing_plan import EditingPlan, PlanGenerationStage, PlanGenerationStatus
from app.models.render_job import RenderJob
from app.models.transcription import Transcription, TranscriptionStatus
from app.schemas.editing_plan import OUTPUT_PROFILES, EditingPlanDocument, TimelineClipSpec
from app.schemas.transcription import TranscriptWord
from app.services.storage.factory import get_storage_provider
from app.services.storage.local import LocalStorageProvider
from app.services.transcription.elevenlabs_scribe import ElevenLabsScribeProvider
from app.services.transcription.subtitle_service import (
    SubtitleStyleConfig,
    SubtitleSyncService,
)
from app.services.video.audio_extractor import AudioExtractionService
from app.services.video.ffmpeg_analyzer import FFmpegVideoAnalyzer
from app.workers.render_worker import process_next_render_job
from app.workers.transcription_worker import process_next_transcription_job


def _make_clip(target: Path, *, duration: float = 3.0, with_audio: bool = True) -> Path:
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=navy:size=320x240:rate=24:duration={duration}",
    ]
    if with_audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={duration}"])
    cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p"])
    if with_audio:
        cmd.extend(["-c:a", "aac", "-shortest"])
    cmd.append(str(target))
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    assert res.returncode == 0
    return target


class _MockScribeProvider(ElevenLabsScribeProvider):
    def __init__(self, payload: dict | None = None, error: AppException | None = None) -> None:
        self.payload = payload
        self.error = error
        self.calls = 0

    def transcribe_audio(self, **kwargs):
        self.calls += 1
        if self.error is not None:
            raise self.error
        assert self.payload is not None
        return self._parse_scribe_payload(
            payload=self.payload,
            model_id="scribe_v3",
            asset_duration_sec=kwargs.get("asset_duration_sec"),
        )


@pytest.fixture()
def trans_env(tmp_path: Path):
    db_file = tmp_path / "trans_test.db"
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

    def build_client() -> TestClient:
        app = create_app()

        def override_get_db():
            db: Session = TestingSessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_storage_provider] = lambda: storage
        return TestClient(app)

    yield build_client, TestingSessionLocal, storage, storage_dir
    engine.dispose()


def test_audio_detection_extraction_and_cleanup(tmp_path: Path) -> None:
    analyzer = FFmpegVideoAnalyzer()
    extractor = AudioExtractionService()
    storage = LocalStorageProvider(tmp_path / "storage")

    with_audio = _make_clip(tmp_path / "with_audio.mp4", with_audio=True)
    no_audio = _make_clip(tmp_path / "no_audio.mp4", with_audio=False)
    corrupt = tmp_path / "corrupt.mp4"
    corrupt.write_bytes(b"corrupt")

    meta_a = analyzer.probe_metadata(with_audio)
    assert meta_a["has_audio"] is True
    assert meta_a["audio_codec"] == "aac"
    assert meta_a["audio_sample_rate"] == 44100
    assert meta_a["audio_channels"] is not None

    meta_b = analyzer.probe_metadata(no_audio)
    assert meta_b["has_audio"] is False
    assert meta_b["audio_codec"] is None

    wav = extractor.extract_wav(
        video_path=with_audio, project_id="p1", asset_id="a1", storage=storage
    )
    assert wav.is_file() and wav.stat().st_size > 44
    extractor.cleanup_audio(wav)
    assert not wav.exists()

    with pytest.raises(ValidationError):
        extractor.extract_wav(
            video_path=corrupt, project_id="p1", asset_id="a2", storage=storage
        )


def test_elevenlabs_error_handling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    wav = tmp_path / "sample.wav"
    wav.write_bytes(b"RIFF" + b"\x00" * 64)
    provider = ElevenLabsScribeProvider()

    # Missing key
    monkeypatch.setattr(settings, "ELEVENLABS_API_KEY", "")
    with pytest.raises(AppException) as exc_info:
        provider.transcribe_audio(audio_path=wav)
    assert exc_info.value.error_code == "missing_elevenlabs_credentials"

    # Quota 402
    monkeypatch.setattr(settings, "ELEVENLABS_API_KEY", "test-key")
    class _QuotaResp:
        status_code = 402
        text = "Quota exceeded"
    class _QuotaClient:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, *args, **kwargs): return _QuotaResp()

    monkeypatch.setattr(httpx, "Client", _QuotaClient)
    with pytest.raises(AppException) as q_exc:
        provider.transcribe_audio(audio_path=wav)
    assert q_exc.value.error_code == "elevenlabs_quota_exceeded"

    # Timeout
    class _TimeoutClient:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, *args, **kwargs): raise httpx.TimeoutException("timed out")

    monkeypatch.setattr(httpx, "Client", _TimeoutClient)
    with pytest.raises(AppException) as t_exc:
        provider.transcribe_audio(audio_path=wav)
    assert t_exc.value.error_code == "elevenlabs_timeout"

    # Malformed JSON
    class _BadJsonResp:
        status_code = 200
        def json(self): raise ValueError("bad json")
    class _BadJsonClient:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, *args, **kwargs): return _BadJsonResp()

    monkeypatch.setattr(httpx, "Client", _BadJsonClient)
    with pytest.raises(AppException) as m_exc:
        provider.transcribe_audio(audio_path=wav)
    assert m_exc.value.error_code == "invalid_elevenlabs_response"

    # 422 validation error
    class _UnprocessableResp:
        status_code = 422
        text = "Invalid model_id"
    class _UnprocessableClient:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, *args, **kwargs): return _UnprocessableResp()

    monkeypatch.setattr(httpx, "Client", _UnprocessableClient)
    with pytest.raises(AppException) as u_exc:
        provider.transcribe_audio(audio_path=wav)
    assert u_exc.value.error_code == "elevenlabs_validation_error"
    monkeypatch.undo()


def test_subtitle_mapping_speeds_boundaries_and_formats() -> None:
    svc = SubtitleSyncService()
    words = [
        TranscriptWord(text="Hello", type="word", start=0.8, end=1.4, speaker_id="speaker_0"),
        TranscriptWord(text=" ", type="spacing", start=1.4, end=1.5),
        TranscriptWord(text="[laughter]", type="audio_event", start=1.5, end=1.8),
        TranscriptWord(text="world", type="word", start=1.8, end=2.4, speaker_id="speaker_0"),
        TranscriptWord(text="again", type="word", start=2.4, end=3.2, speaker_id="speaker_1"),
    ]

    # Clip 1: 2.0x speed, source 1.0..3.0 (Hello crosses left trim 1.0, again crosses right trim 3.0)
    clip1 = TimelineClipSpec(
        sequence_index=0,
        candidate_id="c0",
        asset_id="a1",
        source_start_sec=1.0,
        source_end_sec=3.0,
        clip_duration_seconds=1.0,
        timeline_start_sec=0.0,
        playback_speed=2.0,
    )
    # Clip 2: repeated same asset at 0.5x speed
    clip2 = TimelineClipSpec(
        sequence_index=1,
        candidate_id="c1",
        asset_id="a1",
        source_start_sec=1.8,
        source_end_sec=2.4,
        clip_duration_seconds=1.2,
        timeline_start_sec=1.0,
        playback_speed=0.5,
    )
    plan = EditingPlanDocument(
        estimated_duration_seconds=2.2,
        clips=[clip1, clip2],
    )
    mapped = svc.map_words_to_timeline(transcripts_by_asset_id={"a1": words}, plan=plan)
    # spacing and audio_event excluded; 3 words in clip1 + 1 word in clip2
    assert [w.text for w in mapped] == ["Hello", "world", "again", "world"]
    # Hello clipped to [1.0, 1.4] -> /2.0 = [0.0, 0.2]
    assert mapped[0].start == 0.0 and mapped[0].end == 0.2
    # Repeated clip2 word at 0.5x starts at timeline 1.0 -> [1.0, 2.2]
    assert mapped[3].start == 1.0 and mapped[3].end == 2.2

    cues = svc.group_words_into_cues(mapped, include_speaker_labels=True, max_end_time=2.2)
    assert len(cues) >= 2
    assert all(c.end <= 2.2 for c in cues)

    srt = svc.render_srt(cues)
    assert "00:00:00,000 -->" in srt
    ass = svc.render_ass(
        cues,
        style=SubtitleStyleConfig(preset="modern", font_size=48, position="bottom"),
        play_res_x=1080,
        play_res_y=1920,
    )
    assert "PlayResX: 1080" in ass and "Dialogue: 0," in ass


def test_transcription_workflow_caching_and_subtitled_ffmpeg_render(
    trans_env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_client, SessionLocal, storage, storage_dir = trans_env
    settings = get_settings()
    monkeypatch.setattr(settings, "ELEVENLABS_API_KEY", "test-key")

    clip_audio = _make_clip(tmp_path / "speech.mp4", duration=3.0, with_audio=True)
    clip_silent = _make_clip(tmp_path / "silent.mp4", duration=2.0, with_audio=False)

    mock_payload = {
        "language_code": "eng",
        "language_probability": 0.99,
        "text": "Welcome to ClipGemini studio.",
        "words": [
            {"text": "Welcome", "type": "word", "start": 0.1, "end": 0.6, "speaker_id": "speaker_0"},
            {"text": "to", "type": "word", "start": 0.65, "end": 0.85, "speaker_id": "speaker_0"},
            {"text": "ClipGemini", "type": "word", "start": 0.9, "end": 1.6, "speaker_id": "speaker_0"},
            {"text": "studio.", "type": "word", "start": 1.65, "end": 2.3, "speaker_id": "speaker_1"},
            {"text": "[music]", "type": "audio_event", "start": 2.3, "end": 2.7},
        ],
    }

    with build_client() as client:
        proj_id = client.post("/api/v1/projects", json={"name": "Subtitled Project"}).json()["id"]
        with clip_audio.open("rb") as f:
            asset_a = client.post(
                f"/api/v1/projects/{proj_id}/assets",
                files={"file": ("speech.mp4", f, "video/mp4")},
            ).json()
        with clip_silent.open("rb") as f:
            asset_b = client.post(
                f"/api/v1/projects/{proj_id}/assets",
                files={"file": ("silent.mp4", f, "video/mp4")},
            ).json()

        # Silent video returns no_audio immediately without calling ElevenLabs
        no_audio_resp = client.post(f"/api/v1/assets/{asset_b['id']}/transcribe")
        assert no_audio_resp.status_code == 200
        assert no_audio_resp.json()["status"] == "no_audio"

        # Enqueue audio transcription
        t_resp = client.post(
            f"/api/v1/assets/{asset_a['id']}/transcribe",
            json={"diarize": True, "tag_audio_events": True},
        )
        assert t_resp.status_code == 202

        # Duplicate blocked with 409
        dup_resp = client.post(
            f"/api/v1/assets/{asset_a['id']}/transcribe",
            json={"diarize": True, "tag_audio_events": True},
        )
        assert dup_resp.status_code == 409

        # Run worker with mocked ElevenLabs provider
        mock_provider = _MockScribeProvider(payload=mock_payload)
        processed = process_next_transcription_job(SessionLocal, storage, provider=mock_provider)
        assert processed == t_resp.json()["id"]
        assert mock_provider.calls == 1

        # Verify temp WAV cleaned up
        assert [p for p in (storage_dir / "temporary" / "audio").rglob("*") if p.is_file()] == []

        # Cached reuse (200)
        cached = client.post(
            f"/api/v1/assets/{asset_a['id']}/transcribe",
            json={"diarize": True, "tag_audio_events": True},
        )
        assert cached.status_code == 200
        assert cached.json()["status"] == "completed"
        assert len(cached.json()["speakers"]) == 2
        assert len(cached.json()["audio_events"]) == 1

        # Seed completed editing plan & render WITH subtitles enabled
        w, h = OUTPUT_PROFILES["9:16"]
        with SessionLocal() as db:
            doc = EditingPlanDocument(
                project_id=proj_id,
                aspect_ratio="9:16",
                width=w,
                height=h,
                target_fps=30,
                target_duration_seconds=3.5,
                estimated_duration_seconds=3.5,
                clips=[
                    TimelineClipSpec(
                        sequence_index=0,
                        candidate_id="c0",
                        asset_id=asset_a["id"],
                        original_filename="speech.mp4",
                        source_start_sec=0.0,
                        source_end_sec=2.5,
                        clip_duration_seconds=2.5,
                        timeline_start_sec=0.0,
                    ),
                    TimelineClipSpec(
                        sequence_index=1,
                        candidate_id="c1",
                        asset_id=asset_b["id"],
                        original_filename="silent.mp4",
                        source_start_sec=0.0,
                        source_end_sec=1.0,
                        clip_duration_seconds=1.0,
                        timeline_start_sec=2.5,
                    ),
                ],
            )
            plan = EditingPlan(
                project_id=proj_id,
                version=1,
                prompt="Subtitled cut",
                status=PlanGenerationStatus.COMPLETED.value,
                stage=PlanGenerationStage.COMPLETED.value,
                progress_percent=100,
                plan_json=doc.model_dump(),
                is_active=True,
            )
            db.add(plan)
            db.commit()
            db.refresh(plan)
            plan_id = plan.id

        render_resp = client.post(
            f"/api/v1/editing-plans/{plan_id}/render",
            json={
                "captions_enabled": True,
                "subtitle_style": {
                    "preset": "classic",
                    "font_size": 48,
                    "position": "bottom",
                },
            },
        )
        assert render_resp.status_code == 202
        render_id = render_resp.json()["id"]

        assert process_next_render_job(SessionLocal, storage) == render_id
        final_job = client.get(f"/api/v1/render-jobs/{render_id}").json()
        assert final_job["status"] == "completed"
        assert final_job["captions_enabled"] is True
        assert final_job["output_width"] == 1080
        assert final_job["output_height"] == 1920
        assert 3.2 <= final_job["output_duration"] <= 3.8

        # Verify audio stream preserved in final MP4 via FFprobe
        with SessionLocal() as db:
            row = db.get(RenderJob, render_id)
            assert row and row.output_storage_key
            meta = FFmpegVideoAnalyzer().probe_metadata(
                storage.get_file_path(row.output_storage_key)
            )
            assert meta["has_audio"] is True
            assert meta["audio_codec"] == "aac"

    monkeypatch.undo()
