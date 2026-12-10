"""
Sandboxed Local ClipGemini MCP Companion (Stdio JSON-RPC 2.0)

Strictly scoped to a single authorized project via CLIPGEMINI_PROJECT_ID.
Does NOT grant unrestricted filesystem access, store credentials, or read browser cookies.
Usage:
    CLIPGEMINI_PROJECT_ID=<uuid> python -m app.mcp_companion.server
"""

import json
import os
import sys
from typing import Any

from app.database.session import SessionLocal
from app.models.media_asset import MediaAsset
from app.models.render_job import RenderJob
from app.rendering.qc_service import RenderQCService
from app.rendering.validator import RenderValidator
from app.schemas.editing_plan import EditingPlanDocument, EditingPlanSaveRequest
from app.schemas.render_job import RenderJobCreateRequest
from app.services import asset_service, editing_plan_service, render_job_service
from app.services.ai.project_context_builder import ProjectContextBuilder
from app.services.ai.reference_reel_analyzer import ReferenceReelAnalyzer
from app.services.stock.discovery_service import StockMediaDiscoveryService
from app.services.storage.factory import get_storage_provider

ALLOWLISTED_TOOLS: dict[str, str] = {
    "get_project_context": "Get full persistent project brief, catalogue, reference summary, and timeline.",
    "list_source_videos": "List uploaded source videos and images (excluding style reference reel).",
    "get_reference_profile": "Get analyzed ReferenceStyleProfile for the project.",
    "search_stock_assets": "Search enabled official stock providers for licensed B-roll.",
    "inspect_media": "Inspect metadata of a specific asset belonging to the scoped project.",
    "get_editing_plan": "Retrieve latest canonical EditingPlanDocument revision.",
    "propose_timeline_changes": "Save a schema-validated manual/agent revision of EditingPlanDocument.",
    "validate_editing_plan": "Run RenderValidator checks on the active editing plan.",
    "render_preview": "Queue a fast draft render job for the active editing plan.",
    "render_final_export": "Queue a full-resolution MP4 render job for the active editing plan.",
    "verify_render_qc": "Run FFprobe/FFmpeg QA checks and extract representative frames for a completed render job.",
}


class ClipGeminiMCPCompanion:
    """Explicit allowlisted tool dispatcher sandboxed to a single ClipGemini project."""

    def __init__(self, scoped_project_id: str, session_factory: Any | None = None) -> None:
        if not scoped_project_id.strip():
            raise ValueError("CLIPGEMINI_PROJECT_ID must be set to scope MCP access.")
        self.project_id = scoped_project_id.strip()
        self._session_factory = session_factory or SessionLocal

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        if name not in ALLOWLISTED_TOOLS:
            raise PermissionError(f"Tool '{name}' is not in the ClipGemini MCP allowlist.")
        args = arguments or {}
        db = self._session_factory()
        try:
            if name == "get_project_context":
                snap = ProjectContextBuilder().build_context(db, self.project_id)
                return snap.model_dump(mode="json")

            if name == "list_source_videos":
                assets = asset_service.list_project_assets(db, self.project_id)
                return {
                    "assets": [
                        {
                            "id": a.id,
                            "filename": a.original_filename,
                            "asset_role": a.asset_role,
                            "duration_seconds": a.duration_seconds,
                            "resolution": f"{a.width}x{a.height}" if a.width and a.height else None,
                        }
                        for a in assets
                        if (a.asset_role or "other") != "reference_reel"
                    ]
                }

            if name == "get_reference_profile":
                status = ReferenceReelAnalyzer().get_reference_status(db, self.project_id)
                return status.model_dump(mode="json")

            if name == "search_stock_assets":
                res = StockMediaDiscoveryService().search(
                    query=str(args.get("query") or ""),
                    media_type=str(args.get("media_type") or "all"),
                    orientation=str(args.get("orientation") or "all"),
                    limit=min(10, int(args.get("limit") or 6)),
                )
                return res.model_dump(mode="json")

            if name == "inspect_media":
                aid = str(args.get("asset_id") or "")
                asset = db.get(MediaAsset, aid)
                if asset is None or asset.project_id != self.project_id:
                    raise PermissionError("Asset not found within scoped project workspace.")
                return {
                    "id": asset.id,
                    "filename": asset.original_filename,
                    "content_type": asset.content_type,
                    "asset_role": asset.asset_role,
                    "duration_seconds": asset.duration_seconds,
                    "metadata": asset.metadata_json or {},
                }

            if name == "get_editing_plan":
                plans = editing_plan_service.list_project_plans(db, self.project_id)
                plan = plans[0] if plans else None
                return {
                    "version": plan.version if plan else None,
                    "plan_json": plan.plan_json if plan else None,
                }

            if name == "propose_timeline_changes":
                doc = EditingPlanDocument.model_validate(args["plan"])
                saved = editing_plan_service.save_manual_plan_revision(
                    db=db,
                    project_id=self.project_id,
                    payload=EditingPlanSaveRequest(
                        plan=doc,
                        change_summary="Proposed via ClipGemini MCP companion",
                    ),
                )
                return {"saved_version": saved.version, "plan_id": saved.id}

            if name == "validate_editing_plan":
                plans = editing_plan_service.list_project_plans(db, self.project_id)
                plan = plans[0] if plans else None
                if not plan:
                    return {"valid": False, "error": "No active editing plan."}
                doc = EditingPlanDocument.model_validate(plan.plan_json)
                storage = get_storage_provider()
                assets = {a.id: a for a in asset_service.list_project_assets(db, self.project_id)}
                paths = {aid: storage.get_file_path(a.storage_key) for aid, a in assets.items()}
                RenderValidator().validate(
                    plan=doc,
                    project_id=self.project_id,
                    assets_by_id=assets,
                    asset_paths=paths,
                    storage_root=storage.temp_dir.parent,
                )
                return {"valid": True, "version": plan.version}

            if name in ("render_preview", "render_final_export"):
                quality = "preview" if name == "render_preview" else "high"
                plans = editing_plan_service.list_project_plans(db, self.project_id)
                plan = plans[0] if plans else None
                job = render_job_service.create_render_job(
                    db=db,
                    project_id=self.project_id,
                    payload=RenderJobCreateRequest(
                        editing_plan_id=plan.id if plan else None,
                        quality_preset=quality,
                    ),
                )
                return {"render_job_id": job.id, "status": job.status}

            if name == "verify_render_qc":
                job_id = str(args.get("render_job_id") or "")
                job = db.get(RenderJob, job_id)
                if job is None or job.project_id != self.project_id or not job.output_storage_key:
                    raise PermissionError("Render job not accessible or has no output in scoped project.")
                storage = get_storage_provider()
                mp4_path = storage.get_file_path(job.output_storage_key)
                qc_work = storage.allocate_temp_path(f"qc/{job.id}/placeholder").parent
                report = RenderQCService().verify_and_extract_frames(
                    video_path=mp4_path,
                    expected_width=job.output_width,
                    expected_height=job.output_height,
                    work_dir=qc_work,
                    num_frames=4,
                )
                return report.model_dump(mode="json")

            raise PermissionError(f"Unhandled tool '{name}'.")
        finally:
            db.close()


def main() -> None:
    project_id = os.getenv("CLIPGEMINI_PROJECT_ID", "").strip()
    if not project_id:
        sys.stderr.write("CLIPGEMINI_PROJECT_ID is required.\n")
        sys.exit(2)
    companion = ClipGeminiMCPCompanion(project_id)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        req_id = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}
        try:
            if method == "tools/list":
                result = {
                    "tools": [
                        {"name": k, "description": v} for k, v in ALLOWLISTED_TOOLS.items()
                    ]
                }
            elif method == "tools/call":
                result = companion.call_tool(
                    params.get("name", ""), params.get("arguments") or {}
                )
            else:
                result = {"status": "ok", "capabilities": {"tools": {}}}
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": result}) + "\n")
        except Exception as exc:
            sys.stdout.write(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32000, "message": str(exc)},
                    }
                )
                + "\n"
            )
        sys.stdout.flush()


if __name__ == "__main__":
    main()
