import subprocess
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.api.routes.assets import get_video_analyzer
from app.core.config import get_settings
from app.database.session import Base, get_db
from app.main import create_app
import app.models  # noqa: F401
from app.services.storage.factory import get_storage_provider
from app.services.storage.local import LocalStorageProvider
from app.services.video.ffmpeg_analyzer import FFmpegVideoAnalyzer


def _create_sample_mp4(target_path: Path, duration_sec: float = 1.0) -> Path:
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={duration_sec}:size=320x240:rate=24",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(target_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    assert res.returncode == 0, f"Failed to generate test fixture: {res.stderr}"
    return target_path


@pytest.fixture()
def sample_video(tmp_path: Path) -> Path:
    return _create_sample_mp4(tmp_path / "sample_clip.mp4")


@pytest.fixture()
def app_env(tmp_path: Path):
    db_file = tmp_path / "assets_test.db"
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
    analyzer = FFmpegVideoAnalyzer()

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
        app.dependency_overrides[get_video_analyzer] = lambda: analyzer
        return TestClient(app)

    yield build_client, storage, storage_dir
    engine.dispose()


def _create_project(client: TestClient, name: str = "Test Video Project") -> str:
    resp = client.post("/api/v1/projects", json={"name": name})
    assert resp.status_code == 201
    return resp.json()["id"]


def test_upload_metadata_preview_range_thumbnail_and_delete(
    app_env, sample_video: Path
) -> None:
    build_client, _storage, storage_dir = app_env

    with build_client() as client:
        project_id = _create_project(client)

        with sample_video.open("rb") as f:
            upload_resp = client.post(
                f"/api/v1/projects/{project_id}/assets",
                files={"file": ("my raw clip.mp4", f, "video/mp4")},
            )

        assert upload_resp.status_code == 201
        asset = upload_resp.json()
        asset_id = asset["id"]
        assert asset["project_id"] == project_id
        assert asset["original_filename"] == "my_raw_clip.mp4"
        assert asset["content_type"] == "video/mp4"
        assert asset["width"] == 320
        assert asset["height"] == 240
        assert asset["resolution"] == "320x240"
        assert asset["duration_seconds"] is not None and asset["duration_seconds"] > 0
        assert asset["frame_rate"] is not None
        assert asset["video_codec"] == "h264"
        assert asset["upload_status"] == "completed"
        assert asset["has_thumbnail"] is True

        # List project assets
        list_resp = client.get(f"/api/v1/projects/{project_id}/assets")
        assert list_resp.status_code == 200
        assert len(list_resp.json()) == 1

        # Retrieve individual asset
        get_resp = client.get(f"/api/v1/assets/{asset_id}")
        assert get_resp.status_code == 200
        assert get_resp.json()["id"] == asset_id

        # Video preview (full)
        preview_resp = client.get(f"/api/v1/assets/{asset_id}/preview")
        assert preview_resp.status_code == 200
        assert preview_resp.headers["accept-ranges"] == "bytes"
        assert len(preview_resp.content) == asset["file_size_bytes"]

        # Video preview (HTTP Range request)
        range_resp = client.get(
            f"/api/v1/assets/{asset_id}/preview",
            headers={"Range": "bytes=0-99"},
        )
        assert range_resp.status_code == 206
        assert range_resp.headers["content-range"] == f"bytes 0-99/{asset['file_size_bytes']}"
        assert range_resp.headers["content-length"] == "100"
        assert len(range_resp.content) == 100

        # Invalid out-of-bounds Range
        oob_resp = client.get(
            f"/api/v1/assets/{asset_id}/preview",
            headers={"Range": f"bytes={asset['file_size_bytes'] + 10}-"},
        )
        assert oob_resp.status_code == 416

        # Thumbnail retrieval
        thumb_resp = client.get(f"/api/v1/assets/{asset_id}/thumbnail")
        assert thumb_resp.status_code == 200
        assert thumb_resp.headers["content-type"] == "image/jpeg"
        assert len(thumb_resp.content) > 0

        # Simulate application restart with a fresh FastAPI instance on same DB/storage
        with build_client() as restarted_client:
            persisted = restarted_client.get(f"/api/v1/assets/{asset_id}")
            assert persisted.status_code == 200
            assert persisted.json()["original_filename"] == "my_raw_clip.mp4"

            # Delete asset and verify storage cleanup
            del_resp = restarted_client.delete(f"/api/v1/assets/{asset_id}")
            assert del_resp.status_code == 204
            assert restarted_client.get(f"/api/v1/assets/{asset_id}").status_code == 404

        uploads_files = list((storage_dir / "uploads").rglob("*.mp4"))
        thumb_files = list((storage_dir / "thumbnails").rglob("*.jpg"))
        temp_files = [p for p in (storage_dir / "temporary").rglob("*") if p.is_file()]
        assert uploads_files == []
        assert thumb_files == []
        assert temp_files == []


def test_upload_validation_and_limits(
    app_env, sample_video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_client, _storage, storage_dir = app_env
    settings = get_settings()

    with build_client() as client:
        # 1. Nonexistent project
        with sample_video.open("rb") as f:
            resp = client.post(
                "/api/v1/projects/nonexistent-project/assets",
                files={"file": ("clip.mp4", f, "video/mp4")},
            )
        assert resp.status_code == 404

        project_id = _create_project(client, "Limits Project")

        # 2. Unsupported file format
        resp = client.post(
            f"/api/v1/projects/{project_id}/assets",
            files={"file": ("notes.txt", b"hello world", "text/plain")},
        )
        assert resp.status_code == 422

        # 3. Invalid video content with .mp4 extension (FFprobe rejects)
        resp = client.post(
            f"/api/v1/projects/{project_id}/assets",
            files={"file": ("corrupt.mp4", b"not-a-real-video", "video/mp4")},
        )
        assert resp.status_code == 422
        assert [p for p in (storage_dir / "temporary").rglob("*") if p.is_file()] == []

        # 4. Oversized file
        monkeypatch.setattr(settings, "MAX_VIDEO_SIZE_MB", 0)
        with sample_video.open("rb") as f:
            resp = client.post(
                f"/api/v1/projects/{project_id}/assets",
                files={"file": ("too_big.mp4", f, "video/mp4")},
            )
        assert resp.status_code == 413
        monkeypatch.undo()

        # 5. Multiple uploads + project clip limit
        monkeypatch.setattr(settings, "MAX_CLIPS_PER_PROJECT", 2)
        for idx in range(2):
            with sample_video.open("rb") as f:
                ok_resp = client.post(
                    f"/api/v1/projects/{project_id}/assets",
                    files={"file": (f"clip_{idx}.mp4", f, "video/mp4")},
                )
            assert ok_resp.status_code == 201

        with sample_video.open("rb") as f:
            limit_resp = client.post(
                f"/api/v1/projects/{project_id}/assets",
                files={"file": ("clip_overflow.mp4", f, "video/mp4")},
            )
        assert limit_resp.status_code == 400
        assert limit_resp.json()["error"]["code"] == "project_limit_reached"
        monkeypatch.undo()
