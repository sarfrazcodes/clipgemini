from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.api.routes.editing_plans import get_plan_generator
from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.database.session import Base, get_db
from app.main import create_app
import app.models  # noqa: F401
from app.models.editing_plan import EditingPlan, PlanGenerationStatus
from app.models.media_asset import MediaAsset
from app.models.video_analysis import AnalysisStage, AnalysisStatus, VideoAnalysis
from app.schemas.editing_plan import EditingPlanGenerateRequest
from app.services.ai.editing_plan_generator import (
    EditingPlanGenerator,
    _GeminiClipChoice,
    _GeminiPlanDraft,
    _GeminiRecommendations,
)
from app.services.video.candidate_segments import CandidateSegment, CandidateSegmentService


class _MockSuccessPlanGenerator(EditingPlanGenerator):
    def generate_plan(
        self,
        *,
        project_id: str,
        project_name: str,
        project_description: str | None,
        request: EditingPlanGenerateRequest,
        candidates: list[CandidateSegment],
        revision_number: int,
    ):
        chosen = candidates[:2]
        draft = _GeminiPlanDraft(
            plan_summary="Energetic travel highlight sequence.",
            storytelling_approach="Open with establishing scenery and build to peak action.",
            recommendations=_GeminiRecommendations(
                pacing="fast",
                visual_progression="build-up",
                storytelling_notes="Lead with wide shot",
                opening_strategy="Strong establishing moment",
                ending_strategy="Crisp action cutoff",
            ),
            selected_clips=[
                _GeminiClipChoice(
                    candidate_id=c.candidate_id,
                    source_start_sec=c.start_time,
                    source_end_sec=c.end_time,
                    selection_reason=f"Selected {c.description}",
                )
                for c in chosen
            ],
        )
        doc = self.validate_and_build_document(
            draft=draft,
            project_id=project_id,
            request=request,
            candidates=candidates,
            revision_number=revision_number,
        )
        return doc, "gemini-2.5-flash"


class _MockFailingPlanGenerator(EditingPlanGenerator):
    def generate_plan(self, **kwargs):
        raise AppException(
            "Gemini plan service unavailable.",
            status_code=502,
            error_code="gemini_api_error",
        )


@pytest.fixture()
def plan_env(tmp_path: Path):
    db_file = tmp_path / "plans_test.db"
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

    def build_client(generator: EditingPlanGenerator) -> TestClient:
        app = create_app()

        def override_get_db():
            db: Session = TestingSessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_plan_generator] = lambda: generator
        return TestClient(app)

    yield build_client, TestingSessionLocal
    engine.dispose()


def test_candidate_generation_and_strict_timestamp_validation() -> None:
    req = EditingPlanGenerateRequest(
        prompt="Create a 30s travel reel",
        target_duration_seconds=30.0,
        aspect_ratio="9:16",
        editing_style="Cinematic",
    )
    candidates = [
        CandidateSegment(
            candidate_id="cand_0_m0",
            asset_id="asset-1",
            original_filename="clip1.mp4",
            asset_duration_seconds=10.0,
            source_type="interesting_moment",
            start_time=2.0,
            end_time=6.0,
            duration=4.0,
            description="Scenic overlook",
            visual_importance_score=0.9,
        )
    ]

    # Unknown candidate_id rejected
    with pytest.raises(ValidationError):
        EditingPlanGenerator.validate_and_build_document(
            draft=_GeminiPlanDraft(
                plan_summary="Summary",
                storytelling_approach="Approach",
                selected_clips=[
                    _GeminiClipChoice(
                        candidate_id="invented_id",
                        source_start_sec=2.0,
                        source_end_sec=5.0,
                        selection_reason="Hallucinated",
                    )
                ],
            ),
            project_id="proj-1",
            request=req,
            candidates=candidates,
            revision_number=1,
        )

    # Hallucinated timestamps outside candidate bounds rejected (not clamped)
    with pytest.raises(ValidationError):
        EditingPlanGenerator.validate_and_build_document(
            draft=_GeminiPlanDraft(
                plan_summary="Summary",
                storytelling_approach="Approach",
                selected_clips=[
                    _GeminiClipChoice(
                        candidate_id="cand_0_m0",
                        source_start_sec=0.0,
                        source_end_sec=9.0,
                        selection_reason="Out of bounds",
                    )
                ],
            ),
            project_id="proj-1",
            request=req,
            candidates=candidates,
            revision_number=1,
        )

    # Valid selection produces accurate backend duration & insufficient footage notice
    doc = EditingPlanGenerator.validate_and_build_document(
        draft=_GeminiPlanDraft(
            plan_summary="Short highlight",
            storytelling_approach="Direct",
            selected_clips=[
                _GeminiClipChoice(
                    candidate_id="cand_0_m0",
                    source_start_sec=2.0,
                    source_end_sec=6.0,
                    selection_reason="Best shot",
                )
            ],
        ),
        project_id="proj-1",
        request=req,
        candidates=candidates,
        revision_number=1,
    )
    assert doc.estimated_duration_seconds == 4.0
    assert doc.width == 1080 and doc.height == 1920
    assert doc.insufficient_footage_notice is not None


def test_editing_plan_endpoints_versioning_and_unanalyzed_guard(
    plan_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_client, SessionLocal = plan_env
    settings = get_settings()
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    import app.services.editing_plan_service as plan_svc
    monkeypatch.setattr(plan_svc, "SessionLocal", SessionLocal)

    with build_client(_MockSuccessPlanGenerator()) as client:
        proj_id = client.post("/api/v1/projects", json={"name": "Plan Project"}).json()["id"]

        # Seed an unanalyzed asset
        with SessionLocal() as db:
            asset = MediaAsset(
                project_id=proj_id,
                original_filename="raw_travel.mp4",
                storage_key="uploads/raw_travel.mp4",
                content_type="video/mp4",
                file_size_bytes=1024,
                duration_seconds=12.0,
                width=1920,
                height=1080,
            )
            db.add(asset)
            db.commit()
            db.refresh(asset)
            asset_id = asset.id

        # 1. Unanalyzed asset must block plan generation
        blocked = client.post(
            f"/api/v1/projects/{proj_id}/editing-plans/generate",
            json={
                "prompt": "Create a 15s travel reel",
                "target_duration_seconds": 15,
                "aspect_ratio": "9:16",
                "editing_style": "Cinematic",
            },
        )
        assert blocked.status_code == 400
        assert blocked.json()["error"]["code"] == "unanalyzed_assets"

        # 2. Seed completed analysis -> generate v1
        with SessionLocal() as db:
            analysis = VideoAnalysis(
                asset_id=asset_id,
                status=AnalysisStatus.COMPLETED.value,
                stage=AnalysisStage.COMPLETED.value,
                progress_percent=100,
                summary="Travel clip",
                analysis_json={
                    "summary": "Travel clip",
                    "environment": "mountain road",
                    "visual_style": "cinematic",
                    "activities": ["driving"],
                    "scenes": [
                        {
                            "scene_index": 0,
                            "start_time": 0.0,
                            "end_time": 12.0,
                            "representative_frame_timestamp": 6.0,
                            "description": "Mountain road",
                            "visible_elements": ["road", "peaks"],
                            "activities": ["driving"],
                            "shot_type": "wide",
                        }
                    ],
                    "interesting_moments": [
                        {
                            "start_time": 1.0,
                            "end_time": 5.0,
                            "representative_timestamp": 3.0,
                            "description": "Curve reveal",
                            "visual_importance_score": 0.9,
                            "reason": "Dramatic vista",
                        },
                        {
                            "start_time": 6.5,
                            "end_time": 11.0,
                            "representative_timestamp": 8.5,
                            "description": "Summit view",
                            "visual_importance_score": 0.8,
                            "reason": "Strong finale",
                        },
                    ],
                },
            )
            db.add(analysis)
            db.commit()

        gen_v1 = client.post(
            f"/api/v1/projects/{proj_id}/editing-plans/generate",
            json={
                "prompt": "Create a 15s travel reel",
                "target_duration_seconds": 15,
                "aspect_ratio": "9:16",
                "editing_style": "Cinematic",
            },
        )
        assert gen_v1.status_code == 202
        plan_v1_id = gen_v1.json()["id"]

        latest = client.get(f"/api/v1/projects/{proj_id}/editing-plans/latest")
        assert latest.status_code == 200
        assert latest.json()["version"] == 1
        assert latest.json()["status"] == "completed"
        assert latest.json()["plan"]["estimated_duration_seconds"] == 8.5
        assert len(latest.json()["plan"]["clips"]) == 2

        status_resp = client.get(f"/api/v1/editing-plans/{plan_v1_id}/status")
        assert status_resp.status_code == 200
        assert status_resp.json()["progress_percent"] == 100

    # 3. Failed v2 preserves v1 as active completed plan
    with build_client(_MockFailingPlanGenerator()) as fail_client:
        gen_v2_fail = fail_client.post(
            f"/api/v1/projects/{proj_id}/editing-plans/generate",
            json={
                "prompt": "Make it faster",
                "target_duration_seconds": 15,
                "aspect_ratio": "16:9",
                "editing_style": "Energetic",
            },
        )
        assert gen_v2_fail.status_code == 202
        v2_id = gen_v2_fail.json()["id"]
        assert fail_client.get(f"/api/v1/editing-plans/{v2_id}").json()["status"] == "failed"

        latest_after_fail = fail_client.get(f"/api/v1/projects/{proj_id}/editing-plans/latest")
        assert latest_after_fail.status_code == 200
        assert latest_after_fail.json()["id"] == plan_v1_id
        assert latest_after_fail.json()["is_active"] is True

    # 4. Duplicate in-progress generation blocked with 409
    with SessionLocal() as db:
        in_prog = EditingPlan(
            project_id=proj_id,
            version=3,
            prompt="In progress",
            status=PlanGenerationStatus.PROCESSING.value,
            stage="generating_plan",
            progress_percent=50,
            plan_json={},
            is_active=False,
        )
        db.add(in_prog)
        db.commit()

    with build_client(_MockSuccessPlanGenerator()) as client:
        dup = client.post(
            f"/api/v1/projects/{proj_id}/editing-plans/generate",
            json={
                "prompt": "Another attempt",
                "target_duration_seconds": 30,
                "aspect_ratio": "9:16",
                "editing_style": "Cinematic",
            },
        )
        assert dup.status_code == 409
        assert dup.json()["error"]["code"] == "plan_generation_in_progress"

    monkeypatch.undo()
