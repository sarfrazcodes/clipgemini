# API Reference (Task 001 Foundation)

## Health

- `GET /api/health`
  - Returns `200 OK`:
    ```json
    {
      "status": "healthy",
      "application": "clipgemini"
    }
    ```

## Projects (`/api/v1/projects`)

- `GET /api/v1/projects` — List all projects ordered by `updated_at` descending.
- `POST /api/v1/projects` — Create a new project (`name`, optional `description`).
- `GET /api/v1/projects/{project_id}` — Retrieve a single project by ID.
- `PATCH /api/v1/projects/{project_id}` — Update `name`, `description`, or `status` (`draft`, `processing`, `completed`).
- `DELETE /api/v1/projects/{project_id}` — Delete a project and cascade-remove associated records.
