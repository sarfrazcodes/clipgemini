# ClipGemini — Development Roadmap

## Stage 1: Architecture & Local Initialization (Task 001 — Current)
- Modular monolith directory structure (`frontend/`, `backend/`, `shared/`, `docs/`, `scripts/`, `storage/`).
- Next.js + TypeScript + Tailwind CSS + shadcn/ui + Lucide React dark studio shell (landing page and dashboard).
- FastAPI application with `/api/health`, centralized config, logging, exception handling, CORS, SQLAlchemy models, and storage abstraction.
- Environment templates (`.env.example`) and `.gitignore`.

## Stage 2: Media Upload & Video Analysis
- Multi-clip upload endpoint with file size/extension validation and safe storage keys.
- FFprobe metadata extraction (duration, resolution, fps, audio streams) and thumbnail generation.
- Project detail workspace view with uploaded clip bin.

## Stage 3: Transcription & AI Understanding
- Audio extraction via FFmpeg and speech transcription via ElevenLabs Scribe (`TranscriptionProvider`).
- Visual & narrative clip analysis via Google Gemini (`AIIntelligenceProvider`).

## Stage 4: Editing-Plan Generation & Timeline UI
- Natural-language prompt to `EditingPlanDocument` JSON generation with strict Pydantic validation.
- Interactive visual timeline (Zustand store) displaying clips, transitions, and subtitle tracks.

## Stage 5: Deterministic Rendering & Export
- Controlled FFmpeg rendering engine translating `EditingPlanDocument` into MP4 exports.
- Background `RenderJob` worker execution, progress tracking, preview playback, and download.

## Stage 6: Conversational Re-Editing & Cloud Readiness
- Iterative natural-language plan revisions (`EditingPlan` versioning).
- Alembic migrations for Supabase PostgreSQL, Cloudflare R2 storage adapter, and Redis worker queue.
