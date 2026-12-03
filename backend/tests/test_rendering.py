from pathlib import Path
import subprocess

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import ValidationError
from app.database.session import Base, get_db
from app.main import create_app
import app.models  # noqa: F401
from app.models.editing_plan import EditingPlan, PlanGenerationStage, PlanGenerationStatus
from app.models.media_asset import MediaAsset
from app.models.render_job import RenderJob, RenderJobStatus
from app.rendering.ffmpeg_renderer import FFmpegRenderer
from app.schemas.editing_plan import (
    OUTPUT_PROFILES,
    EditingPlanDocument,
    TimelineClipSpec,
)
from app.services.storage.factory import get_storage_provider
from app.services.storage.local import LocalStorageProvider
from app.services.video.ffmpeg_analyzer import FFmpegVideoAnalyzer
from app.workers.render_worker import process_next_render_job, recover_stale_jobs


def _make_clip(
    target: Path,
    *,
    width: int = 320,
    height: int = 240,
    fps: int = 24,
    duration: float = 2.0,
    with_audio: bool = True,
    color: str = "blue",
) -> Path:
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:size={width}x{height}:rate={fps}:duration={duration}",
    ]
    if with_audio:
        cmd.extend(
            [
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=440:sample_rate=44100:duration={duration}",
            ]
        )
    cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p"])
    if with_audio:
        cmd.extend(["-c:a", "aac", "-shortest"])
    cmd.append(str(target))

    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    assert res.returncode == 0, f"Fixture generation failed: {res.stderr}"
    return target


@pytest.fixture()
def render_env(tmp_path: Path):
    db_file = tmp_path / "render_test.db"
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


def _seed_plan(
    db: Session,
    *,
    project_id: str,
    aspect_ratio: str,
    clips: list[TimelineClipSpec],
    version: int = 1,
    status: str = PlanGenerationStatus.COMPLETED.value,
) -> EditingPlan:
    w, h = OUTPUT_PROFILES[aspect_ratio]
    est = round(sum(c.clip_duration_seconds for c in clips), 3)
    doc = EditingPlanDocument(
        project_id=project_id,
        user_prompt="Test render plan",
        editing_style="Cinematic",
        plan_summary="Test render summary",
        storytelling_approach="Direct cut",
        aspect_ratio=aspect_ratio,  # type: ignore[arg-type]
        width=w,
        height=h,
        target_fps=30,
        target_duration_seconds=est,
        estimated_duration_seconds=est,
        clips=clips,
        revision_number=version,
    )
    plan = EditingPlan(
        project_id=project_id,
        version=version,
        prompt="Test render plan",
        editing_style="Cinematic",
        aspect_ratio=aspect_ratio,
        target_duration_seconds=est,
        status=status,
        stage=PlanGenerationStage.COMPLETED.value,
        progress_percent=100,
        summary="Test render summary",
        plan_json=doc.model_dump() if status == PlanGenerationStatus.COMPLETED.value else {},
        is_active=True,
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan


def test_multiclip_mixed_audio_speed_and_aspect_ratios(
    render_env, tmp_path: Path
) -> None:
    build_client, SessionLocal, storage, storage_dir = render_env
    analyzer = FFmpegVideoAnalyzer()

    clip_a = _make_clip(
        tmp_path / "clip_a.mp4", width=320, height=240, fps=24, duration=3.0, with_audio=True, color="red"
    )
    clip_b = _make_clip(
        tmp_path / "clip_b.mp4", width=640, height=360, fps=25, duration=3.0, with_audio=False, color="green"
    )

    with build_client() as client:
        proj_id = client.post("/api/v1/projects", json={"name": "Render Test"}).json()["id"]

        with clip_a.open("rb") as f:
            asset_a = client.post(
                f"/api/v1/projects/{proj_id}/assets",
                files={"file": ("clip_a.mp4", f, "video/mp4")},
            ).json()

        with clip_b.open("rb") as f:
            asset_b = client.post(
                f"/api/v1/projects/{proj_id}/assets",
                files={"file": ("clip_b.mp4", f, "video/mp4")},
            ).json()

        # Test 9:16 vertical, 16:9 landscape, and 1:1 square
        for idx, ratio in enumerate(("9:16", "16:9", "1:1"), start=1):
            with SessionLocal() as db:
                clips = [
                    TimelineClipSpec(
                        sequence_index=0,
                        candidate_id="c0",
                        asset_id=asset_a["id"],
                        original_filename="clip_a.mp4",
                        source_start_sec=0.5,
                        source_end_sec=2.0,  # 1.5s raw @ 1.5x = 1.0s
                        clip_duration_seconds=1.0,
                        timeline_start_sec=0.0,
                        playback_speed=1.5,
                        selection_reason="Opening",
                    ),
                    TimelineClipSpec(
                        sequence_index=1,
                        candidate_id="c1",
                        asset_id=asset_b["id"],
                        original_filename="clip_b.mp4",
                        source_start_sec=0.5,
                        source_end_sec=1.5,  # 1.0s raw @ 1.0x = 1.0s (silent clip)
                        clip_duration_seconds=1.0,
                        timeline_start_sec=1.0,
                        playback_speed=1.0,
                        selection_reason="Second",
                    ),
                ]
                plan = _seed_plan(db, project_id=proj_id, aspect_ratio=ratio, clips=clips, version=idx)
                plan_id = plan.id

            submit = client.post(f"/api/v1/editing-plans/{plan_id}/render")
            assert submit.status_code == 202
            job_id = submit.json()["id"]

            processed = process_next_render_job(SessionLocal, storage)
            assert processed == job_id

            job_resp = client.get(f"/api/v1/render-jobs/{job_id}")
            assert job_resp.status_code == 200
            job_data = job_resp.json()
            assert job_data["status"] == "completed"
            assert job_data["progress_percent"] == 100

            expected_w, expected_h = OUTPUT_PROFILES[ratio]
            assert job_data["output_width"] == expected_w
            assert job_data["output_height"] == expected_h
            assert 1.7 <= job_data["output_duration"] <= 2.3

            # Verify output via FFprobe directly
            with SessionLocal() as db:
                job_row = db.get(RenderJob, job_id)
                assert job_row is not None and job_row.output_storage_key
                out_path = storage.get_file_path(job_row.output_storage_key)
                meta = analyzer.probe_metadata(out_path)
                assert meta["width"] == expected_w
                assert meta["height"] == expected_h
                assert 29.0 <= meta["frame_rate"] <= 30.5
                assert meta["video_codec"] == "h264"
                assert meta["audio_codec"] == "aac"

            # Verify download & Range preview endpoints
            dl_resp = client.get(f"/api/v1/render-jobs/{job_id}/download")
            assert dl_resp.status_code == 200
            assert dl_resp.headers["content-type"] == "video/mp4"
            assert len(dl_resp.content) == job_data["output_file_size"]

            range_resp = client.get(
                f"/api/v1/render-jobs/{job_id}/preview",
                headers={"Range": "bytes=0-127"},
            )
            assert range_resp.status_code == 206
            assert len(range_resp.content) == 128

        # Temp render directory must be completely cleaned up
        render_temps = [p for p in (storage_dir / "temporary" / "renders").rglob("*") if p.is_file()]
        assert render_temps == []


def test_validation_cancellation_recovery_and_render_preservation(
    render_env, tmp_path: Path
) -> None:
    build_client, SessionLocal, storage, storage_dir = render_env
    clip = _make_clip(tmp_path / "clip.mp4", duration=2.0)

    with build_client() as client:
        proj_id = client.post("/api/v1/projects", json={"name": "Edge Cases"}).json()["id"]
        with clip.open("rb") as f:
            asset = client.post(
                f"/api/v1/projects/{proj_id}/assets",
                files={"file": ("clip.mp4", f, "video/mp4")},
            ).json()

        # 1. Incomplete plan cannot be rendered
        with SessionLocal() as db:
            incomplete = _seed_plan(
                db,
                project_id=proj_id,
                aspect_ratio="16:9",
                clips=[],
                version=1,
                status=PlanGenerationStatus.FAILED.value,
            )
            incomplete_id = incomplete.id
        assert client.post(f"/api/v1/editing-plans/{incomplete_id}/render").status_code == 422

        # 2. Unsupported transition rejected
        with SessionLocal() as db:
            bad_transition_plan = _seed_plan(
                db,
                project_id=proj_id,
                aspect_ratio="16:9",
                clips=[
                    TimelineClipSpec(
                        sequence_index=0,
                        candidate_id="c0",
                        asset_id=asset["id"],
                        source_start_sec=0.0,
                        source_end_sec=1.5,
                        clip_duration_seconds=1.5,
                        transition_in="crossfade",
                    )
                ],
                version=2,
            )
            bad_plan_id = bad_transition_plan.id
        assert client.post(f"/api/v1/editing-plans/{bad_plan_id}/render").status_code == 422

        # 3. Valid plan -> render & preserve first successful render
        with SessionLocal() as db:
            good_plan = _seed_plan(
                db,
                project_id=proj_id,
                aspect_ratio="16:9",
                clips=[
                    TimelineClipSpec(
                        sequence_index=0,
                        candidate_id="c0",
                        asset_id=asset["id"],
                        source_start_sec=0.0,
                        source_end_sec=1.5,
                        clip_duration_seconds=1.5,
                    )
                ],
                version=3,
            )
            good_plan_id = good_plan.id

        job1 = client.post(f"/api/v1/editing-plans/{good_plan_id}/render").json()
        process_next_render_job(SessionLocal, storage)
        assert client.get(f"/api/v1/render-jobs/{job1['id']}").json()["status"] == "completed"

        # 4. Pending job cancellation
        job2 = client.post(f"/api/v1/editing-plans/{good_plan_id}/render").json()
        cancel_resp = client.post(f"/api/v1/render-jobs/{job2['id']}/cancel")
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["status"] == "cancelled"

        # 5. Stale processing job recovery & previous render preservation
        with SessionLocal() as db:
            stale = RenderJob(
                project_id=proj_id,
                editing_plan_id=good_plan_id,
                plan_snapshot_json={},
                status=RenderJobStatus.PROCESSING.value,
                stage="normalizing_video",
                progress_percent=40,
            )
            db.add(stale)
            db.commit()
            db.refresh(stale)
            stale_id = stale.id

            recovered = recover_stale_jobs(db, storage, force_all_processing=True)
            assert recovered == 1

        assert client.get(f"/api/v1/render-jobs/{stale_id}").json()["status"] == "failed"
        # First completed render is still intact and downloadable
        assert client.get(f"/api/v1/render-jobs/{job1['id']}/download").status_code == 200
        history = client.get(f"/api/v1/projects/{proj_id}/render-jobs").json()
        assert len(history) == 3
