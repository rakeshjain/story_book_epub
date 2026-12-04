"""Unit and integration tests for decoupled services and FastAPI server."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from epub_builder import make_epub
from server import create_app
from services.cache import HtmlCache
from services.models import (
    BatchJobRequest,
    MediaSettings,
    SingleJobRequest,
    VerificationSettings,
)
from services.pipeline import (
    JobCancelledError,
    WorkflowValidationError,
    build_default_index_url,
    run_batch_epub_job,
    run_single_epub_job,
    safe_resolve_library_file,
    scan_library,
)


def _article_html(title: str, body: str, author: str = "সুকুমার রায়") -> str:
    return f"""
    <html>
      <head><title>{title} – {author}</title></head>
      <body>
        <article class="entry-content">
          <h1>{title}</h1>
          <p>{body}</p>
        </article>
      </body>
    </html>
    """


class ServiceLayerTests(unittest.TestCase):
    def test_html_cache_ttl_and_stats(self) -> None:
        cache = HtmlCache(ttl_seconds=60.0, max_entries=2)
        calls = 0

        def fake_fetch(url: str) -> str:
            nonlocal calls
            calls += 1
            return f"<html>{url}</html>"

        self.assertEqual(cache.get_or_fetch("https://a", fetcher=fake_fetch), "<html>https://a</html>")
        self.assertEqual(cache.get_or_fetch("https://a", fetcher=fake_fetch), "<html>https://a</html>")
        self.assertEqual(calls, 1)

        cache.set("https://b", "b")
        cache.set("https://c", "c")
        stats = cache.stats()
        self.assertEqual(stats["entries"], 2)
        self.assertEqual(stats["hits"], 1)
        self.assertEqual(stats["misses"], 1)
        self.assertEqual(cache.clear(), 2)

    def test_build_default_index_url(self) -> None:
        self.assertEqual(build_default_index_url("books"), "https://www.ebanglalibrary.com/books/")
        self.assertEqual(build_default_index_url("authors"), "https://www.ebanglalibrary.com/authors/")
        self.assertEqual(
            build_default_index_url("authors", "rabindranath tagore"),
            "https://www.ebanglalibrary.com/authors/rabindranath%20tagore/",
        )

    def test_safe_resolve_library_file_blocks_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            nested = Path(tmp) / "author"
            nested.mkdir()
            valid_epub = nested / "book.epub"
            valid_epub.write_bytes(b"PK")
            not_epub = Path(tmp) / "notes.txt"
            not_epub.write_text("hi", encoding="utf-8")

            resolved = safe_resolve_library_file(tmp, "author/book.epub")
            self.assertEqual(resolved, valid_epub.resolve())

            for bad in ("../etc/passwd", "/etc/passwd", "author/../notes.txt", "notes.txt"):
                with self.assertRaises((ValueError, FileNotFoundError)):
                    safe_resolve_library_file(tmp, bad)

    def test_single_manual_job_builds_reuses_and_overwrites(self) -> None:
        pages = {
            "https://www.ebanglalibrary.com/ch1": _article_html(
                "গল্প এক", "এটি একটি দীর্ঘ বাংলা গল্পের প্রথম অনুচ্ছেদ যা অর্থবহ পাঠ্য ধারণ করে।"
            ),
            "https://www.ebanglalibrary.com/ch2": "<html><body><div class='ld-lesson-status'>0% Complete</div></body></html>",
        }

        with tempfile.TemporaryDirectory() as tmp:
            logs = []
            req = SingleJobRequest(
                mode="manual",
                urls=[
                    "https://www.ebanglalibrary.com/ch1",
                    "https://www.ebanglalibrary.com/ch2",
                    "https://evil.example.com/skip",
                ],
                debug=True,
                media=MediaSettings(extract_covers=False, embed_images=False),
                verification=VerificationSettings(
                    verify_output=True, block_invalid_output=True, overwrite_existing=False
                ),
            )
            res1 = run_single_epub_job(
                req,
                output_dir=tmp,
                on_log=lambda lvl, msg: logs.append((lvl, msg)),
                fetcher=lambda u: pages[u],
            )
            self.assertEqual(len(res1.artifacts), 1)
            self.assertFalse(res1.artifacts[0].reused_existing)
            self.assertTrue(res1.artifacts[0].verification.valid)
            self.assertTrue(any(lvl == "debug" and "empty wrapper" in msg for lvl, msg in logs))

            # Second run with overwrite_existing=False reuses valid EPUB
            res2 = run_single_epub_job(
                req,
                output_dir=tmp,
                fetcher=lambda u: pages[u],
            )
            self.assertTrue(res2.artifacts[0].reused_existing)
            self.assertEqual(res2.skipped_count, 1)

            # Overwrite regenerates
            req_overwrite = req.model_copy(
                update={
                    "verification": VerificationSettings(
                        verify_output=True, block_invalid_output=True, overwrite_existing=True
                    )
                }
            )
            res3 = run_single_epub_job(
                req_overwrite,
                output_dir=tmp,
                fetcher=lambda u: pages[u],
            )
            self.assertFalse(res3.artifacts[0].reused_existing)

    def test_single_crawl_job_landing_fallback_and_cancellation(self) -> None:
        landing_url = "https://www.ebanglalibrary.com/books/my-story/"
        landing_html = _article_html(
            "মূল গল্প", "মূল পাতার ভেতরেই সম্পূর্ণ বাংলা গল্পের পাঠ্য রয়েছে যা সংরক্ষণযোগ্য।"
        )
        with tempfile.TemporaryDirectory() as tmp:
            req = SingleJobRequest(
                mode="crawl",
                start_url=landing_url,
                media=MediaSettings(extract_covers=False, embed_images=False),
            )
            with patch("services.pipeline.discover_links", return_value=[]):
                res = run_single_epub_job(
                    req,
                    output_dir=tmp,
                    fetcher=lambda _u: landing_html,
                )
            self.assertEqual(len(res.artifacts), 1)
            self.assertEqual(res.discovered_items[0].kind, "landing")

            cancel_event = threading.Event()
            cancel_event.set()
            with self.assertRaises(JobCancelledError):
                run_single_epub_job(
                    req,
                    output_dir=tmp,
                    cancel_event=cancel_event,
                    fetcher=lambda _u: landing_html,
                )

    def test_batch_job_runs_and_scans_library(self) -> None:
        book_url = "https://www.ebanglalibrary.com/books/book-one/"
        lesson_url = "https://www.ebanglalibrary.com/lessons/lesson-one/"
        book_html = """
        <html>
          <head><title>বই এক – রবীন্দ্রনাথ ঠাকুর</title></head>
          <body>
            <div class="ld-item-list">
              <a href="https://www.ebanglalibrary.com/lessons/lesson-one/">অধ্যায় ১</a>
            </div>
          </body>
        </html>
        """
        lesson_html = _article_html(
            "অধ্যায় ১", "প্রথম অধ্যায়ের বিস্তৃত বাংলা গদ্য পাঠ্য যা EPUB-এ যুক্ত হবে।"
        )
        pages = {book_url: book_html, lesson_url: lesson_html}

        with tempfile.TemporaryDirectory() as tmp:
            req = BatchJobRequest(
                index_type="books",
                throttle_min=0.0,
                media=MediaSettings(extract_covers=False, embed_images=False),
            )
            with patch("services.pipeline.discover_books_from_index", return_value=[book_url]):
                res = run_batch_epub_job(
                    req,
                    output_dir=tmp,
                    fetcher=lambda u: pages[u],
                )
            self.assertEqual(len(res.artifacts), 1)
            self.assertEqual(res.failed_count, 0)

            scanned = scan_library(tmp)
            self.assertEqual(len(scanned), 1)
            self.assertTrue(scanned[0].verification.valid)


class FastApiTests(unittest.TestCase):
    def test_library_metrics_and_download_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data, _ = make_epub(
                "পরীক্ষা বই",
                [("অধ্যায় ১", "https://www.ebanglalibrary.com/1", "<p>বাংলা পাঠ্য</p>")],
                author="অজানা লেখক",
                embed_images=False,
            )
            target = Path(tmp) / "অজানা লেখক" / "পরীক্ষা বই.epub"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

            app = create_app(output_dir=tmp, frontend_dist=Path(tmp) / "no_dist")
            client = TestClient(app)

            health = client.get("/api/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.json(), {"status": "ok"})

            metrics = client.get("/api/metrics").json()
            self.assertEqual(metrics["library_count"], 1)
            self.assertEqual(metrics["valid_count"], 1)

            lib = client.get("/api/library").json()
            self.assertEqual(lib["total"], 1)
            rel_path = lib["items"][0]["relative_path"]

            dl = client.get("/api/library/download", params={"path": rel_path})
            self.assertEqual(dl.status_code, 200)
            self.assertEqual(dl.headers["content-type"], "application/epub+zip")
            self.assertEqual(dl.content, data)

            bad_dl = client.get("/api/library/download", params={"path": "../secret.epub"})
            self.assertEqual(bad_dl.status_code, 400)

            missing_dl = client.get("/api/library/download", params={"path": "missing.epub"})
            self.assertEqual(missing_dl.status_code, 404)

    def test_job_lifecycle_validation_and_sse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(output_dir=tmp, frontend_dist=Path(tmp) / "no_dist")
            client = TestClient(app)

            bad = client.post("/api/jobs/single", json={"mode": "manual", "urls": []})
            self.assertEqual(bad.status_code, 422)
            self.assertIn("error", bad.json())

            html = _article_html(
                "একক গল্প", "এখানে একটি সম্পূর্ণ বাংলা গল্প রয়েছে যা পরীক্ষা করার জন্য যথেষ্ট।"
            )
            with patch("services.pipeline.fetch_html_cached", return_value=html):
                with patch("services.job_manager.run_single_epub_job") as mock_runner:
                    from services.models import GeneratedArtifact, JobResult

                    mock_runner.return_value = JobResult(
                        artifacts=[
                            GeneratedArtifact(
                                file_name="test.epub",
                                relative_path="test.epub",
                                title="একক গল্প",
                                author=None,
                                size_bytes=123,
                            )
                        ]
                    )
                    started = client.post(
                        "/api/jobs/single",
                        json={
                            "mode": "manual",
                            "urls": ["https://www.ebanglalibrary.com/story"],
                        },
                    )
                    self.assertEqual(started.status_code, 202)
                    job_id = started.json()["job_id"]

                    for _ in range(30):
                        snap = client.get(f"/api/jobs/{job_id}").json()
                        if snap["status"] in ("completed", "failed", "cancelled"):
                            break
                        time.sleep(0.02)
                    self.assertEqual(snap["status"], "completed")

                    sse = client.get(f"/api/jobs/{job_id}/events")
                    self.assertEqual(sse.status_code, 200)
                    self.assertIn("event: snapshot", sse.text)


if __name__ == "__main__":
    unittest.main()
