"""Security and abuse-case tests for SSRF, sanitization, EPUB parsing, and API hardening."""

from __future__ import annotations

import io
import socket
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import epub_builder
import epub_verifier
import scraper
from server import create_app
from services.job_manager import JobCapacityError, JobManager
from services.models import BatchDiscoveryRequest, CrawlDiscoveryRequest
from services.pipeline import (
    WorkflowValidationError,
    build_default_index_url,
    discover_batch_targets,
    discover_crawl_targets,
    safe_resolve_library_file,
    scan_library,
)


class SsrfAndOutboundTests(unittest.TestCase):
    def test_is_allowed_url_blocks_internal_and_unsafe_urls_even_with_allow_outside(self) -> None:
        unsafe_urls = [
            "http://127.0.0.1:8000/api/metrics",
            "http://localhost/admin",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/",
            "http://[::1]/",
            "http://user:pass@www.ebanglalibrary.com/",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "http://metadata.internal/computeMetadata/v1/",
        ]
        for url in unsafe_urls:
            self.assertFalse(scraper.is_allowed_url(url, allow_outside=False), msg=url)
            self.assertFalse(scraper.is_allowed_url(url, allow_outside=True), msg=url)

    def test_validate_outbound_url_blocks_dns_resolving_to_private_or_loopback(self) -> None:
        fake_addrinfo = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443)),
        ]
        with patch("scraper.socket.getaddrinfo", return_value=fake_addrinfo):
            with self.assertRaises(ValueError):
                scraper.validate_outbound_url("https://rebind.example.org/hook", resolve_dns=True)

        fake_v4_mapped = [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::ffff:127.0.0.1", 443, 0, 0)),
        ]
        with patch("scraper.socket.getaddrinfo", return_value=fake_v4_mapped):
            with self.assertRaises(ValueError):
                scraper.validate_outbound_url("https://v6.example.org/", resolve_dns=True)

    def test_redirect_to_loopback_blocked(self) -> None:
        redirect_resp = MagicMock()
        redirect_resp.status_code = 302
        redirect_resp.headers = {"Location": "http://127.0.0.1:8000/api/metrics"}

        sess = MagicMock()
        sess.get.return_value = redirect_resp

        public_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        with patch("scraper.socket.getaddrinfo", return_value=public_addr):
            with self.assertRaises(ValueError):
                scraper._get_with_safe_redirects(
                    sess, "https://www.ebanglalibrary.com/books/a/", timeout=5, max_bytes=1024
                )
        redirect_resp.close.assert_called_once()

    def test_response_size_limit_enforced(self) -> None:
        resp = MagicMock()
        resp.headers = {}
        resp.iter_content.return_value = [b"a" * 600, b"b" * 600]
        with self.assertRaises(ValueError):
            scraper._read_bounded_response(resp, max_bytes=1000)

    def test_discovery_rejects_ssrf_and_off_domain_batch_urls(self) -> None:
        with self.assertRaises(WorkflowValidationError):
            discover_crawl_targets(
                CrawlDiscoveryRequest(
                    start_url="http://169.254.169.254/latest/meta-data/",
                    allow_outside=True,
                ),
                fetcher=lambda _u: (_ for _ in ()).throw(AssertionError("should not fetch")),
            )

        with self.assertRaises(WorkflowValidationError):
            discover_batch_targets(
                BatchDiscoveryRequest(index_url="https://evil.example.org/books/"),
                fetcher=lambda _u: (_ for _ in ()).throw(AssertionError("should not fetch")),
            )

    def test_build_default_index_url_escapes_slashes_in_author_slug(self) -> None:
        url = build_default_index_url("authors", "../../admin")
        self.assertEqual(
            url, "https://www.ebanglalibrary.com/authors/..%2F..%2Fadmin/"
        )


class SanitizationAndEpubVerifierSecurityTests(unittest.TestCase):
    def test_sanitize_strips_event_handlers_svg_and_javascript_uris(self) -> None:
        dirty = """
        <div>
          <p onclick="alert(1)">নিরাপদ বাংলা পাঠ্য</p>
          <a href="javascript:alert(1)">bad link</a>
          <a href="java\nscript:alert(2)">obfuscated</a>
          <a href="https://www.ebanglalibrary.com/ok">good link</a>
          <img src="javascript:alert(3)" onerror="alert(4)" />
          <svg onload="alert(5)"><script>alert(6)</script></svg>
          <iframe src="https://evil.example/"></iframe>
        </div>
        """
        cleaned = scraper.sanitize_article_html(dirty)
        self.assertIn("নিরাপদ বাংলা পাঠ্য", cleaned)
        self.assertIn('href="https://www.ebanglalibrary.com/ok"', cleaned)
        self.assertNotIn("onclick", cleaned)
        self.assertNotIn("onerror", cleaned)
        self.assertNotIn("onload", cleaned)
        self.assertNotIn("javascript:", cleaned)
        self.assertNotIn("<svg", cleaned)
        self.assertNotIn("<iframe", cleaned)

        data, _ = epub_builder.make_epub(
            "Sanitize\x00Test",
            [("Ch\x07 1", "https://www.ebanglalibrary.com/1", dirty)],
            author="Auth\x1f",
            embed_images=False,
        )
        res = epub_verifier.verify_epub_bytes(data)
        self.assertTrue(res.valid, msg=res.issues)
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            chap = zf.read("EPUB/chap_001.xhtml").decode("utf-8")
            self.assertNotIn("javascript:", chap)
            self.assertNotIn("onerror", chap)
            self.assertNotIn("<svg", chap)

    def test_is_valid_image_bytes_rejects_svg_or_html_masquerade(self) -> None:
        with patch.object(scraper, "_PIL_OK", False):
            self.assertFalse(
                scraper.is_valid_image_bytes(b"<svg onload=alert(1)/>", "image/svg+xml")
            )
            self.assertFalse(
                scraper.is_valid_image_bytes(b"<html>bad</html>", "image/jpeg")
            )
            self.assertTrue(
                scraper.is_valid_image_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8, "image/png")
            )

    def test_verifier_blocks_xml_entity_and_zip_entry_limits(self) -> None:
        data, _ = epub_builder.make_epub(
            "Test",
            [("Ch 1", "https://www.ebanglalibrary.com/1", "<p>বাংলা</p>")],
            embed_images=False,
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data), "r") as src, zipfile.ZipFile(buf, "w") as dst:
            for info in src.infolist():
                content = src.read(info.filename)
                if info.filename == "EPUB/content.opf":
                    content = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY lol "lol">]>' + content.split(b"?>", 1)[-1]
                dst.writestr(info.filename, content, compress_type=info.compress_type)

        res = epub_verifier.verify_epub_bytes(buf.getvalue())
        self.assertFalse(res.valid)
        self.assertIn("UNSAFE_XML_ENTITY", {i.code for i in res.errors})

        with patch.object(epub_verifier, "MAX_ZIP_ENTRIES", 2):
            bomb_res = epub_verifier.verify_epub_bytes(data)
            self.assertFalse(bomb_res.valid)
            self.assertIn("ARCHIVE_TOO_LARGE", {i.code for i in bomb_res.errors})


class ApiAndPathHardeningTests(unittest.TestCase):
    def test_security_headers_and_sanitized_metrics_output_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(output_dir=tmp, frontend_dist=Path(tmp) / "no_dist")
            client = TestClient(app)

            res = client.get("/api/metrics")
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.headers["x-content-type-options"], "nosniff")
            self.assertEqual(res.headers["x-frame-options"], "DENY")
            self.assertEqual(res.headers["referrer-policy"], "no-referrer")
            self.assertIn("default-src 'self'", res.headers["content-security-policy"])

            body = res.json()
            self.assertNotIn(os_sep_check := str(Path(tmp).resolve().parent), body["output_dir"])
            self.assertEqual(body["output_dir"], Path(tmp).name)
            self.assertTrue(os_sep_check)

    def test_safe_resolve_and_scan_library_block_symlinks_and_null_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            outside_epub = Path(outside) / "secret.epub"
            outside_epub.write_bytes(b"PK")
            link_path = Path(tmp) / "escape.epub"
            link_path.symlink_to(outside_epub)

            with self.assertRaises(ValueError):
                safe_resolve_library_file(tmp, "book\x00.epub")
            with self.assertRaises(ValueError):
                safe_resolve_library_file(tmp, "author\\book.epub")
            with self.assertRaises(ValueError):
                safe_resolve_library_file(tmp, "escape.epub")

            # scan_library must skip symlinks escaping output_dir instead of raising ValueError
            self.assertEqual(scan_library(tmp), [])

    def test_api_rejects_ssrf_and_enforces_job_concurrency_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(output_dir=tmp, frontend_dist=Path(tmp) / "no_dist")
            client = TestClient(app)

            bad_crawl = client.post(
                "/api/discover/crawl",
                json={"start_url": "http://127.0.0.1:8000/api/health", "allow_outside": True},
            )
            self.assertEqual(bad_crawl.status_code, 422)

            bad_batch = client.post(
                "/api/discover/batch",
                json={"index_url": "http://169.254.169.254/latest/meta-data/"},
            )
            self.assertEqual(bad_batch.status_code, 422)

            bad_regex = client.post(
                "/api/discover/crawl",
                json={
                    "start_url": "https://www.ebanglalibrary.com/books/a/",
                    "include_pattern": "a" * 300,
                },
            )
            self.assertEqual(bad_regex.status_code, 422)

    def test_job_manager_concurrency_cap_and_sanitized_unexpected_error(self) -> None:
        gate = threading.Event()
        jm = JobManager(max_concurrent_jobs=1, max_stored_jobs=5)

        def slow_runner(_rec):
            gate.wait(timeout=2.0)
            raise RuntimeError("/secret/internal/path leaked")

        snap = jm._start_worker("manual", slow_runner)
        try:
            with self.assertRaises(JobCapacityError):
                jm._start_worker("manual", slow_runner)
        finally:
            gate.set()

        for _ in range(50):
            latest = jm.get_job(snap.job_id)
            if latest and latest.status == "failed":
                break
            threading.Event().wait(0.02)

        assert latest is not None
        self.assertEqual(latest.status, "failed")
        self.assertNotIn("/secret/internal/path", latest.error or "")


if __name__ == "__main__":
    unittest.main()
