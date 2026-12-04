from pathlib import Path
from unittest.mock import patch
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database.session import Base, get_db
from app.main import app
from app.models.editing_plan import EditingPlan, PlanGenerationStatus
from app.models.media_asset import MediaAsset
from app.models.project import Project
from app.schemas.copilot import CopilotOperation
from app.schemas.editing_plan import (
    CaptionItemSpec,
    EditingPlanDocument,
    TimelineClipSpec,
)
from app.services.ai.copilot_service import CopilotService
from app.services.ai.project_context_builder import (
    BRAND_PROMO_SYSTEM_INSTRUCTION,
    VIRAL_REEL_SYSTEM_INSTRUCTION,
    ProjectContextBuilder,
)
from app.services.storage.factory import get_storage_provider
from app.services.storage.local import LocalStorageProvider
from app.services.studio_conversation_service import append_studio_message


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
        yield TestingSessionLocal, storage, TestClient(app)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_creative_brief_modes_and_project_isolation(test_env):
    _SessionLocal, _storage, client = test_env

    # 1. Create Brand Promo & Viral Reel projects
    p_brand = client.post("/api/v1/projects", json={"name": "Acme Launch"}).json()
    p_viral = client.post("/api/v1/projects", json={"name": "Tokyo Reel"}).json()

    r_mode = client.patch(
        f"/api/v1/projects/{p_brand['id']}/creative-mode",
        json={"creative_mode": "brand_promo"},
    )
    assert r_mode.status_code == 200
    assert r_mode.json()["creative_mode"] == "brand_promo"

    # 2. Save and reload Brand Promo brief
    r_put = client.put(
        f"/api/v1/projects/{p_brand['id']}/creative-brief",
        json={
            "brand_name": "Acme",
            "product_name": "Acme Widget",
            "product_description": "Fastest widget on earth",
            "target_audience": "Founders",
            "product_benefits": ["10x faster", "Zero setup"],
            "call_to_action": "Start free trial",
            "desired_duration": 30.0,
        },
    )
    assert r_put.status_code == 200
    r_get = client.get(f"/api/v1/projects/{p_brand['id']}/creative-brief")
    assert r_get.status_code == 200
    assert r_get.json()["brand_name"] == "Acme"
    assert r_get.json()["product_benefits"] == ["10x faster", "Zero setup"]

    # 3. Project isolation: Viral Reel brief remains viral_reel with null brand fields
    r_viral = client.get(f"/api/v1/projects/{p_viral['id']}/creative-brief")
    assert r_viral.status_code == 200
    assert r_viral.json()["creative_mode"] == "viral_reel"
    assert r_viral.json()["brand_name"] is None

    # 4. Change creative mode preserves brief
    r_switch = client.patch(
        f"/api/v1/projects/{p_brand['id']}/creative-mode",
        json={"creative_mode": "viral_reel"},
    )
    assert r_switch.status_code == 200
    assert r_switch.json()["creative_mode"] == "viral_reel"
    assert r_switch.json()["brand_name"] == "Acme"


def test_per_media_limits_asset_roles_and_100_image_catalogue(test_env):
    SessionLocal, _storage, client = test_env
    settings = get_settings()
    assert settings.MAX_VIDEOS_PER_PROJECT == 20
    assert settings.MAX_IMAGES_PER_PROJECT == 100
    assert settings.MAX_AUDIO_PER_PROJECT == 10
    assert settings.MAX_PROJECT_STORAGE_MB == 500

    db = SessionLocal()
    proj = Project(id=str(uuid.uuid4()), name="LargeBrandPromo")
    db.add(proj)
    db.commit()

    # Seed 100 images in DB
    first_img_id = ""
    for i in range(100):
        aid = str(uuid.uuid4())
        if i == 0:
            first_img_id = aid
        db.add(
            MediaAsset(
                id=aid,
                project_id=proj.id,
                original_filename=f"product_{i:03d}.png",
                storage_key=f"uploads/{aid}.png",
                content_type="image/png",
                file_size_bytes=1024,
                width=800,
                height=600,
                asset_role="product_image" if i < 5 else "other",
            )
        )
    db.commit()

    # Update asset role via API
    r_role = client.patch(
        f"/api/v1/assets/{first_img_id}/role",
        json={"asset_role": "brand_logo"},
    )
    assert r_role.status_code == 200
    assert r_role.json()["asset_role"] == "brand_logo"

    # Searchable catalogue
    r_cat = client.get(
        f"/api/v1/projects/{proj.id}/assets/catalogue?asset_role=brand_logo"
    )
    assert r_cat.status_code == 200
    assert r_cat.json()["total_count"] == 1
    assert r_cat.json()["counts_by_type"]["image"] == 100

    # ProjectContextBuilder bounds catalogue in prompt to <= 35 while keeping total_assets=100
    ctx = ProjectContextBuilder().build_context(db, proj.id)
    assert ctx.asset_catalogue_summary["total_assets"] == 100
    assert len(ctx.asset_catalogue) <= 35
    assert ctx.asset_catalogue[0]["asset_role"] == "brand_logo"

    # 101st image upload hits MAX_IMAGES_PER_PROJECT=100 limit
    r_over = client.post(
        f"/api/v1/projects/{proj.id}/assets",
        files={"file": ("extra.png", b"fake-png-bytes", "image/png")},
    )
    assert r_over.status_code == 400
    assert r_over.json()["error"]["code"] == "project_limit_reached"
    db.close()


def test_conversation_persistence_summarization_context_and_manual_preservation(test_env):
    SessionLocal, _storage, client = test_env
    db = SessionLocal()
    proj = Project(id=str(uuid.uuid4()), name="MemoryProj")
    db.add(proj)

    asset_id = str(uuid.uuid4())
    db.add(
        MediaAsset(
            id=asset_id,
            project_id=proj.id,
            original_filename="clip.mp4",
            storage_key="uploads/clip.mp4",
            content_type="video/mp4",
            file_size_bytes=5000,
            duration_seconds=8.0,
            width=1080,
            height=1920,
            asset_role="raw_footage",
        )
    )
    plan_doc = EditingPlanDocument(
        project_id=proj.id,
        aspect_ratio="9:16",
        width=1080,
        height=1920,
        estimated_duration_seconds=5.0,
        clips=[
            TimelineClipSpec(
                id="clip_manual_1",
                sequence_index=0,
                asset_id=asset_id,
                original_filename="clip.mp4",
                source_start_sec=0.0,
                source_end_sec=5.0,
                clip_duration_seconds=5.0,
            )
        ],
        captions=[
            CaptionItemSpec(
                caption_id="cap_manual_1",
                text="User edited caption",
                start_time=0.5,
                end_time=2.5,
                manually_edited=True,
            )
        ],
    )
    db.add(
        EditingPlan(
            project_id=proj.id,
            version=1,
            prompt="Initial",
            editing_style="viral",
            aspect_ratio="9:16",
            target_duration_seconds=15.0,
            status=PlanGenerationStatus.COMPLETED.value,
            stage="completed",
            progress_percent=100,
            plan_json=plan_doc.model_dump(mode="json"),
            is_active=True,
        )
    )
    db.commit()

    # 1. Verify mode-specific system instructions & context fingerprinting
    ctx1 = ProjectContextBuilder().build_context(db, proj.id)
    assert ctx1.context_version == "1.0"
    assert ctx1.system_instruction == VIRAL_REEL_SYSTEM_INSTRUCTION
    assert len(ctx1.editing_state["manually_edited_captions"]) == 1
    fp1 = ctx1.context_fingerprint

    client.patch(
        f"/api/v1/projects/{proj.id}/creative-mode",
        json={"creative_mode": "brand_promo"},
    )
    ctx2 = ProjectContextBuilder().build_context(db, proj.id)
    assert ctx2.system_instruction == BRAND_PROMO_SYSTEM_INSTRUCTION
    assert ctx2.context_fingerprint != fp1

    # 2. Copilot uses ProjectContextBuilder, preserves manual captions & prevents duplicates
    with patch.object(
        CopilotService,
        "propose_operations",
        return_value=(
            "Updated aspect ratio to 16:9.",
            [CopilotOperation(op="set_aspect_ratio", aspect_ratio="16:9")],
        ),
    ):
        r1 = client.post(
            f"/api/v1/projects/{proj.id}/copilot",
            json={"message": "Switch to 16:9", "client_request_id": "req-abc"},
        )
        r2 = client.post(
            f"/api/v1/projects/{proj.id}/copilot",
            json={"message": "Switch to 16:9", "client_request_id": "req-abc"},
        )
    assert r1.status_code == 200
    assert r2.status_code == 200
    # Manual caption & clip preserved across Copilot revision
    updated_plan = r1.json()["plan"]["plan"]
    assert updated_plan["aspect_ratio"] == "16:9"
    assert updated_plan["clips"][0]["id"] == "clip_manual_1"
    assert updated_plan["captions"][0]["text"] == "User edited caption"

    # 3. Conversation persistence + summarization when > 20 messages
    for i in range(22):
        append_studio_message(
            db,
            project_id=proj.id,
            role="user" if i % 2 == 0 else "assistant",
            content=f"Turn {i}: refine pacing",
        )
    r_conv = client.get(f"/api/v1/projects/{proj.id}/studio-conversation")
    assert r_conv.status_code == 200
    conv_data = r_conv.json()
    assert conv_data["summary_message_count"] > 0
    assert "Turn 0" in conv_data["context_summary"]
    assert len(conv_data["messages"]) >= 22

    # 4. Context summary endpoint
    r_ctx = client.get(f"/api/v1/projects/{proj.id}/context-summary")
    assert r_ctx.status_code == 200
    assert r_ctx.json()["editing_state"]["version"] == 2
    db.close()
