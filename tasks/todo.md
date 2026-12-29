# Tasks: One-click install + run-opens-UI

## Goal
Make the application one-click installable, and provide a single command that starts the app and opens the UI in the browser.

## Context
- Python deps via uv (`uv sync`, pyproject.toml + uv.lock present)
- Frontend: React + Vite in `frontend/` (must be `npm install` + `npm run build`, served by FastAPI static files)
- Backend: FastAPI `server:app` on port 8000, SPA hosted from `frontend/dist/`
- Browser openers available: `xdg-open`, `open`

## Implementation Plan
1. Create `install.sh` at repo root: `uv sync` → `cd frontend && npm install && npm run build`
2. Create `run` at repo root: ensure deps present → start uvicorn `server:app` → open browser to `http://localhost:PORT`
3. Default port 8000, overridable via `PORT` env var
4. Verify one-click flow end-to-end (install then run opens UI)
5. Commit on feature branch, open PR, merge to main

## Files to Modify/Add
- `install.sh` (new)
- `run` (new, executable)
- `.gitignore` — confirm `frontend/node_modules/` and `frontend/dist/` ignored (already present)

## Acceptance Criteria
- `./install.sh` completes with no errors
- `./run` starts the server and opens `http://localhost:8000` in the default browser
- UI loads (served from `frontend/dist/` via FastAPI)
- Built artifacts not committed to git