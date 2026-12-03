from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.database.session import Base, get_db
from app.main import create_app
import app.models  # noqa: F401


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "test_clipgemini.db"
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

    def override_get_db():
        db: Session = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    engine.dispose()


def test_create_and_list_projects(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/projects",
        json={"name": "  Launch Teaser  ", "description": "60s product cut"},
    )
    assert resp.status_code == 201
    created = resp.json()
    assert created["name"] == "Launch Teaser"
    assert created["description"] == "60s product cut"
    assert created["status"] == "draft"
    assert "id" in created

    list_resp = client.get("/api/v1/projects")
    assert list_resp.status_code == 200
    items = list_resp.json()
    assert len(items) == 1
    assert items[0]["id"] == created["id"]


def test_retrieve_project_and_persistence(client: TestClient) -> None:
    created = client.post(
        "/api/v1/projects",
        json={"name": "Podcast Highlights"},
    ).json()

    get_resp = client.get(f"/api/v1/projects/{created['id']}")
    assert get_resp.status_code == 200
    fetched = get_resp.json()
    assert fetched["name"] == "Podcast Highlights"
    assert fetched["description"] is None


def test_update_project(client: TestClient) -> None:
    created = client.post(
        "/api/v1/projects",
        json={"name": "Initial Name"},
    ).json()

    patch_resp = client.patch(
        f"/api/v1/projects/{created['id']}",
        json={
            "name": "Renamed Cut",
            "description": "Updated brief",
            "status": "processing",
        },
    )
    assert patch_resp.status_code == 200
    updated = patch_resp.json()
    assert updated["name"] == "Renamed Cut"
    assert updated["description"] == "Updated brief"
    assert updated["status"] == "processing"


def test_delete_project_and_retrieve_deleted(client: TestClient) -> None:
    created = client.post(
        "/api/v1/projects",
        json={"name": "Temporary Cut"},
    ).json()

    del_resp = client.delete(f"/api/v1/projects/{created['id']}")
    assert del_resp.status_code == 204

    get_resp = client.get(f"/api/v1/projects/{created['id']}")
    assert get_resp.status_code == 404
    assert get_resp.json()["error"]["code"] == "not_found"


def test_invalid_project_creation_and_update(client: TestClient) -> None:
    empty_resp = client.post("/api/v1/projects", json={"name": "   "})
    assert empty_resp.status_code == 422

    missing_resp = client.get("/api/v1/projects/non-existent-id")
    assert missing_resp.status_code == 404

    created = client.post("/api/v1/projects", json={"name": "Valid"}).json()
    bad_status = client.patch(
        f"/api/v1/projects/{created['id']}",
        json={"status": "unknown_status"},
    )
    assert bad_status.status_code == 422
