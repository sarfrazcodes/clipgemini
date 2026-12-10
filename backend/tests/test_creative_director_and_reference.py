import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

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
from app.models.media_asset import MediaAsset
from app.models.project import Project
from app.models.video_analysis import AnalysisStatus, VideoAnalysis
from app.rendering.ffmpeg_renderer import FFmpegRenderer
from app.rendering.validator import RenderValidator
from app.schemas.editing_plan import (
    CaptionItemSpec,
    ClipTransitionSpec,
    EditingPlanDocument,
    MotionKeyframeSpec,
    MotionSpec,
    TimelineClipSpec,
)
from app.schemas.reference_style import (
    ReferenceEditingRhythm,
    ReferenceStyleProfilePayload,
)
from app.schemas.stock_media import StockCandidateItem
from app.services.ai.creative_director import (
    AICreativeDirector,
    CreativeDirectorRequest,
    _CreativeDirectorGeminiOutput,
    _DirectorSegmentDecision,
    _DirectorTextDecision,
)
from app.services.ai.project_context_builder import ProjectContextBuilder
from app.services.ai.reference_reel_analyzer import ReferenceReelAnalyzer
from app.services.stock.base import (
    PixabayStockProvider,
    WikimediaCommonsStockProvider,
)
from app.services.stock.discovery_service import StockMediaDiscoveryService
from app.services.storage.factory import get_storage_provider
from app.services.storage.local import LocalStorageProvider
from app.services.video.ffmpeg_analyzer import FFmpegVideoAnalyzer
from app.services.video.footage_catalogue_service import UnifiedFootageCatalogueService


def _make_video(path: Path, color: str = "blue", dur: float = 2.0, with_audio: bool = True) -> Path:
    cmd = ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=640x360:d={dur}"]
    if with_audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=440:duration={dur}", "-shortest"])
    cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30"])
    if with_audio:
        cmd.extend(["-c:a", "aac"])
    cmd.append(str(path))
    subprocess.run(cmd, check=True, capture_output=True)
    return path


@pytest.fixture()
def env_ctx(tmp_path: Path):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")

    def _override_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    def _override_storage():
        return storage

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_storage_provider] = _override_storage

    def _build_client():
        return TestClient(app)

    yield _build_client, TestingSession, storage, tmp_path
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_multivideo_reference_exclusion_and_style_profile(env_ctx):
    build_client, SessionLocal, storage, tmp_path = env_ctx
    v1 = _make_video(tmp_path / "v1.mp4", color="red", dur=2.0)
    v2 = _make_video(tmp_path / "v2.mp4", color="green", dur=2.0)
    v3 = _make_video(tmp_path / "v3.mp4", color="blue", dur=2.0)
    ref_v = _make_video(tmp_path / "ref.mp4", color="yellow", dur=2.5)

    with build_client() as client:
        pid = client.post("/api/v1/projects", json={"name": "Task 011 Multi"}).json()["id"]

        ids = []
        for p in (v1, v2, v3):
            with p.open("rb") as f:
                r = client.post(
                    f"/api/v1/projects/{pid}/assets?asset_role=raw_footage",
                    files={"file": (p.name, f, "video/mp4")},
                )
            assert r.status_code == 201
            body = r.json()
            assert body["orientation"] == "landscape"
            assert body["has_audio"] is True
            ids.append(body["id"])

        # Reorder persistence
        reordered = client.post(
            f"/api/v1/projects/{pid}/assets/reorder",
            json={"asset_ids": [ids[2], ids[0], ids[1]]},
        )
        assert reordered.status_code == 200
        assert [a["id"] for a in reordered.json()] == [ids[2], ids[0], ids[1]]

        # Upload separate reference reel
        with ref_v.open("rb") as f:
            rr = client.post(
                f"/api/v1/projects/{pid}/reference-reel",
                files={"file": ("ref.mp4", f, "video/mp4")},
            )
        assert rr.status_code == 201
        ref_id = rr.json()["reference_asset"]["id"]

        # Seed completed VideoAnalysis for v1..v3 and analyze reference reel with mocked Gemini
        with SessionLocal() as db:
            for i, vid_id in enumerate(ids):
                db.add(
                    VideoAnalysis(
                        asset_id=vid_id,
                        status=AnalysisStatus.COMPLETED.value,
                        summary=f"Clip {i+1}",
                        analysis_json={
                            "summary": f"Clip {i+1}",
                            "interesting_moments": [
                                {
                                    "start_time": 0.0,
                                    "end_time": 1.4,
                                    "description": f"Hook moment {i+1}",
                                    "visual_importance_score": 0.9 - i * 0.1,
                                }
                            ],
                        },
                    )
                )
            db.commit()

            mock_profile = ReferenceStyleProfilePayload(
                editing_rhythm=ReferenceEditingRhythm(
                    average_shot_duration_seconds=1.2,
                    cuts_per_minute=42.0,
                    opening_hook_duration_seconds=1.2,
                ),
                hook_pattern="Fast visual punch",
                human_readable_summary="High-tempo 42 cuts/min reel with push-in hook.",
            )
            with patch.object(
                ReferenceReelAnalyzer,
                "_call_gemini_reference_analyzer",
                return_value=mock_profile,
            ) as mock_call:
                res1 = ReferenceReelAnalyzer().analyze_reference(
                    db=db, project_id=pid, storage=storage, force=False
                )
                assert res1.style_profile is not None
                assert res1.style_profile.status == "completed"
                assert "42 cuts/min" in res1.style_profile.human_summary
                assert mock_call.call_count == 1

                # Cached call skips Gemini
                res2 = ReferenceReelAnalyzer().analyze_reference(
                    db=db, project_id=pid, storage=storage, force=False
                )
                assert mock_call.call_count == 1
                assert res2.style_profile.id == res1.style_profile.id

            # Unified catalogue must EXCLUDE reference_reel!
            cat = UnifiedFootageCatalogueService().build_project_catalogue(db, pid)
            assert cat["total_source_videos"] == 3
            cand_asset_ids = {c["asset_id"] for c in cat["candidates"]}
            assert ref_id not in cand_asset_ids
            assert cand_asset_ids == set(ids)

            # RenderValidator strictly blocks reference_reel in timeline
            ref_obj = db.get(MediaAsset, ref_id)
            bad_doc = EditingPlanDocument(
                project_id=pid,
                aspect_ratio="9:16",
                width=1080,
                height=1920,
                clips=[
                    TimelineClipSpec(
                        sequence_index=0,
                        asset_id=ref_id,
                        source_start_sec=0.0,
                        source_end_sec=1.0,
                    )
                ],
            )
            with pytest.raises(ValidationError):
                RenderValidator().validate(
                    plan=bad_doc,
                    project_id=pid,
                    assets_by_id={ref_id: ref_obj},
                    asset_paths={ref_id: storage.get_file_path(ref_obj.storage_key)},
                    storage_root=tmp_path / "storage",
                )


def test_stock_discovery_providers_provenance_and_credits(env_ctx):
    build_client, SessionLocal, storage, tmp_path = env_ctx
    sample_clip = _make_video(tmp_path / "stock_src.mp4", color="purple", dur=1.5)

    def stock_transport(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "pixabay.com/api/videos" in url:
            return httpx.Response(
                200,
                json={
                    "hits": [
                        {
                            "id": 991,
                            "tags": "agriculture drone",
                            "user": "AeroCam",
                            "pageURL": "https://pixabay.com/videos/id-991/",
                            "duration": 2,
                            "videos": {
                                "medium": {
                                    "url": "https://cdn.example/stock_991.mp4",
                                    "width": 1280,
                                    "height": 720,
                                    "size": sample_clip.stat().st_size,
                                    "thumbnail": "https://cdn.example/thumb.jpg",
                                }
                            },
                        }
                    ]
                },
            )
        if "pixabay.com/api/" in url:
            return httpx.Response(200, json={"hits": []})
        if "commons.wikimedia.org" in url:
            return httpx.Response(
                200,
                json={
                    "query": {
                        "pages": {
                            "42": {
                                "title": "File:Field.jpg",
                                "imageinfo": [
                                    {
                                        "mime": "image/jpeg",
                                        "url": "https://upload.wikimedia.org/field.jpg",
                                        "thumburl": "https://upload.wikimedia.org/thumb/field.jpg",
                                        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Field.jpg",
                                        "width": 1200,
                                        "height": 800,
                                        "size": 10000,
                                        "extmetadata": {
                                            "LicenseShortName": {"value": "CC BY 4.0"},
                                            "Artist": {"value": "Jane Doe"},
                                        },
                                    }
                                ],
                            }
                        }
                    }
                },
            )
        if "stock_991.mp4" in url:
            return httpx.Response(
                200,
                content=sample_clip.read_bytes(),
                headers={"content-type": "video/mp4"},
            )
        return httpx.Response(404)

    mock_http = httpx.Client(transport=httpx.MockTransport(stock_transport))

    with build_client() as client:
        pid = client.post("/api/v1/projects", json={"name": "Stock Test"}).json()["id"]
        prov_resp = client.get("/api/v1/stock/providers")
        assert prov_resp.status_code == 200
        assert any(p["provider"] == "wikimedia_commons" and p["configured"] for p in prov_resp.json())

        with (
            patch("app.services.stock.base.httpx.Client") as m_base_http,
            patch("app.services.stock.discovery_service.httpx.Client") as m_dl_http,
            patch("app.services.stock.base.get_settings") as m_set,
        ):
            m_set.return_value = SimpleNamespace(
                PIXABAY_API_KEY="test_pb_key",
                PEXELS_API_KEY="",
                WIKIMEDIA_USER_AGENT="ClipGeminiTest/1.0",
            )
            m_base_http.return_value.__enter__.return_value = mock_http
            m_dl_http.return_value.__enter__.return_value = mock_http

            svc = StockMediaDiscoveryService()
            sres = svc.search(query="agriculture drone", limit=5)
            assert len(sres.results) >= 2
            assert any(r.provider == "pixabay" for r in sres.results)
            assert any(r.provider == "wikimedia_commons" for r in sres.results)

            # Cached second search
            sres2 = svc.search(query="agriculture drone", limit=5)
            assert sres2.cached is True

            # Select and persist in StorageProvider + StockMediaRecord
            pb_candidate = next(r for r in sres.results if r.provider == "pixabay")
            with SessionLocal() as db:
                asset, rec = svc.select_and_download(
                    db=db,
                    project_id=pid,
                    candidate=pb_candidate,
                    storage=storage,
                )
                assert asset.asset_role == "stock_media"
                assert rec.provider == "pixabay"
                assert rec.creator == "AeroCam"

                credits = svc.get_credits_manifest(db, pid)
                assert credits.total_external_assets == 1
                assert credits.credits[0].license_name == "Pixabay Content License"


def test_creative_director_and_ffmpeg_enhanced_effects(env_ctx):
    build_client, SessionLocal, storage, tmp_path = env_ctx
    c1 = _make_video(tmp_path / "c1.mp4", color="red", dur=2.0, with_audio=True)
    c2 = _make_video(tmp_path / "c2.mp4", color="blue", dur=2.0, with_audio=True)

    with build_client() as client:
        pid = client.post("/api/v1/projects", json={"name": "Director Render"}).json()["id"]
        with c1.open("rb") as f:
            a1 = client.post(
                f"/api/v1/projects/{pid}/assets?asset_role=raw_footage",
                files={"file": ("c1.mp4", f, "video/mp4")},
            ).json()
        with c2.open("rb") as f:
            a2 = client.post(
                f"/api/v1/projects/{pid}/assets?asset_role=b_roll",
                files={"file": ("c2.mp4", f, "video/mp4")},
            ).json()

        with SessionLocal() as db:
            fake_ai_out = _CreativeDirectorGeminiOutput(
                plan_summary="Punchy push-in hook into whip_pan B-roll with bold headline.",
                opening_strategy="Immediate red opener with push-in motion.",
                ending_strategy="Smooth resolution.",
                segments=[
                    _DirectorSegmentDecision(
                        asset_id=a1["id"],
                        source_start_sec=0.0,
                        source_end_sec=1.5,
                        motion_effect="push_in",
                        motion_intensity=0.5,
                        transition_type="whip_pan",
                        transition_duration_seconds=0.35,
                        rationale="Strong opening hook",
                    ),
                    _DirectorSegmentDecision(
                        asset_id=a2["id"],
                        source_start_sec=0.0,
                        source_end_sec=1.5,
                        motion_effect="zoom_out",
                        transition_type="cut",
                        rationale="Payoff shot",
                    ),
                ],
                text_overlays=[
                    _DirectorTextDecision(
                        text="BIG HOOK",
                        start_time=0.0,
                        end_time=1.3,
                        text_role="headline",
                        position="top",
                        entry_animation="pop",
                    )
                ],
            )
            with patch.object(
                AICreativeDirector,
                "_call_gemini_director",
                return_value=fake_ai_out,
            ):
                dir_res = AICreativeDirector().generate_plan(
                    db=db,
                    project_id=pid,
                    request=CreativeDirectorRequest(
                        prompt="Make a crisp punchy reel",
                        mode="guided",
                        aspect_ratio="9:16",
                        target_duration_seconds=4.0,
                    ),
                    storage=storage,
                )
                assert len(dir_res.plan.plan.clips) == 2
                assert dir_res.plan.plan.clips[0].motion.effect == "push_in"
                assert dir_res.plan.plan.clips[0].transition.type == "whip_pan"

                # Render end-to-end with FFmpegRenderer and inspect with FFprobe
                out_mp4 = tmp_path / "final_director.mp4"
                asset_paths = {
                    a1["id"]: storage.get_file_path(db.get(MediaAsset, a1["id"]).storage_key),
                    a2["id"]: storage.get_file_path(db.get(MediaAsset, a2["id"]).storage_key),
                }
                rendered = FFmpegRenderer().render(
                    dir_res.plan.plan,
                    asset_paths,
                    out_mp4,
                )
                assert rendered.is_file()
                meta = FFmpegVideoAnalyzer().probe_metadata(rendered)
                assert meta["width"] == 1080
                assert meta["height"] == 1920
                assert meta["duration_seconds"] > 2.0

                # ProjectContextBuilder includes stock_media_provenance & reference_style_profile
                ctx = ProjectContextBuilder().build_context(db, pid)
                assert hasattr(ctx, "reference_style_profile")
                assert hasattr(ctx, "stock_media_provenance")

                # MCP Companion workspace isolation
                mcp = ClipGeminiMCPCompanion(pid, session_factory=SessionLocal)
                src_list = mcp.call_tool("list_source_videos")
                assert len(src_list["assets"]) == 2
                with pytest.raises(PermissionError):
                    mcp.call_tool("nonexistent_dangerous_tool")
                with pytest.raises(PermissionError):
                    mcp.call_tool("inspect_media", {"asset_id": "other-project-asset-id"})
