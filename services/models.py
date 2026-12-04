"""Typed request, event, verification, and library models for the service layer."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


WorkflowMode = Literal["manual", "crawl", "batch"]
IndexType = Literal["books", "authors"]
JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
LogLevel = Literal["info", "success", "warning", "error", "debug"]


class MediaSettings(BaseModel):
    """Cover and inline image embedding configuration."""

    extract_covers: bool = True
    embed_images: bool = True


class VerificationSettings(BaseModel):
    """Output EPUB verification and overwrite behavior."""

    verify_output: bool = True
    block_invalid_output: bool = True
    overwrite_existing: bool = False


class CrawlDiscoveryRequest(BaseModel):
    """Parameters for previewing discovered chapters from a TOC/start URL."""

    start_url: str = Field(..., min_length=1, max_length=2048)
    max_depth: int = Field(1, ge=0, le=3)
    max_pages: int = Field(100, ge=5, le=300)
    include_pattern: str = Field("", max_length=256)
    exclude_pattern: str = Field("", max_length=256)
    allow_outside: bool = False


class BatchDiscoveryRequest(BaseModel):
    """Parameters for previewing books from a Books or Authors index."""

    index_type: IndexType = "books"
    author_slug: str = Field("", max_length=200)
    index_url: str = Field("", max_length=2048)
    max_index_pages: int = Field(10, ge=1, le=50)
    max_books: int = Field(5, ge=1, le=1000)
    resolve_titles: bool = True


class SingleJobRequest(BaseModel):
    """Configuration for a Single EPUB generation job (Manual URLs or Crawl)."""

    mode: Literal["manual", "crawl"]
    urls: List[str] = Field(default_factory=list, max_length=500)
    selected_urls: Optional[List[str]] = Field(default=None, max_length=500)
    start_url: str = Field("", max_length=2048)
    max_depth: int = Field(1, ge=0, le=3)
    max_pages: int = Field(100, ge=5, le=300)
    include_pattern: str = Field("", max_length=256)
    exclude_pattern: str = Field("", max_length=256)
    throttle_min: float = Field(0.0, ge=0.0, le=10.0)
    allow_outside: bool = False
    debug: bool = False
    media: MediaSettings = Field(default_factory=MediaSettings)
    verification: VerificationSettings = Field(default_factory=VerificationSettings)


class BatchJobRequest(BaseModel):
    """Configuration for a Batch EPUB generation job from an index."""

    index_type: IndexType = "books"
    author_slug: str = Field("", max_length=200)
    index_url: str = Field("", max_length=2048)
    selected_book_urls: Optional[List[str]] = Field(default=None, max_length=1000)
    max_index_pages: int = Field(10, ge=1, le=50)
    max_books: int = Field(5, ge=1, le=1000)
    per_book_cap: int = Field(100, ge=1, le=500)
    throttle_min: float = Field(0.5, ge=0.0, le=10.0)
    debug: bool = False
    media: MediaSettings = Field(default_factory=MediaSettings)
    verification: VerificationSettings = Field(default_factory=VerificationSettings)


class DiscoveredItem(BaseModel):
    """A single discovered chapter or book target."""

    title: str
    url: str
    kind: Literal["chapter", "book", "landing"] = "chapter"


class DiscoveryResponse(BaseModel):
    """Preview response for Crawl or Batch discovery."""

    items: List[DiscoveredItem]
    landing_included: bool = False
    book_title: Optional[str] = None
    author: Optional[str] = None
    resolved_index_url: Optional[str] = None
    note: Optional[str] = None


class VerificationIssueModel(BaseModel):
    """Serializable EPUB verification issue."""

    severity: Literal["error", "warning"]
    code: str
    message: str
    location: Optional[str] = None


class VerificationSummary(BaseModel):
    """Serializable EPUB verification summary and issues."""

    source: str
    valid: bool
    summary: str
    error_count: int
    warning_count: int
    stats: Dict[str, Any] = Field(default_factory=dict)
    issues: List[VerificationIssueModel] = Field(default_factory=list)


class GeneratedArtifact(BaseModel):
    """Metadata for a built or reused EPUB produced by a job."""

    file_name: str
    relative_path: str
    title: str
    author: Optional[str] = None
    size_bytes: int
    reused_existing: bool = False
    verification: Optional[VerificationSummary] = None


class LibraryItem(BaseModel):
    """An EPUB file stored in the output directory."""

    file_name: str
    relative_path: str
    author_dir: Optional[str] = None
    size_bytes: int
    modified_at: str
    verification: VerificationSummary


class JobLogEntry(BaseModel):
    """Structured activity log item emitted during a job."""

    id: int
    timestamp: str
    level: LogLevel
    message: str


class JobResult(BaseModel):
    """Final output summary for a completed job."""

    artifacts: List[GeneratedArtifact] = Field(default_factory=list)
    skipped_count: int = 0
    failed_count: int = 0
    discovered_items: List[DiscoveredItem] = Field(default_factory=list)


class JobSnapshot(BaseModel):
    """Point-in-time state of a background EPUB job."""

    job_id: str
    mode: WorkflowMode
    status: JobStatus
    stage: str
    current: int = 0
    total: int = 0
    progress: float = 0.0
    status_message: str = ""
    error: Optional[str] = None
    logs: List[JobLogEntry] = Field(default_factory=list)
    result: Optional[JobResult] = None
    created_at: str
    updated_at: str
