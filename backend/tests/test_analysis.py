from pathlib import Path
import subprocess

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.api.routes.analysis import get_vision_analyzer
from app.api.routes.assets import get_video_analyzer
from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.database.session import Base, get_db
from app.main import create_app
import app.models  # noqa: F401
from app.models.video_analysis import AnalysisStatus, VideoAnalysis
from app.schemas.video_analysis import InterestingMoment, Scene, VideoAnalysisDocument
from app.services.ai.gemini_vision import GeminiVisionAnalyzer
from app.services.storage.factory import get_storage_provider
from app.services.storage.local import LocalStorageProvider
from app.services.video.ffmpeg_analyzer import FFmpegVideoAnalyzer
from app.services.video.frame_extractor import FrameExtractionService
from app.services.video.scene_detector import VideoSceneDetector


def _make_single_scene_mp4(target: Path, duration: float = 2.0) -> Path:
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=blue:size=320x240:rate=24:duration={duration}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(target),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    assert res.returncode == 0
    return target


def _make_multi_scene_mp4(target: Path) -> Path:
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=red:size=320x240:rate=24:duration=1.5",
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=320x240:rate=24:duration=1.5",
        "-filter_complex",
        "[0:v][1:v]concat=n=2:v=1:a=0[outv]",
        "-map",
        "[outv]",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(target),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    assert res.returncode == 0
    return target


class _MockSuccessVisionAnalyzer(GeminiVisionAnalyzer):
    def analyze_frames(self, frames, scenes, duration_seconds):
        scene_models = [
            Scene(
                scene_index=s.scene_index,
                start_time=s.start_time,
                end_time=s.end_time,
                representative_frame_timestamp=s.representative_frame_timestamp,
                description=f"Scene {s.scene_index + 1} visual content",
                visible_elements=["test pattern", "frame"],
                activities=["static display"],
                shot_type="medium",
            )
            for s in scenes
        ]
        doc = VideoAnalysisDocument(
            summary="Synthetic test video with clean visual transitions.",
            environment="studio test card",
            visual_style="clean digital",
            activities=["displaying test pattern"],
            objects=["color bars"],
            people_present=False,
            camera_observations="static",
            mood="neutral",
            scenes=scene_models,
            interesting_moments=[
                InterestingMoment(
                    start_time=scenes[0].start_time,
                    end_time=scenes[0].end_time,
                    description="Opening visual segment",
                    visual_importance_score=0.85,
                    reason="Clear high-contrast composition",
                )
            ],
        )
        return doc, "gemini-2.5-flash"


class _MockFailingVisionAnalyzer(GeminiVisionAnalyzer):
    def analyze_frames(self, frames, scenes, duration_seconds):
        raise AppException(
            "Gemini API quota exceeded.",
            status_code=502,
            error_code="gemini_api_error",
        )


@pytest.fixture()
def analysis_env(tmp_path: Path):
    db_file = tmp_path / "analysis_test.db"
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
    video_analyzer = FFmpegVideoAnalyzer()

    def build_client(vision_analyzer: GeminiVisionAnalyzer) -> TestClient:
        app = create_app()

        def override_get_db():
            db: Session = TestingSessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_storage_provider] = lambda: storage
        app.dependency_overrides[get_video_analyzer] = lambda: video_analyzer
        app.dependency_overrides[get_vision_analyzer] = lambda: vision_analyzer
        return TestClient(app)

    yield build_client, TestingSessionLocal, storage, storage_dir
    engine.dispose()


def test_scene_detection_frame_extraction_and_corrupt_video(tmp_path: Path) -> None:
    single_clip = _make_single_scene_mp4(tmp_path / "single.mp4", duration=2.0)
    multi_clip = _make_multi_scene_mp4(tmp_path / "multi.mp4")
    corrupt_clip = tmp_path / "corrupt.mp4"
    corrupt_clip.write_bytes(b"corrupt-bytes")

    detector = VideoSceneDetector()
    extractor = FrameExtractionService()
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")

    # Video without scene changes -> 1 full-duration scene
    single_scenes = detector.detect_scenes(single_clip, duration_seconds=2.0)
    assert len(single_scenes) == 1
    assert single_scenes[0].start_time == 0.0
    assert single_scenes[0].end_time == 2.0

    # Multi-scene video -> >= 1 valid scenes within bounds
    multi_scenes = detector.detect_scenes(multi_clip, duration_seconds=3.0, threshold=0.2)
    assert len(multi_scenes) >= 1
    for s in multi_scenes:
        assert 0.0 <= s.start_time < s.end_time <= 3.0
        assert s.start_time <= s.representative_frame_timestamp <= s.end_time

    # Representative frame extraction & cleanup
    frames = extractor.extract_frames(
        video_path=multi_clip,
        project_id="proj-1",
        asset_id="asset-1",
        duration_seconds=3.0,
        scenes=multi_scenes,
        storage=storage,
    )
    assert 1 <= len(frames) <= 12
    for frame in frames:
        assert 0.0 <= frame.timestamp_sec <= 3.0
        assert frame.file_path.is_file()
    extractor.cleanup_frames(frames)
    assert all(not f.file_path.exists() for f in frames)

    # Corrupted video handling
    with pytest.raises(ValidationError):
        detector.detect_scenes(corrupt_clip, duration_seconds=2.0)


def test_schema_validation_rejects_invalid_timestamps() -> None:
    with pytest.raises(ValueError):
        Scene(
            scene_index=0,
            start_time=2.0,
            end_time=1.0,
            representative_frame_timestamp=1.5,
            description="Invalid order",
        )
    with pytest.raises(ValueError):
        Scene(
            scene_index=0,
            start_time=0.0,
            end_time=2.0,
            representative_frame_timestamp=2.5,
            description="Frame out of scene bounds",
        )
    with pytest.raises(ValueError):
        InterestingMoment(
            start_time=3.0,
            end_time=2.0,
            description="Invalid moment",
            visual_importance_score=0.5,
            reason="Bad range",
        )


def test_analysis_endpoints_mocked_gemini_caching_and_cleanup(
    analysis_env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_client, SessionLocal, _storage, storage_dir = analysis_env
    settings = get_settings()
    clip_path = _make_multi_scene_mp4(tmp_path / "clip.mp4")

    # 1. Missing GEMINI_API_KEY should fail fast with 400
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    with build_client(_MockSuccessVisionAnalyzer()) as client:
        proj_id = client.post("/api/v1/projects", json={"name": "AI Project"}).json()["id"]
        with clip_path.open("rb") as f:
            asset_id = client.post(
                f"/api/v1/projects/{proj_id}/assets",
                files={"file": ("clip.mp4", f, "video/mp4")},
            ).json()["id"]

        missing_resp = client.post(f"/api/v1/assets/{asset_id}/analyze")
        assert missing_resp.status_code == 400
        assert missing_resp.json()["error"]["code"] == "missing_gemini_credentials"

    # 2. Successful mocked Gemini analysis + persistence + retrieval + caching + refresh
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key-for-mocked-run")
    # Patch SessionLocal used by background worker default in route
    import app.services.analysis_service as analysis_svc
    monkeypatch.setattr(analysis_svc, "SessionLocal", SessionLocal)

    with build_client(_MockSuccessVisionAnalyzer()) as client:
        analyze_resp = client.post(f"/api/v1/assets/{asset_id}/analyze")
        assert analyze_resp.status_code in (200, 202)

        # TestClient runs BackgroundTasks synchronously before returning
        get_resp = client.get(f"/api/v1/assets/{asset_id}/analysis")
        assert get_resp.status_code == 200
        data = get_resp.json()
        assert data["status"] == "completed"
        assert data["stage"] == "completed"
        assert data["progress_percent"] == 100
        assert data["summary"] == "Synthetic test video with clean visual transitions."
        assert len(data["scenes"]) >= 1
        assert len(data["interesting_moments"]) == 1

        status_resp = client.get(f"/api/v1/assets/{asset_id}/analysis/status")
        assert status_resp.status_code == 200
        assert status_resp.json()["status"] == "completed"

        # Repeat analyze returns cached 200 without re-running
        cached_resp = client.post(f"/api/v1/assets/{asset_id}/analyze")
        assert cached_resp.status_code == 200
        assert cached_resp.json()["id"] == data["id"]

        # Refresh explicitly creates a new version
        refresh_resp = client.post(f"/api/v1/assets/{asset_id}/analyze/refresh")
        assert refresh_resp.status_code == 202
        assert refresh_resp.json()["id"] != data["id"]

        # Project-level analysis retrieval & trigger
        proj_analysis = client.get(f"/api/v1/projects/{proj_id}/analysis")
        assert proj_analysis.status_code == 200
        assert proj_analysis.json()["total_assets"] == 1
        assert len(proj_analysis.json()["analyses"]) == 1

        proj_trigger = client.post(f"/api/v1/projects/{proj_id}/analyze")
        assert proj_trigger.status_code == 202

    # Verify temporary analysis frames were cleaned up
    temp_files = [p for p in (storage_dir / "temporary").rglob("*") if p.is_file()]
    assert temp_files == []

    # 3. Duplicate analysis prevention (409 when pending/processing)
    with SessionLocal() as db:
        pending_job = VideoAnalysis(
            asset_id=asset_id,
            status=AnalysisStatus.PROCESSING.value,
            stage="analyzing_visuals",
            progress_percent=75,
        )
        db.add(pending_job)
        db.commit()

    with build_client(_MockSuccessVisionAnalyzer()) as client:
        dup_resp = client.post(f"/api/v1/assets/{asset_id}/analyze")
        assert dup_resp.status_code == 409
        assert dup_resp.json()["error"]["code"] == "analysis_in_progress"

    # 4. Gemini API failure handling + temp cleanup
    with SessionLocal() as db:
        db.query(VideoAnalysis).delete()
        db.commit()

    with build_client(_MockFailingVisionAnalyzer()) as client:
        fail_trigger = client.post(f"/api/v1/assets/{asset_id}/analyze")
        assert fail_trigger.status_code == 202

        failed_get = client.get(f"/api/v1/assets/{asset_id}/analysis")
        assert failed_get.status_code == 200
        assert failed_get.json()["status"] == "failed"
        assert "quota exceeded" in failed_get.json()["error_message"].lower()

    temp_files_after_fail = [p for p in (storage_dir / "temporary").rglob("*") if p.is_file()]
    assert temp_files_after_fail == []
    monkeypatch.undo()
