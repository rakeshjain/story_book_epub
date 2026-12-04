"""FastAPI backend for eBanglaLibrary -> EPUB."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from epub_verifier import verify_epub_file
from services.cache import html_cache
from services.job_manager import JobCapacityError, JobManager
from services.models import (
    BatchDiscoveryRequest,
    BatchJobRequest,
    CrawlDiscoveryRequest,
    SingleJobRequest,
)
from services.pipeline import (
    DEFAULT_OUTPUT_DIR,
    WorkflowValidationError,
    discover_batch_targets,
    discover_crawl_targets,
    safe_resolve_library_file,
    scan_library,
    verification_to_model,
)

FRONTEND_DIST_DIR = Path(__file__).resolve().parent / "frontend" / "dist"
logger = logging.getLogger(__name__)

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    ),
}


def _error_response(
    status_code: int, code: str, message: str, details: Any = None
) -> JSONResponse:
    payload: Dict[str, Any] = {"error": {"code": code, "message": message}}
    if details is not None:
        payload["error"]["details"] = details
    return JSONResponse(status_code=status_code, content=payload)


def create_app(
    output_dir: str = DEFAULT_OUTPUT_DIR,
    frontend_dist: Path = FRONTEND_DIST_DIR,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(title="eBanglaLibrary → EPUB API", version="2.0.0")
    job_manager = JobManager(output_dir=output_dir)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        for header, value in _SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        return response

    @app.exception_handler(JobCapacityError)
    async def handle_job_capacity(
        _request: Request, exc: JobCapacityError
    ) -> JSONResponse:
        return _error_response(429, "TOO_MANY_JOBS", str(exc))

    @app.exception_handler(WorkflowValidationError)
    async def handle_workflow_validation(
        _request: Request, exc: WorkflowValidationError
    ) -> JSONResponse:
        return _error_response(422, "WORKFLOW_VALIDATION_ERROR", str(exc))

    @app.exception_handler(ValueError)
    async def handle_value_error(_request: Request, exc: ValueError) -> JSONResponse:
        return _error_response(400, "BAD_REQUEST", str(exc))

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _error_response(
            422,
            "VALIDATION_ERROR",
            "Invalid request parameters.",
            details=exc.errors(),
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(
        _request: Request, exc: HTTPException
    ) -> JSONResponse:
        return _error_response(exc.status_code, "HTTP_ERROR", str(exc.detail))

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(
        _request: Request, _exc: Exception
    ) -> JSONResponse:
        logger.exception("Unhandled exception while processing request")
        return _error_response(500, "INTERNAL_ERROR", "An internal error occurred.")

    @app.get("/api/health")
    def health() -> Dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/metrics")
    def get_metrics() -> Dict[str, Any]:
        library = scan_library(output_dir)
        valid_count = sum(1 for item in library if item.verification.valid)
        latest_job = job_manager.get_latest_job()
        return {
            "library_count": len(library),
            "valid_count": valid_count,
            "invalid_count": len(library) - valid_count,
            "output_dir": Path(output_dir).name or "output",
            "cache": html_cache.stats(),
            "latest_job": latest_job.model_dump() if latest_job else None,
        }

    @app.post("/api/cache/clear")
    def clear_cache() -> Dict[str, Any]:
        cleared = html_cache.clear()
        return {"cleared": cleared, "cache": html_cache.stats()}

    @app.post("/api/discover/crawl")
    def api_discover_crawl(req: CrawlDiscoveryRequest):
        return discover_crawl_targets(req)

    @app.post("/api/discover/batch")
    def api_discover_batch(req: BatchDiscoveryRequest):
        return discover_batch_targets(req)

    @app.post("/api/jobs/single", status_code=202)
    def api_start_single_job(req: SingleJobRequest):
        if req.mode == "manual" and not any(u.strip() for u in req.urls):
            raise WorkflowValidationError("Please provide at least one URL.")
        if req.mode == "crawl" and not req.start_url.strip():
            raise WorkflowValidationError("Please enter a start URL.")
        return job_manager.start_single_job(req)

    @app.post("/api/jobs/batch", status_code=202)
    def api_start_batch_job(req: BatchJobRequest):
        return job_manager.start_batch_job(req)

    @app.get("/api/jobs/latest")
    def api_get_latest_job():
        latest = job_manager.get_latest_job()
        if latest is None:
            return {"job": None}
        return {"job": latest}

    @app.get("/api/jobs/{job_id}")
    def api_get_job(job_id: str):
        snapshot = job_manager.get_job(job_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        return snapshot

    @app.post("/api/jobs/{job_id}/cancel")
    def api_cancel_job(job_id: str):
        snapshot = job_manager.cancel_job(job_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        return snapshot

    @app.get("/api/jobs/{job_id}/events")
    def api_stream_job_events(job_id: str):
        stream = job_manager.stream_events(job_id)
        if stream is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")

        def sse_generator():
            for event in stream:
                event_name = event.get("type", "snapshot")
                data_json = json.dumps(event["snapshot"], ensure_ascii=False)
                yield f"event: {event_name}\ndata: {data_json}\n\n"

        return StreamingResponse(
            sse_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/library")
    def api_list_library() -> Dict[str, Any]:
        items = scan_library(output_dir)
        valid_count = sum(1 for item in items if item.verification.valid)
        return {
            "items": [item.model_dump() for item in items],
            "total": len(items),
            "valid_count": valid_count,
            "invalid_count": len(items) - valid_count,
        }

    @app.post("/api/library/verify")
    def api_verify_library(path: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        if path is not None:
            try:
                resolved = safe_resolve_library_file(output_dir, path)
            except FileNotFoundError as exc:
                raise HTTPException(status_code=404, detail=str(exc))
            result = verify_epub_file(resolved)
            summary = verification_to_model(result)
            summary.source = path
            return {"item": summary.model_dump()}

        items = scan_library(output_dir)
        valid_count = sum(1 for item in items if item.verification.valid)
        return {
            "items": [item.model_dump() for item in items],
            "total": len(items),
            "valid_count": valid_count,
            "invalid_count": len(items) - valid_count,
        }

    @app.get("/api/library/download")
    def api_download_library_file(path: str = Query(..., min_length=1)):
        try:
            resolved = safe_resolve_library_file(output_dir, path)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        return FileResponse(
            path=str(resolved),
            media_type="application/epub+zip",
            filename=resolved.name,
        )

    if frontend_dist.is_dir():
        assets_dir = frontend_dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (frontend_dist / full_path).resolve()
            if (
                full_path
                and candidate.is_relative_to(frontend_dist.resolve())
                and candidate.is_file()
            ):
                return FileResponse(str(candidate))
            return FileResponse(str(frontend_dist / "index.html"))

    return app


app = create_app()
