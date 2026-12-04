"""Core application workflows decoupled from any web or UI framework."""

from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

from epub_builder import build_output_basename, make_epub, resolve_output_path
from epub_verifier import (
    VerificationResult,
    verify_epub_bytes,
    verify_epub_directory,
    verify_epub_file,
)
from scraper import (
    discover_books_from_index,
    discover_links,
    extract_content,
    extract_cover_image,
    extract_landing_page_item,
    extract_lesson_pairs_from_book_page,
    extract_lessons_from_book_page,
    html_has_meaningful_content,
    is_allowed_url,
    parse_title_author_from_html,
    pretty_display_name_from_url,
)
from services.cache import fetch_html_cached
from services.models import (
    BatchDiscoveryRequest,
    BatchJobRequest,
    CrawlDiscoveryRequest,
    DiscoveredItem,
    DiscoveryResponse,
    GeneratedArtifact,
    JobResult,
    LibraryItem,
    LogLevel,
    SingleJobRequest,
    VerificationIssueModel,
    VerificationSettings,
    VerificationSummary,
)

DEFAULT_BOOKS_INDEX_URL = "https://www.ebanglalibrary.com/books/"
DEFAULT_AUTHORS_INDEX_URL = "https://www.ebanglalibrary.com/authors/"
DEFAULT_OUTPUT_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "output"
)

ProgressCallback = Callable[[str, int, int, str], None]
LogCallback = Callable[[LogLevel, str], None]


class JobCancelledError(Exception):
    """Raised when a running job is cancelled by the user."""


class WorkflowValidationError(ValueError):
    """Raised when workflow inputs or discovered content cannot produce an EPUB."""


def build_default_index_url(index_type: str, author_slug: str = "") -> str:
    """Compute the default Books or Authors index URL from UI inputs."""
    if index_type == "books":
        return DEFAULT_BOOKS_INDEX_URL
    slug = author_slug.strip()
    if slug:
        return f"https://www.ebanglalibrary.com/authors/{quote(slug, safe='')}/"
    return DEFAULT_AUTHORS_INDEX_URL


def verification_to_model(result: VerificationResult) -> VerificationSummary:
    """Convert an epub_verifier.VerificationResult into a serializable model."""
    return VerificationSummary(
        source=result.source,
        valid=result.valid,
        summary=result.summary(),
        error_count=len(result.errors),
        warning_count=len(result.warnings),
        stats=dict(result.stats),
        issues=[
            VerificationIssueModel(
                severity=issue.severity,
                code=issue.code,
                message=issue.message,
                location=issue.location,
            )
            for issue in result.issues
        ],
    )


def safe_resolve_library_file(output_dir: str, relative_path: str) -> Path:
    """Resolve a relative EPUB path inside output_dir, blocking path traversal."""
    if (
        not relative_path
        or relative_path.strip() != relative_path
        or "\x00" in relative_path
        or "\\" in relative_path
    ):
        raise ValueError("Invalid EPUB path.")
    candidate_rel = Path(relative_path)
    if candidate_rel.is_absolute():
        raise ValueError("Absolute paths are not permitted.")
    root = Path(output_dir).resolve()
    resolved = (root / candidate_rel).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("Path escapes output directory.")
    if resolved.suffix.lower() != ".epub" or not resolved.is_file():
        raise FileNotFoundError(f"EPUB not found: {relative_path}")
    return resolved


def _relative_posix(output_dir: str, file_path: str | os.PathLike[str]) -> str:
    root = Path(output_dir).resolve()
    target = Path(file_path).resolve()
    return target.relative_to(root).as_posix()


def scan_library(output_dir: str = DEFAULT_OUTPUT_DIR) -> List[LibraryItem]:
    """Scan output_dir and verify every EPUB archive found."""
    root = Path(output_dir)
    if not root.exists():
        return []
    results = verify_epub_directory(root)
    items: List[LibraryItem] = []
    for res in results:
        path = Path(res.source)
        try:
            stat = path.stat()
            rel = path.resolve().relative_to(root.resolve())
        except (OSError, ValueError):
            continue
        author_dir = rel.parent.as_posix() if rel.parent != Path(".") else None
        modified_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
        summary = verification_to_model(res)
        summary.source = rel.as_posix()
        items.append(
            LibraryItem(
                file_name=path.name,
                relative_path=rel.as_posix(),
                author_dir=author_dir,
                size_bytes=stat.st_size,
                modified_at=modified_at,
                verification=summary,
            )
        )
    items.sort(key=lambda item: item.modified_at, reverse=True)
    return items


def _check_cancelled(cancel_event: Optional[threading.Event]) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise JobCancelledError("Job cancelled by user.")


def _interruptible_sleep(
    seconds: float, cancel_event: Optional[threading.Event]
) -> None:
    if seconds <= 0:
        return
    if cancel_event is None:
        threading.Event().wait(seconds)
        return
    if cancel_event.wait(timeout=seconds):
        raise JobCancelledError("Job cancelled by user.")


def _noop_progress(_stage: str, _current: int, _total: int, _message: str) -> None:
    return None


def _noop_log(_level: LogLevel, _message: str) -> None:
    return None


def fetch_chapters(
    urls: Sequence[str],
    name_map: Optional[Dict[str, str]] = None,
    throttle_min: float = 0.0,
    debug: bool = False,
    on_progress: ProgressCallback = _noop_progress,
    on_log: LogCallback = _noop_log,
    cancel_event: Optional[threading.Event] = None,
    fetcher: Callable[[str], str] = fetch_html_cached,
) -> List[Tuple[str, str, str]]:
    """Fetch and sanitize chapter items, skipping empty LearnDash wrapper pages."""
    items: List[Tuple[str, str, str]] = []
    total = len(urls)
    for idx, url in enumerate(urls, start=1):
        _check_cancelled(cancel_event)
        try:
            html_text = fetcher(url)
            raw_full, title_only, _ = parse_title_author_from_html(html_text)
            display_name = (
                raw_full
                or title_only
                or (name_map.get(url) if name_map else None)
                or pretty_display_name_from_url(url)
            )
            on_progress("fetching", idx - 1, total, f"Fetching ({idx}/{total}): {display_name}")
            title, content_html = extract_content(url, html_text)
            if not html_has_meaningful_content(content_html):
                if debug:
                    on_log("debug", f"Skipping empty wrapper page: {url}")
            else:
                items.append((title, url, content_html))
        except JobCancelledError:
            raise
        except Exception as exc:
            on_log("error", f"Failed: {url} ({exc})")

        on_progress("fetching", idx, total, f"Processed ({idx}/{total})")
        if throttle_min and idx < total:
            _interruptible_sleep(throttle_min * 60.0, cancel_event)
    return items


def discover_crawl_targets(
    req: CrawlDiscoveryRequest,
    fetcher: Callable[[str], str] = fetch_html_cached,
) -> DiscoveryResponse:
    """Discover chapter/article URLs and title metadata from a TOC/start URL."""
    start_url = req.start_url.strip()
    if not start_url:
        raise WorkflowValidationError("Please enter a start URL.")
    if not is_allowed_url(start_url, allow_outside=req.allow_outside):
        raise WorkflowValidationError("Start URL is not allowed.")

    discovered = discover_links(
        start_url=start_url,
        max_depth=req.max_depth,
        allow_outside=req.allow_outside,
        include_pattern=req.include_pattern,
        exclude_pattern=req.exclude_pattern,
        max_pages=req.max_pages,
    )

    start_html: Optional[str] = None
    try:
        start_html = fetcher(start_url)
    except Exception:
        start_html = None

    book_title: Optional[str] = None
    author: Optional[str] = None
    if start_html:
        raw_full, meta_title, author = parse_title_author_from_html(start_html)
        book_title = raw_full or meta_title

    if not discovered:
        landing_only = (
            extract_landing_page_item(start_url, start_html) if start_html else None
        )
        if landing_only is None:
            raise WorkflowValidationError(
                "No links discovered. Adjust depth/filters and try again."
            )
        return DiscoveryResponse(
            items=[
                DiscoveredItem(
                    title=landing_only[0],
                    url=start_url,
                    kind="landing",
                )
            ],
            landing_included=True,
            book_title=book_title,
            author=author,
            note="No child chapter links found; landing page content will be packed.",
        )

    name_map: Dict[str, str] = {}
    if start_html:
        pairs = extract_lesson_pairs_from_book_page(start_url, start_html)
        name_map = {url: name for name, url in pairs}

    items = [
        DiscoveredItem(
            title=name_map.get(url) or pretty_display_name_from_url(url),
            url=url,
            kind="chapter",
        )
        for url in discovered
    ]
    return DiscoveryResponse(
        items=items,
        landing_included=False,
        book_title=book_title,
        author=author,
        note=f"Discovered {len(items)} link(s).",
    )


def discover_batch_targets(
    req: BatchDiscoveryRequest,
    fetcher: Callable[[str], str] = fetch_html_cached,
) -> DiscoveryResponse:
    """Discover book URLs from a Books or Authors index and resolve titles."""
    resolved_index_url = req.index_url.strip() or build_default_index_url(
        req.index_type, req.author_slug
    )
    if not resolved_index_url:
        raise WorkflowValidationError("Please enter the books index URL.")
    if not is_allowed_url(resolved_index_url, allow_outside=False):
        raise WorkflowValidationError(
            "Batch index URL must be a valid ebanglalibrary.com HTTP(S) URL."
        )

    book_urls = [
        u
        for u in discover_books_from_index(
            index_url=resolved_index_url,
            max_books=req.max_books,
            max_index_pages=req.max_index_pages,
        )
        if is_allowed_url(u, allow_outside=False)
    ]
    if not book_urls:
        raise WorkflowValidationError("No books discovered from the index.")

    items: List[DiscoveredItem] = []
    for book_url in book_urls:
        title = pretty_display_name_from_url(book_url)
        if req.resolve_titles:
            try:
                book_html = fetcher(book_url)
                raw_full, title_only, _ = parse_title_author_from_html(book_html)
                title = raw_full or title_only or title
            except Exception:
                pass
        items.append(DiscoveredItem(title=title, url=book_url, kind="book"))

    return DiscoveryResponse(
        items=items,
        resolved_index_url=resolved_index_url,
        note=f"Discovered {len(items)} book(s).",
    )


def _check_existing_valid_artifact(
    out_path: str,
    output_dir: str,
    title: str,
    author: Optional[str],
    overwrite_existing: bool,
    on_log: LogCallback,
) -> Optional[GeneratedArtifact]:
    """Return an existing verified EPUB artifact if valid and overwrite is False."""
    if overwrite_existing or not os.path.exists(out_path):
        return None
    check = verify_epub_file(out_path)
    if not check.valid:
        on_log("warning", f"Existing EPUB at '{out_path}' is corrupt and will be regenerated.")
        return None
    summary = verification_to_model(check)
    rel = _relative_posix(output_dir, out_path)
    summary.source = rel
    on_log("info", f"Existing valid file found: {rel}")
    return GeneratedArtifact(
        file_name=os.path.basename(out_path),
        relative_path=rel,
        title=title,
        author=author,
        size_bytes=os.path.getsize(out_path),
        reused_existing=True,
        verification=summary,
    )


def _log_verification_summary(
    summary: VerificationSummary, on_log: LogCallback
) -> None:
    if summary.valid:
        on_log("success", summary.summary)
    else:
        details = "; ".join(
            f"{issue.code}"
            + (f" [{issue.location}]" if issue.location else "")
            + f": {issue.message}"
            for issue in summary.issues
            if issue.severity == "error"
        )
        on_log("error", f"{summary.summary} — {details}" if details else summary.summary)

    warnings = [issue for issue in summary.issues if issue.severity == "warning"]
    if warnings:
        warn_text = "; ".join(
            f"{issue.code}"
            + (f" [{issue.location}]" if issue.location else "")
            + f": {issue.message}"
            for issue in warnings
        )
        on_log("warning", f"Verification warnings: {warn_text}")


def _verify_and_save_epub(
    data: bytes,
    out_path: str,
    output_dir: str,
    out_base: str,
    title: str,
    author: Optional[str],
    verification_opts: VerificationSettings,
    on_log: LogCallback,
) -> Tuple[Optional[GeneratedArtifact], bool]:
    """Verify EPUB bytes if enabled and save to out_path unless blocked.

    Returns (artifact, blocked_by_verification).
    """
    existing = _check_existing_valid_artifact(
        out_path=out_path,
        output_dir=output_dir,
        title=title,
        author=author,
        overwrite_existing=verification_opts.overwrite_existing,
        on_log=on_log,
    )
    if existing is not None:
        return existing, False

    verification_summary: Optional[VerificationSummary] = None
    if verification_opts.verify_output:
        verification = verify_epub_bytes(data, source=f"{out_base}.epub")
        verification_summary = verification_to_model(verification)
        _log_verification_summary(verification_summary, on_log)
        if not verification.valid and verification_opts.block_invalid_output:
            on_log(
                "error",
                "Skipped saving corrupt EPUB. Disable 'Skip corrupt EPUBs' to save anyway.",
            )
            return None, True

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(data)

    rel = _relative_posix(output_dir, out_path)
    if verification_summary is not None:
        verification_summary.source = rel
    on_log("success", f"Saved EPUB: {rel}")
    return (
        GeneratedArtifact(
            file_name=os.path.basename(out_path),
            relative_path=rel,
            title=title,
            author=author,
            size_bytes=len(data),
            reused_existing=False,
            verification=verification_summary,
        ),
        False,
    )


def run_single_epub_job(
    req: SingleJobRequest,
    output_dir: str = DEFAULT_OUTPUT_DIR,
    on_progress: ProgressCallback = _noop_progress,
    on_log: LogCallback = _noop_log,
    cancel_event: Optional[threading.Event] = None,
    fetcher: Callable[[str], str] = fetch_html_cached,
) -> JobResult:
    """Execute a Single EPUB workflow (Manual URLs or Crawl from URL)."""
    _check_cancelled(cancel_event)
    start_html_for_meta: Optional[str] = None
    name_map: Dict[str, str] = {}
    discovered_items: List[DiscoveredItem] = []

    if req.mode == "manual":
        raw_urls = [u.strip() for u in req.urls if u.strip()]
    else:
        start_url = req.start_url.strip()
        if not start_url:
            raise WorkflowValidationError("Please enter a start URL.")
        if not is_allowed_url(start_url, allow_outside=req.allow_outside):
            raise WorkflowValidationError("Start URL is not allowed.")
        on_progress("discovering", 0, 1, "Discovering chapter links…")
        on_log("info", f"Discovering links from {start_url}…")
        discovery = discover_crawl_targets(
            CrawlDiscoveryRequest(
                start_url=start_url,
                max_depth=req.max_depth,
                max_pages=req.max_pages,
                include_pattern=req.include_pattern,
                exclude_pattern=req.exclude_pattern,
                allow_outside=req.allow_outside,
            ),
            fetcher=fetcher,
        )
        discovered_items = discovery.items
        if discovery.note:
            on_log("success" if not discovery.landing_included else "info", discovery.note)
        try:
            start_html_for_meta = fetcher(start_url)
        except Exception:
            start_html_for_meta = None
        if start_html_for_meta:
            pairs = extract_lesson_pairs_from_book_page(start_url, start_html_for_meta)
            name_map = {url: name for name, url in pairs}
        raw_urls = [item.url for item in discovery.items] or [start_url]

    if req.selected_urls is not None:
        selected_set = {u.strip() for u in req.selected_urls if u.strip()}
        raw_urls = [u for u in raw_urls if u in selected_set]

    if not raw_urls:
        raise WorkflowValidationError("Please provide at least one URL.")

    urls = list(
        dict.fromkeys(
            u for u in raw_urls if is_allowed_url(u, allow_outside=req.allow_outside)
        )
    )
    if not urls:
        raise WorkflowValidationError("No valid URLs to process.")

    if not discovered_items:
        discovered_items = [
            DiscoveredItem(
                title=name_map.get(u) or pretty_display_name_from_url(u),
                url=u,
                kind="chapter",
            )
            for u in urls
        ]

    author_meta: Optional[str] = None
    raw_full_title: Optional[str] = None
    meta_title_only: Optional[str] = None
    landing_item: Optional[Tuple[str, str, str]] = None

    if start_html_for_meta:
        raw_full_title, meta_title_only, author_meta = parse_title_author_from_html(
            start_html_for_meta
        )
        landing_item = extract_landing_page_item(
            req.start_url.strip(),
            start_html_for_meta,
            title=meta_title_only or raw_full_title,
        )
        early_base = build_output_basename(
            raw_full_title, meta_title_only, author_meta, start_html_for_meta
        )
        early_path = resolve_output_path(output_dir, early_base, author=author_meta)
        early_existing = _check_existing_valid_artifact(
            out_path=early_path,
            output_dir=output_dir,
            title=raw_full_title or meta_title_only or early_base,
            author=author_meta,
            overwrite_existing=req.verification.overwrite_existing,
            on_log=on_log,
        )
        if early_existing is not None:
            on_progress("completed", 1, 1, "Reused existing verified EPUB")
            return JobResult(
                artifacts=[early_existing],
                skipped_count=1,
                discovered_items=discovered_items,
            )

    items = fetch_chapters(
        urls,
        name_map=name_map,
        throttle_min=req.throttle_min if req.mode == "crawl" else 0.0,
        debug=req.debug,
        on_progress=on_progress,
        on_log=on_log,
        cancel_event=cancel_event,
        fetcher=fetcher,
    )
    if landing_item is not None and all(u != req.start_url.strip() for _, u, _ in items):
        items.insert(0, landing_item)

    if not items:
        raise WorkflowValidationError("No items extracted. Please check the URLs.")

    book_title: Optional[str] = raw_full_title or meta_title_only
    cover_image: Optional[Tuple[str, bytes]] = None
    if start_html_for_meta and req.media.extract_covers:
        cover_image = extract_cover_image(start_html_for_meta, req.start_url.strip())

    if not book_title:
        try:
            first_html = fetcher(urls[0])
            rf, to, first_author = parse_title_author_from_html(first_html)
            book_title = rf or to or "eBanglaLibrary Collection"
            author_meta = author_meta or first_author
            if not cover_image and req.media.extract_covers:
                cover_image = extract_cover_image(first_html, urls[0])
        except Exception:
            book_title = "eBanglaLibrary Collection"

    on_progress("building", len(urls), len(urls), f"Building EPUB from {len(items)} chapter(s)…")
    on_log("success", f"Collected {len(items)} chapter(s). Building EPUB…")
    if cover_image:
        on_log(
            "info",
            f"Cover image: {cover_image[0].split('/')[-1]} ({len(cover_image[1])} bytes)",
        )
    else:
        on_log("info", "No cover image will be included in this EPUB.")

    data, author = make_epub(
        book_title,
        items,
        author=author_meta,
        cover_image=cover_image,
        embed_images=req.media.embed_images,
    )
    out_base = build_output_basename(
        raw_full_title or book_title,
        meta_title_only,
        author_meta,
        start_html_for_meta,
    )
    out_path = resolve_output_path(output_dir, out_base, author=author)

    artifact, blocked = _verify_and_save_epub(
        data=data,
        out_path=out_path,
        output_dir=output_dir,
        out_base=out_base,
        title=book_title,
        author=author,
        verification_opts=req.verification,
        on_log=on_log,
    )
    if blocked or artifact is None:
        raise WorkflowValidationError(
            "Skipped saving corrupt EPUB. Disable 'Skip corrupt EPUBs' to save anyway."
        )

    on_progress("completed", 1, 1, f"Ready: {artifact.file_name}")
    return JobResult(
        artifacts=[artifact],
        skipped_count=1 if artifact.reused_existing else 0,
        discovered_items=discovered_items,
    )


def run_batch_epub_job(
    req: BatchJobRequest,
    output_dir: str = DEFAULT_OUTPUT_DIR,
    on_progress: ProgressCallback = _noop_progress,
    on_log: LogCallback = _noop_log,
    cancel_event: Optional[threading.Event] = None,
    fetcher: Callable[[str], str] = fetch_html_cached,
) -> JobResult:
    """Execute a Batch EPUB generation workflow from a Books or Authors index."""
    _check_cancelled(cancel_event)
    resolved_index_url = req.index_url.strip() or build_default_index_url(
        req.index_type, req.author_slug
    )
    if not resolved_index_url:
        raise WorkflowValidationError("Please enter the books index URL.")
    if not is_allowed_url(resolved_index_url, allow_outside=False):
        raise WorkflowValidationError(
            "Batch index URL must be a valid ebanglalibrary.com HTTP(S) URL."
        )

    discovered_items: List[DiscoveredItem] = []
    if req.selected_book_urls:
        book_urls = list(
            dict.fromkeys(
                u.strip()
                for u in req.selected_book_urls
                if u.strip() and is_allowed_url(u.strip(), allow_outside=False)
            )
        )
        if not book_urls:
            raise WorkflowValidationError("No valid book URLs to process.")
        for bu in book_urls:
            title = pretty_display_name_from_url(bu)
            try:
                bh = fetcher(bu)
                rf, to, _ = parse_title_author_from_html(bh)
                title = rf or to or title
            except Exception:
                pass
            discovered_items.append(DiscoveredItem(title=title, url=bu, kind="book"))
    else:
        on_progress("discovering", 0, 1, "Discovering books from index…")
        on_log("info", f"Discovering books from {resolved_index_url}…")
        discovery = discover_batch_targets(
            BatchDiscoveryRequest(
                index_type=req.index_type,
                author_slug=req.author_slug,
                index_url=resolved_index_url,
                max_index_pages=req.max_index_pages,
                max_books=req.max_books,
                resolve_titles=True,
            ),
            fetcher=fetcher,
        )
        discovered_items = discovery.items
        book_urls = [item.url for item in discovery.items]
        on_log("success", f"Discovered {len(book_urls)} book(s).")

    if not book_urls:
        raise WorkflowValidationError("No books discovered from the index.")

    os.makedirs(output_dir, exist_ok=True)
    artifacts: List[GeneratedArtifact] = []
    skipped_count = 0
    failed_count = 0
    total_books = len(book_urls)

    for b_idx, item in enumerate(discovered_items, start=1):
        _check_cancelled(cancel_event)
        book_url = item.url
        resolved_label = item.title
        on_progress("batch", b_idx - 1, total_books, f"Book {b_idx}/{total_books}: {resolved_label}")
        on_log("info", f"Book {b_idx}/{total_books}: {resolved_label}")

        try:
            book_html = fetcher(book_url)
            raw_full_title, meta_title_only, meta_author = parse_title_author_from_html(
                book_html
            )
            book_title = raw_full_title or meta_title_only or "eBanglaLibrary Book"
            out_base = build_output_basename(
                raw_full_title, meta_title_only, meta_author, book_html
            )
            out_path = resolve_output_path(output_dir, out_base, author=meta_author)

            early_existing = _check_existing_valid_artifact(
                out_path=out_path,
                output_dir=output_dir,
                title=book_title,
                author=meta_author,
                overwrite_existing=req.verification.overwrite_existing,
                on_log=on_log,
            )
            if early_existing is not None:
                artifacts.append(early_existing)
                skipped_count += 1
                on_progress("batch", b_idx, total_books, f"Skipped existing: {resolved_label}")
                if req.throttle_min and b_idx < total_books:
                    _interruptible_sleep(req.throttle_min * 60.0, cancel_event)
                continue

            cover_image: Optional[Tuple[str, bytes]] = None
            if req.media.extract_covers:
                try:
                    cover_image = extract_cover_image(book_html, book_url)
                except Exception as exc:
                    on_log("warning", f"Cover extraction failed for '{book_title}': {exc}")

            pairs = extract_lesson_pairs_from_book_page(book_url, book_html)
            lesson_name_map = {url: name for name, url in pairs}
            lessons = extract_lessons_from_book_page(book_url, book_html)[: req.per_book_cap]
            landing_item = extract_landing_page_item(
                book_url,
                book_html,
                title=meta_title_only or raw_full_title,
            )
            chapter_items = (
                fetch_chapters(
                    lessons,
                    name_map=lesson_name_map,
                    throttle_min=0.0,
                    debug=req.debug,
                    on_log=on_log,
                    cancel_event=cancel_event,
                    fetcher=fetcher,
                )
                if lessons
                else []
            )
            if landing_item is not None and all(u != book_url for _, u, _ in chapter_items):
                chapter_items.insert(0, landing_item)

            if not chapter_items:
                on_log("warning", f"No chapters extracted for book: {book_url}")
                failed_count += 1
            else:
                data, author = make_epub(
                    book_title,
                    chapter_items,
                    author=meta_author,
                    cover_image=cover_image,
                    embed_images=req.media.embed_images,
                )
                final_path = resolve_output_path(output_dir, out_base, author=author)
                artifact, blocked = _verify_and_save_epub(
                    data=data,
                    out_path=final_path,
                    output_dir=output_dir,
                    out_base=out_base,
                    title=book_title,
                    author=author,
                    verification_opts=req.verification,
                    on_log=on_log,
                )
                if blocked or artifact is None:
                    failed_count += 1
                else:
                    artifacts.append(artifact)
                    if artifact.reused_existing:
                        skipped_count += 1
        except JobCancelledError:
            raise
        except Exception as exc:
            failed_count += 1
            on_log("error", f"Book failed: {book_url} ({exc})")

        on_progress("batch", b_idx, total_books, f"Completed book {b_idx}/{total_books}")
        if req.throttle_min and b_idx < total_books:
            _interruptible_sleep(req.throttle_min * 60.0, cancel_event)

    generated_count = sum(1 for a in artifacts if not a.reused_existing)
    if generated_count > 0:
        on_log("success", f"Generated {generated_count} EPUB file(s).")
    elif skipped_count > 0 and failed_count == 0:
        on_log("info", f"All {skipped_count} valid EPUB(s) already existed.")
    else:
        on_log("error", "No EPUBs were generated.")

    return JobResult(
        artifacts=artifacts,
        skipped_count=skipped_count,
        failed_count=failed_count,
        discovered_items=discovered_items,
    )
