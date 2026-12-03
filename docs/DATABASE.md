# Database Schema Reference

ClipGemini uses SQLAlchemy 2.0 with portable column types (`String`, `Text`, `Integer`, `Float`, `Boolean`, `DateTime`, `JSON`) so the same models run on SQLite locally and Supabase PostgreSQL in production.

## Entities

1. **`projects`** — Top-level editing projects (`id`, `name`, `description`, `status`, `created_at`, `updated_at`).
2. **`media_assets`** — Raw clips linked to `projects.id` (`storage_key`, `thumbnail_key`, `content_type`, `file_size_bytes`, `duration_seconds`, `width`, `height`, `metadata_json`).
3. **`editing_plans`** — Versioned AI editing plans linked to `projects.id` (`version`, `prompt`, `summary`, `plan_json`, `is_active`, `created_at`).
4. **`render_jobs`** — Render execution records linked to `projects.id` and `editing_plans.id` (`status`: `pending | processing | completed | failed`, `progress_percent`, `output_storage_key`, `error_message`, timestamps).
