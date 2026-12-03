# ClipGemini — System Architecture

## 1. Overall Architecture

ClipGemini follows a **modular monolith** architecture designed for fast local development on Windows 11 and clean migration to cloud infrastructure later.

```
+-----------------------+          HTTPS / REST          +----------------------------------+
|   Frontend (Next.js)  | <----------------------------> |       Backend API (FastAPI)      |
|  TypeScript, Tailwind |                                |  Auth-ready, Pydantic, Services  |
+-----------------------+                                +----------------------------------+
                                                                   |          |          |
                                           +-----------------------+          |          +----------------------+
                                           v                                  v                                 v
                               +-----------------------+          +-----------------------+         +-----------------------+
                               |  AI & Transcription   |          |   Database Layer      |         |   Storage Provider    |
                               | Gemini / ElevenLabs   |          | SQLAlchemy + Alembic  |         | Local FS / R2 / S3    |
                               +-----------------------+          +-----------------------+         +-----------------------+
                                           |                                                                    ^
                                           v (Validated EditingPlan JSON)                                       |
                               +-----------------------+          +-----------------------+                     |
                               |  Rendering Engine     | -------> |  Background Worker    | --------------------+
                               |  FFmpeg / FFprobe     |          | Local -> Redis Queue  |
                               +-----------------------+          +-----------------------+
```

### Core Architectural Boundaries

1. **Frontend (`frontend/`)**: Next.js App Router, TypeScript, Tailwind CSS, shadcn/ui, Lucide React, and Zustand (for editor state in later tasks). Never receives backend secrets.
2. **Backend API (`backend/app/api/`)**: FastAPI routes, request/response Pydantic schemas, centralized exception handling, and CORS restrictions.
3. **AI Intelligence Service (`backend/app/services/ai/`)**: Abstracted behind `AIIntelligenceProvider`. Generates structured `EditingPlanDocument` JSON. **Never executes shell commands.**
4. **Video Analysis Service (`backend/app/services/video/`)**: Abstracted behind `VideoAnalyzer` for FFprobe metadata extraction, OpenCV scene/frame analysis, and thumbnail generation.
5. **Transcription Service (`backend/app/services/transcription/`)**: Abstracted behind `TranscriptionProvider` for ElevenLabs Scribe integration.
6. **Editing-Plan Schema (`backend/app/schemas/editing_plan.py`)**: Renderer- and frontend-independent Pydantic contract (`EditingPlanDocument`).
7. **Video Rendering Engine (`backend/app/rendering/`)**: Abstracted behind `VideoRenderer`. Translates validated `EditingPlanDocument` instances into deterministic, allowlisted FFmpeg operations.
8. **Storage Service (`backend/app/services/storage/`)**: Abstracted behind `StorageProvider` (`LocalStorageProvider` locally, `S3StorageProvider` for Cloudflare R2 / AWS S3).
9. **Database Layer (`backend/app/database/`, `backend/app/models/`)**: SQLAlchemy 2.0 ORM with Alembic migrations, supporting SQLite locally and Supabase PostgreSQL in production.
10. **Background Processing (`backend/app/workers/`)**: Abstracted behind `JobQueue` (`LocalInProcessJobQueue` initially, Redis-backed worker later).

## 2. Database Design

Core entities in `backend/app/models/`:

- **Project**: Top-level workspace container (`id`, `name`, `description`, `status`, timestamps).
- **MediaAsset**: Uploaded raw video/audio files linked to a `Project`, storing `storage_key`, `thumbnail_key`, technical metadata, and file size.
- **EditingPlan**: Versioned editing plans (`version`, `prompt`, `summary`, `plan_json`, `is_active`) supporting conversational re-editing history.
- **RenderJob**: Asynchronous render execution state (`pending`, `processing`, `completed`, `failed`), progress percentage, `output_storage_key`, and error details.

## 3. Storage Abstraction

Media is organized into four isolated categories:

- `uploads/` — Raw user-uploaded video and audio clips.
- `temporary/` — Intermediate frames, audio extractions, and FFmpeg concat/filter scratch files.
- `thumbnails/` — Generated preview frames.
- `exports/` — Final rendered video outputs.

All file keys are validated against directory traversal via `resolve_safe_path` and `sanitize_filename`.

## 4. Local Development Setup (Windows 11 PowerShell)

### Prerequisites

- **Node.js** (v20+ recommended) and **npm**
- **Python** (3.11+ recommended)
- **FFmpeg & FFprobe** on `PATH` (for media inspection and rendering in upcoming tasks)

Checking FFmpeg on Windows 11 PowerShell:

```powershell
ffmpeg -version
ffprobe -version
```

If unavailable, install via `winget` in PowerShell:

```powershell
winget install Gyan.FFmpeg
```

Restart your terminal after installation so `PATH` updates take effect.

### Backend Setup

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --port 8000
```

### Frontend Setup

```powershell
cd frontend
npm install
Copy-Item .env.example .env.local
npm run dev
```

## 5. Future Deployment Architecture

- **Frontend**: Vercel (`NEXT_PUBLIC_API_URL` pointing to the backend VM/domain).
- **Backend + FFmpeg Worker**: Persistent cloud VM (Linux) running FastAPI, FFmpeg, and Redis + background worker.
- **Database**: Supabase PostgreSQL (`DATABASE_URL` configured via Alembic migrations).
- **Media Storage**: Cloudflare R2 or AWS S3 (`STORAGE_BACKEND=r2`).
