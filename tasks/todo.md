# Tasks: One-click install + run-opens-UI

## Goal
Make the application one-click installable, and provide a single command that starts the app and opens the UI in the browser.

## Status: DONE

## Context
- Python deps via uv (`uv sync`, pyproject.toml + uv.lock present)
- Frontend: React + Vite in `frontend/` (must be `npm install` + `npm run build`, served by FastAPI static files)
- Backend: FastAPI `server:app` on port 8000, SPA hosted from `frontend/dist/`
- Browser openers available: `xdg-open`, `open`

## Implementation (complete, merged to main)
1. ✅ Created `install.sh` at repo root: `uv sync` → `cd frontend && npm install && npm run build`
2. ✅ Created `run` at repo root: ensure deps present → start uvicorn `server:app` → open browser to `http://localhost:PORT`
3. ✅ Default port 8000, overridable via `PORT` env var
4. ✅ Verified one-click flow end-to-end (install then run opens UI)
5. ✅ Committed on feature branch, opened PR #9, merged to `main`, branch deleted
6. ✅ Updated README Quick Start with one-click install path

## Files Added/Modified
- `install.sh` (new, executable)
- `run` (new, executable)
- `README.md` — Quick Start now documents `./install.sh` then `./run`
- `tasks/todo.md` — marked complete

## Acceptance Criteria (all met)
- `./install.sh` completes with no errors
- `./run` starts the server and opens `http://localhost:8000` in the default browser
- UI loads (served from `frontend/dist/` via FastAPI)
- Built artifacts not committed to git (`frontend/dist/`, `frontend/node_modules/` gitignored)