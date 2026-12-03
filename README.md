# ClipGemini

ClipGemini is an AI-powered conversational video editing application built with a modular monolith architecture.

## Stack

- **Frontend**: Next.js, TypeScript, Tailwind CSS, shadcn/ui, Lucide React
- **Backend**: FastAPI, Pydantic, SQLAlchemy 2.0, Alembic
- **Database**: SQLite (local development) / Supabase PostgreSQL (cloud)
- **Media & AI (Upcoming Tasks)**: Google Gemini, ElevenLabs Scribe, FFmpeg / FFprobe / OpenCV

## Local Development (Windows 11 PowerShell)

### Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

### Frontend

```powershell
cd frontend
npm install
Copy-Item .env.example .env.local
npm run dev
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/DEVELOPMENT_ROADMAP.md](docs/DEVELOPMENT_ROADMAP.md) for full details.
