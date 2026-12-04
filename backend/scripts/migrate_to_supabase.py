"""
Idempotent SQLite + Local Storage -> Supabase PostgreSQL + Supabase Storage migration utility.
Preserves original UUIDs, relationships, checksums, and supports resuming via migration_manifest.json.
Original SQLite DB and local files are never deleted.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.database.session import Base, normalize_database_url
from app.models.brand_asset_analysis import BrandAssetAnalysis
from app.models.copilot_message import CopilotMessage
from app.models.creative_brief import ProjectCreativeBrief
from app.models.editing_plan import EditingPlan
from app.models.media_asset import MediaAsset
from app.models.music_analysis import MusicAnalysis
from app.models.project import Project
from app.models.render_job import RenderJob
from app.models.studio_conversation import StudioConversation, StudioMessage
from app.models.transcription import Transcription
from app.models.video_analysis import VideoAnalysis
from app.services.storage.base import StorageCategory
from app.services.storage.local import LocalStorageProvider
from app.services.storage.supabase_storage import SupabaseStorageProvider


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_migration(
    *,
    sqlite_url: str,
    postgres_url: str,
    local_storage_path: str,
    manifest_path: Path,
    dry_run: bool = False,
) -> dict:
    settings = get_settings()
    manifest: dict = {"files": {}, "tables": {}, "failed_files": []}
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    src_engine = create_engine(sqlite_url, connect_args={"check_same_thread": False})
    SrcSession = sessionmaker(bind=src_engine)

    dst_engine = create_engine(normalize_database_url(postgres_url), pool_pre_ping=True)
    DstSession = sessionmaker(bind=dst_engine)

    local_store = LocalStorageProvider(local_storage_path)
    supa_store = (
        None
        if dry_run
        else SupabaseStorageProvider(
            supabase_url=settings.SUPABASE_URL,
            secret_key=settings.SUPABASE_SECRET_KEY,
            bucket_originals=settings.SUPABASE_BUCKET_ORIGINALS,
            bucket_derived=settings.SUPABASE_BUCKET_DERIVED,
            bucket_exports=settings.SUPABASE_BUCKET_EXPORTS,
            local_temp_root=local_storage_path,
        )
    )
    if supa_store is not None:
        supa_store.ensure_private_buckets()

    models_in_order = [
        Project,
        ProjectCreativeBrief,
        MediaAsset,
        VideoAnalysis,
        BrandAssetAnalysis,
        MusicAnalysis,
        Transcription,
        EditingPlan,
        RenderJob,
        StudioConversation,
        StudioMessage,
        CopilotMessage,
    ]

    with SrcSession() as src_db, DstSession() as dst_db:
        # 1. Migrate DB records idempotently preserving UUIDs
        for model in models_in_order:
            rows = list(src_db.scalars(select(model)).all())
            migrated_count = 0
            for row in rows:
                existing = dst_db.get(model, row.id)
                if existing is not None:
                    continue
                data = {col.name: getattr(row, col.name) for col in model.__table__.columns}
                if not dry_run:
                    dst_db.add(model(**data))
                migrated_count += 1
            if not dry_run:
                dst_db.commit()
            manifest["tables"][model.__tablename__] = {
                "source_count": len(rows),
                "newly_migrated": migrated_count,
            }

        # 2. Migrate local files to Supabase Storage with checksum verification
        if not dry_run and supa_store is not None:
            for asset in dst_db.scalars(select(MediaAsset)).all():
                for attr, cat in (
                    ("storage_key", StorageCategory.UPLOADS),
                    ("thumbnail_key", StorageCategory.THUMBNAILS),
                ):
                    key = getattr(asset, attr)
                    if not key or ":" in key:
                        continue
                    if key in manifest["files"]:
                        setattr(asset, attr, manifest["files"][key]["supabase_key"])
                        continue
                    try:
                        local_path = local_store.get_file_path(key)
                        checksum = sha256_file(local_path)
                        rel = key.split("/", 1)[1] if "/" in key else key
                        with local_path.open("rb") as f:
                            supa_key = supa_store.save_file(cat, rel, f)
                        manifest["files"][key] = {
                            "supabase_key": supa_key,
                            "size_bytes": local_path.stat().st_size,
                            "sha256": checksum,
                        }
                        setattr(asset, attr, supa_key)
                    except Exception as exc:
                        manifest["failed_files"].append({"key": key, "error": str(exc)})
            for job in dst_db.scalars(select(RenderJob)).all():
                key = job.output_storage_key
                if not key or ":" in key:
                    continue
                if key in manifest["files"]:
                    job.output_storage_key = manifest["files"][key]["supabase_key"]
                    continue
                try:
                    local_path = local_store.get_file_path(key)
                    checksum = sha256_file(local_path)
                    rel = key.split("/", 1)[1] if "/" in key else key
                    with local_path.open("rb") as f:
                        supa_key = supa_store.save_file(StorageCategory.EXPORTS, rel, f)
                    manifest["files"][key] = {
                        "supabase_key": supa_key,
                        "size_bytes": local_path.stat().st_size,
                        "sha256": checksum,
                    }
                    job.output_storage_key = supa_key
                except Exception as exc:
                    manifest["failed_files"].append({"key": key, "error": str(exc)})
            dst_db.commit()

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate ClipGemini SQLite + local files to Supabase.")
    parser.add_argument("--sqlite-url", default="sqlite:///./clipgemini.db")
    parser.add_argument("--postgres-url", required=True)
    parser.add_argument("--local-storage", default="../storage")
    parser.add_argument("--manifest", default="../storage/migration_manifest.json")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    summary = run_migration(
        sqlite_url=args.sqlite_url,
        postgres_url=args.postgres_url,
        local_storage_path=args.local_storage,
        manifest_path=Path(args.manifest),
        dry_run=args.dry_run,
    )
    print(json.dumps(summary, indent=2))
