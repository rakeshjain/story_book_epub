# eBanglaLibrary → EPUB

Pack Bengali articles and books from `ebanglalibrary.com` into verified EPUB 3 archives for offline reading. Supports single-EPUB packing (Manual URLs or TOC crawling) and batch generation of one EPUB per book from Books or Authors indexes.

## Features
- **Three Workflows**:
  - **Manual URLs**: paste one or more article/chapter URLs and pack into a single EPUB.
  - **Crawl from URL**: discover chapters from a TOC/start URL with depth/page caps and include/exclude regex filters, preview and select chapters, then pack into a single EPUB.
  - **Batch from Index**: discover books from `https://www.ebanglalibrary.com/books/` or `https://www.ebanglalibrary.com/authors/` (optionally scoped by an author slug under `/authors/<slug>/`), preview books, and generate one EPUB per book.
- **Live Progress & Cancellation**: background job execution streamed in real time over Server-Sent Events (SSE) with interruptible throttling (`0–10` min) and instant cancellation.
- **EPUB 3 Verification & Library Inspector**: validates generated and existing EPUBs in `output/` (`epub_verifier.py`), blocks saving corrupt archives when enabled, and displays errors, warnings, and archive stats in an interactive inspector.
- **Cover & Media Handling**: automatically extracts cover images (filtering logos, icons, and non-content assets) and embeds chapter images offline.
- **Clean Bengali Extraction**: readability extraction with robust fallbacks, LearnDash wrapper/comment stripping, and Bengali-optimized EPUB 3 typography.
- **HTML TTL Cache & Light/Dark UI**: thread-safe in-memory HTML cache (`3600s` TTL) with live hit/miss metrics and one-click clearing, plus a responsive React + Tailwind workspace.

## Architecture
- `scraper.py` — HTTP session with retries, HTML/binary fetching, cover extraction, sanitization, and link/index discovery.
- `epub_builder.py` — EPUB 3 packaging, Bengali stylesheet, and cross-platform safe output path resolution.
- `epub_verifier.py` — Structural, OPF, navigation, XHTML, and asset integrity verification (library + CLI).
- `services/` — Framework-agnostic application layer (`cache.py`, `models.py`, `pipeline.py`, `job_manager.py`).
- `server.py` — FastAPI REST + SSE server and static SPA host.
- `frontend/` — React + TypeScript + Tailwind CSS UI (`Header`, `Sidebar`, `MetricsBar`, `SourcePanel`, `DiscoveredTable`, `ExecutionPanel`, `LibraryPanel`, `IssueModal`).
- `app.py` — Legacy Streamlit UI kept for backward compatibility.

## Quick Start

### One-click install

```bash
# 1. Install Python + frontend dependencies and build frontend assets
./install.sh

# 2. Start the app and open the UI in your default browser
./run
```

`./run` starts the FastAPI backend on port `8000` (overridable via `PORT`, e.g. `PORT=8080 ./run`) serving the built React UI, then opens `http://localhost:8000` in your browser.

### Manual install (alternative)

Pick one of the two supported install paths:

**Option A — uv (project standard)**
```bash
# Sync dependencies into the uv-managed environment
uv sync
```

**Option B — pip / system Python**
```bash
pip install -r requirements.txt
```

Then build frontend assets and start the server:

```bash
# 1. Build frontend assets (one-time, or after UI changes)
cd frontend && npm install && npm run build && cd ..

# 2. Start the FastAPI server (serves both /api/* and the built React UI)
uv run python3 -m uvicorn server:app --host 0.0.0.0 --port 8000
# (with pip: python3 -m uvicorn server:app --host 0.0.0.0 --port 8000)
```
Open `http://localhost:8000`.

### Development Mode (Hot Reload)
Run the FastAPI backend on port `8000` and the Vite dev server in `frontend/`:
```bash
# Terminal 1
uv run python3 -m uvicorn server:app --reload --port 8000
# (with pip: python3 -m uvicorn server:app --reload --port 8000)

# Terminal 2
npm --prefix frontend run dev
```
Open `http://localhost:5173` (`/api/*` requests proxy automatically to `http://127.0.0.1:8000`).

### Legacy Streamlit UI
```bash
uv run python3 -m streamlit run app.py --server.address=0.0.0.0 --server.port=8501
# (with pip: python3 -m streamlit run app.py --server.address=0.0.0.0 --server.port=8501)
```

## Using the App

### Sidebar Settings
- **Workflow Mode**: switch between **Manual URLs**, **Crawl from URL**, and **Batch from Index**.
- **Cover & Media**: toggle automatic cover extraction and offline chapter image embedding.
- **Verification & Output**:
  - *Verify generated EPUBs before saving*
  - *Skip saving corrupt EPUBs* (enabled when verification is active)
  - *Overwrite existing EPUBs* (by default, valid existing EPUBs are reused without re-scraping)
  - *Verify existing EPUBs in output/* button to audit the entire output library
- **Advanced**:
  - *Allow non-ebanglalibrary.com URLs*
  - *Show debug logs (empty wrappers)*

### Crawl & Batch Previews
- In **Crawl from URL** or **Batch from Index**, click **Preview Links** / **Preview Books** to inspect discovered targets in a searchable table and check/uncheck individual items before running **Pack EPUB** or **Batch Generate EPUBs**.
- In **Batch from Index**, choosing **Authors index** lets you enter an optional **Author slug** (e.g., `rabindranath-tagore`) that auto-updates the Index URL unless manually customized; click **Override default limits** to adjust max index pages (`1–50`), max books (`1–1000`), and max chapters per book (`1–500`).

### Output & Library Inspector
- Generated archives are saved under `output/<author>/<title>.epub` (or `output/<title>.epub` when no author is resolved), preserving Bengali Unicode titles.
- Use the **Output Library & Verification Inspector** panel to filter (`All` / `Valid` / `Invalid`), search by book or author folder, inspect per-file verification issues, or download EPUBs directly.

## API & Verification CLI
- **REST & SSE Endpoints** (`server.py`):
  - `GET /api/health`, `GET /api/metrics`, `POST /api/cache/clear`
  - `POST /api/discover/crawl`, `POST /api/discover/batch`
  - `POST /api/jobs/single`, `POST /api/jobs/batch`, `GET /api/jobs/latest`, `GET /api/jobs/{job_id}`, `POST /api/jobs/{job_id}/cancel`, `GET /api/jobs/{job_id}/events`
  - `GET /api/library`, `POST /api/library/verify`, `GET /api/library/download?path=...`
- **Verify EPUBs from CLI**:
```bash
python3 epub_verifier.py output/
```

## Security & Hardening
- **SSRF & Outbound Request Protection**: `scraper.py` validates outbound HTTP(S) URLs against private, loopback, link-local, multicast, and reserved IP ranges (both literal and DNS-resolved), disables automatic redirects and validates every redirect hop (`MAX_REDIRECTS = 5`), enforces response size caps (`15 MiB` HTML / `20 MiB` binary), caps `Retry-After` waits (`60s`), and restricts regex filter length (`256` chars). Batch discovery/jobs always enforce `ebanglalibrary.com` domain allowlisting.
- **Content & Archive Sanitization**: scraped chapter HTML is stripped of active tags (`script`, `style`, `iframe`, `object`, `embed`, `svg`, etc.), inline `on*` event handlers, `srcdoc`, and unsafe URI schemes (`javascript:`, `vbscript:`, `data:`); embedded images require recognized raster magic bytes or Pillow verification; `epub_verifier.py` rejects `<!ENTITY` declarations and enforces archive entry/size limits (`10,000` entries, `50 MiB` per entry, `200 MiB` uncompressed).
- **API, Path, & Resource Safeguards**: `server.py` sets HTTP security headers (`CSP`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy`), avoids exposing absolute host paths in `/api/metrics`, returns sanitized errors, bounds request sizes and concurrent jobs (`4` concurrent, `100` stored, `2,000` log entries per job), and guards library downloads/scans against path traversal and escaping symlinks.

## Testing & Build Checks
```bash
# Backend, scraper, EPUB builder/verifier, services, FastAPI, and security tests
python3 -m unittest discover -s tests -v

# Frontend TypeScript check and production bundle
cd frontend && npm run build
```

## Installation & Compatibility Notes
- **Optional `readability-lxml`**: if unavailable, `scraper.py` falls back to its built-in content extractor.
- **Cross-platform paths & encoding**: paths are handled via `os.path` / `pathlib` relative to the project root, with Windows reserved-name sanitization and full Bengali Unicode filename support.

## Disclaimer
Use only for copyright-free content. Respect the site’s terms and applicable laws.
