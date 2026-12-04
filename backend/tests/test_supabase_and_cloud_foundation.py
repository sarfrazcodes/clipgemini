import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.exceptions import AppException
from app.database.session import Base, get_db, normalize_database_url
from app.main import app
from app.models.github_repo import GitHubRepositoryReference
from app.models.media_asset import MediaAsset
from app.models.project import Project
from app.models.transcription import Transcription, TranscriptionStatus
from app.models.video_analysis import AnalysisStatus, VideoAnalysis
from app.schemas.asset_request import StudioAssetRequestCreate
from app.services.ai.auto_reel_service import AutoCreateReelRequest, AutoReelService
from app.services.ai.github_repo_analyzer import (
    GitHubRepoAnalyzer,
    ProductUnderstandingBrief,
    _EXCLUDED_SEGMENTS,
)
from app.services.ai.project_context_builder import ProjectContextBuilder
from app.services.asset_request_service import (
    create_asset_request,
    fulfill_asset_request,
    list_asset_requests,
    skip_asset_request,
)
from app.services.audio.elevenlabs_tts_service import ElevenLabsTTSService
from app.services.storage.base import StorageCategory
from app.services.storage.supabase_storage import SupabaseStorageProvider
from scripts.migrate_to_supabase import sha256_file


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db_session):
    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


def test_normalize_database_url_and_free_tier_cap():
    assert normalize_database_url("sqlite:///./clipgemini.db") == "sqlite:///./clipgemini.db"
    pg1 = normalize_database_url("postgres://user:pass@db.example.supabase.co:5432/postgres")
    assert pg1.startswith("postgresql+psycopg://")
    assert "sslmode=require" in pg1

    pg2 = normalize_database_url(
        "postgresql://user:pass@db.example.supabase.co:5432/postgres?sslmode=disable"
    )
    assert pg2.startswith("postgresql+psycopg://")
    assert "sslmode=disable" in pg2

    s = Settings(STORAGE_BACKEND="supabase", MAX_VIDEO_SIZE_MB=250)
    assert s.max_video_size_bytes == 50 * 1024 * 1024


def test_supabase_storage_provider_mocked(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and "/object/sign/" in str(request.url):
            return httpx.Response(
                200,
                json={"signedURL": "/object/sign/clipgemini-originals/originals/proj/small.mp4?token=abc"},
            )
        if request.method == "POST":
            return httpx.Response(200, json={"Key": "clipgemini-originals/originals/proj/small.mp4"})
        if request.method == "DELETE":
            return httpx.Response(200, json={})
        if request.method == "GET":
            return httpx.Response(200, content=b"video-bytes")
        return httpx.Response(404)

    mock_http_client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://xyz.supabase.co")
    provider = SupabaseStorageProvider(
        supabase_url="https://xyz.supabase.co",
        secret_key="sb_secret_test",
        local_temp_root=tmp_path,
    )
    with patch("app.services.storage.supabase_storage.httpx.Client") as mock_client_cls:
        mock_client_cls.return_value.__enter__.return_value = mock_http_client
        saved_key = provider.save_file(StorageCategory.UPLOADS, "proj/small.mp4", b"hello-world")
        assert saved_key == "clipgemini-originals:originals/proj/small.mp4"

        signed = provider.get_signed_url(saved_key, ttl_seconds=120)
        assert "token=abc" in signed

        provider.delete_file(saved_key)


def test_supabase_storage_requires_credentials(tmp_path: Path):
    with pytest.raises(AppException):
        SupabaseStorageProvider(supabase_url="", secret_key="", local_temp_root=tmp_path)


def test_migration_manifest_idempotency(tmp_path: Path):
    sample = tmp_path / "clip.mp4"
    sample.write_bytes(b"abc123")
    digest = sha256_file(sample)
    assert len(digest) == 64

    manifest_path = tmp_path / "migration_manifest.json"
    manifest = {"objects": {"originals:clip.mp4": {"sha256": digest, "size_bytes": 6}}}
    manifest_path.write_text(json.dumps(manifest))

    reloaded = json.loads(manifest_path.read_text())
    assert reloaded["objects"]["originals:clip.mp4"]["sha256"] == digest


def test_asset_requests_suggestions_and_context_builder(db_session, client):
    proj = Project(name="Cloud Promo", description="Test project")
    db_session.add(proj)
    db_session.commit()

    req = create_asset_request(
        db_session,
        proj.id,
        StudioAssetRequestCreate(
            requested_media_type="audio",
            requested_asset_role="soundtrack",
            title="Upload background music",
            reason="Beat sync needs an audio track",
            required_or_optional="optional",
        ),
    )
    assert len(list_asset_requests(db_session, proj.id)) == 1

    asset = MediaAsset(
        project_id=proj.id,
        original_filename="beat.mp3",
        content_type="audio/mpeg",
        file_size_bytes=2048,
        storage_key="beat.mp3",
        asset_role="soundtrack",
    )
    db_session.add(asset)
    db_session.commit()

    gh_ref = GitHubRepositoryReference(
        project_id=proj.id,
        repo_url="https://github.com/acme/clipper",
        owner="acme",
        repo_name="clipper",
        analysis_status="completed",
        analysis_json={"product_name": "Clipper", "tagline": "Fast edits"},
    )
    db_session.add(gh_ref)
    db_session.commit()

    snap = ProjectContextBuilder().build_context(db_session, proj.id)
    assert len(snap.asset_requests) == 1
    assert snap.github_product_brief.get("product_name") == "Clipper"

    fulfilled = fulfill_asset_request(db_session, req.id, [asset.id])
    assert fulfilled.status == "fulfilled"

    req2 = create_asset_request(
        db_session,
        proj.id,
        StudioAssetRequestCreate(
            requested_media_type="image",
            requested_asset_role="brand_logo",
            title="Upload brand logo",
            reason="For outro watermark",
        ),
    )
    skipped = skip_asset_request(db_session, req2.id)
    assert skipped.status == "skipped"

    resp = client.get(f"/api/v1/projects/{proj.id}/copilot/suggestions")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["suggestions"]) >= 1

    health_resp = client.get("/api/health/storage")
    assert health_resp.status_code == 200
    assert "max_single_file_mb" in health_resp.json()


def test_github_repo_analyzer_public_and_private(db_session):
    analyzer = GitHubRepoAnalyzer()
    owner, repo = analyzer.parse_repo_url("https://github.com/octocat/Hello-World")
    assert (owner, repo) == ("octocat", "Hello-World")
    assert ".env" in _EXCLUDED_SEGMENTS

    proj = Project(name="GH Demo", description="Repo test")
    db_session.add(proj)
    db_session.commit()

    def private_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    private_client = httpx.Client(transport=httpx.MockTransport(private_handler))
    with patch("app.services.ai.github_repo_analyzer.httpx.Client") as mock_client_cls:
        mock_client_cls.return_value.__enter__.return_value = private_client
        with pytest.raises(AppException):
            analyzer.analyze_repository(db_session, proj.id, "https://github.com/acme/private-repo")

    def public_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/repos/acme/awesome"):
            return httpx.Response(
                200,
                json={
                    "private": False,
                    "default_branch": "main",
                    "description": "AI video tool",
                    "language": "Python",
                    "topics": ["video", "ai"],
                },
            )
        if "/commits/main" in url:
            return httpx.Response(200, json={"sha": "deadbeef1234"})
        if "/git/trees/main" in url:
            return httpx.Response(
                200,
                json={
                    "tree": [
                        {"type": "blob", "path": "README.md", "size": 50},
                        {"type": "blob", "path": ".env", "size": 20},
                    ]
                },
            )
        if "raw.githubusercontent.com" in url:
            return httpx.Response(200, text="# Awesome\nFast video editing.")
        return httpx.Response(404)

    public_client = httpx.Client(transport=httpx.MockTransport(public_handler))
    with (
        patch("app.services.ai.github_repo_analyzer.httpx.Client") as mock_client_cls,
        patch.object(
            GitHubRepoAnalyzer,
            "_synthesize_product_brief",
            return_value=ProductUnderstandingBrief(
                product_name="awesome",
                product_purpose="Fast video editing",
                target_audience="Creators",
                main_features=["Beat sync"],
            ),
        ),
    ):
        mock_client_cls.return_value.__enter__.return_value = public_client
        ref = analyzer.analyze_repository(db_session, proj.id, "https://github.com/acme/awesome")
        assert ref.analysis_status == "completed"
        assert ref.analysis_json["product_name"] == "awesome"


def test_auto_reel_service_creates_plan_and_soundtrack_request(db_session):
    proj = Project(name="Auto Reel", description="3-min flow")
    db_session.add(proj)
    db_session.commit()

    vid = MediaAsset(
        project_id=proj.id,
        original_filename="clip1.mp4",
        content_type="video/mp4",
        file_size_bytes=4096,
        storage_key="clip1.mp4",
        duration_seconds=12.0,
        audio_codec="aac",
        asset_role="broll",
    )
    db_session.add(vid)
    db_session.commit()

    tr = Transcription(
        asset_id=vid.id,
        status=TranscriptionStatus.COMPLETED.value,
        detected_language="en",
        full_text="Hello world",
        words_json=[{"start": 0.0, "end": 1.0, "text": "Hello world"}],
    )
    db_session.add(tr)
    db_session.commit()

    va = VideoAnalysis(
        asset_id=vid.id,
        status=AnalysisStatus.COMPLETED.value,
        summary="Action clip",
        analysis_json={"scenes": [], "interesting_moments": []},
    )
    db_session.add(va)
    db_session.commit()

    mock_music = MagicMock()
    mock_music.analyze_asset.return_value = SimpleNamespace(is_reliable=False)
    mock_director = MagicMock()
    mock_director.generate_auto_edit_plan.return_value = SimpleNamespace(
        plan_id="plan-1",
        plan_version=1,
        selected_clips_count=1,
        estimated_duration_seconds=12.0,
        warnings=[],
        notices=[],
    )
    mock_storage = MagicMock()

    res = AutoReelService(
        music_service=mock_music,
        auto_edit_director=mock_director,
    ).auto_create_reel(
        db=db_session,
        project_id=proj.id,
        request=AutoCreateReelRequest(asset_id=vid.id),
        storage=mock_storage,
    )
    assert res.plan_id == "plan-1"
    reqs = list_asset_requests(db_session, proj.id)
    assert len(reqs) == 1
    assert reqs[0].requested_asset_role == "soundtrack"


def test_elevenlabs_tts_service_mocked(db_session, tmp_path: Path):
    proj = Project(name="TTS Project", description="Voiceover")
    db_session.add(proj)
    db_session.commit()

    def tts_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/v1/voices"):
            return httpx.Response(
                200,
                json={"voices": [{"voice_id": "v1", "name": "Rachel", "category": "premade"}]},
            )
        if request.method == "POST" and "/v1/text-to-speech/" in request.url.path:
            return httpx.Response(200, content=b"ID3-FAKE-MP3-DATA")
        return httpx.Response(404)

    mock_http_client = httpx.Client(transport=httpx.MockTransport(tts_handler))
    mock_storage = MagicMock()
    mock_storage.allocate_temp_path.return_value = tmp_path / "narration.mp3"
    mock_storage.promote_temp_file.return_value = f"clipgemini-derived:derived/tts/{proj.id}/narration.mp3"

    with (
        patch("app.services.audio.elevenlabs_tts_service.httpx.Client") as mock_client_cls,
        patch("app.services.audio.elevenlabs_tts_service.get_settings") as mock_settings,
        patch(
            "app.services.audio.elevenlabs_tts_service.FFmpegVideoAnalyzer.probe_any_media",
            return_value={"duration_seconds": 3.5},
        ),
    ):
        mock_settings.return_value = SimpleNamespace(
            ELEVENLABS_API_KEY="sk_test_key",
            ELEVENLABS_TTS_VOICE_ID="",
            ELEVENLABS_TTS_MODEL_ID="eleven_multilingual_v2",
            ELEVENLABS_TIMEOUT_SECONDS=30,
        )
        mock_client_cls.return_value.__enter__.return_value = mock_http_client

        tts = ElevenLabsTTSService()
        voices = tts.list_voices()
        assert len(voices) == 1
        assert voices[0]["voice_id"] == "v1"

        asset = tts.generate_narration(
            db=db_session,
            project_id=proj.id,
            script_text="Introducing ClipGemini AI video studio.",
            voice_id="v1",
            storage=mock_storage,
        )
        assert asset.asset_role == "narration"
        assert asset.duration_seconds == 3.5
