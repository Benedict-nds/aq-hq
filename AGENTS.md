# AetherQore Workspace

Build an internal Product & Project Management application. ChatGPT is the initial manager and operates through MCP. Keep the frontend usable by humans without an embedded LLM.

## Architecture
- React + TypeScript + Vite frontend; FastAPI + SQLAlchemy backend.
- PostgreSQL is the target database; SQLite is supported for local development.
- Human REST writes and MCP proposals must call the same business services.
- Initial access model: one owner account and one restricted agent identity. Team members are capacity records, not authenticated users yet.
- Use migrations for database changes. Never create or wipe production tables on startup.

## Rules
- Enforce authorization in the backend, never only in UI controls.
- Agent tools may read live records and submit proposals. Only the owner can approve/reject proposals.
- Apply a proposal atomically with audit entries. Check record versions at execution.
- Use Decimal arithmetic for money; keep currencies separate. Mark proposed prices as estimates.
- Validate references, project boundaries, task dependencies, and cycles.
- Keep real team/project information in the database, not hard-coded prompts.
- Never commit credentials, .env, databases, dependencies, or generated test data.
- Distinguish implemented features from planned work. Do not claim ChatGPT is connected without testing the hosted connection.

## Validation
From backend: `../.venv/bin/python -m pytest -q` and `../.venv/bin/python -m alembic check`.
From frontend: `npm run build`.
With backend running, from root: `.venv/bin/python scripts/smoke_mcp.py` (creates one pending test proposal).
