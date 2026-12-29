"""Unit tests for epub_verifier."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from typing import Dict, List, Tuple

from ebooklib import epub

import epub_verifier


def _build_valid_epub_bytes(with_image: bool = False) -> bytes:
    book = epub.EpubBook()
    book.set_identifier("urn:uuid:test-id-001")
    book.set_title("Test Bengali Book")
    book.set_language("bn")
    book.add_author("Test Author")
    book.set_direction("ltr")
    book.add_metadata("DC", "date", "2026-01-01")
    book.add_metadata("DC", "publisher", "Test Press")
    book.add_metadata(None, "meta", "", others={"property": "rendition:layout", "content": "reflowable"})
    book.add_metadata(None, "meta", "", others={"property": "rendition:spread", "content": "none"})
    book.add_metadata(None, "meta", "", others={"property": "rendition:orientation", "content": "portrait"})
    book.add_metadata(None, "meta", "", others={"property": "rendition:viewport", "content": "width=1000, height=1200"})

    stylesheet = epub.EpubItem(
        uid="style",
        file_name="style.css",
        media_type="text/css",
        content=b"body { font-family: serif; }",
    )
    book.add_item(stylesheet)

    if with_image:
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        img_item = epub.EpubItem(
            uid="img1",
            file_name="images/pic.png",
            media_type="image/png",
            content=png_bytes,
        )
        book.add_item(img_item)
        body_extra = '<p><img src="images/pic.png" alt="pic"/></p>'
    else:
        body_extra = "<p>First chapter body.</p>"

    ch1 = epub.EpubHtml(title="Chapter 1", file_name="chap_001.xhtml", lang="bn")
    ch1.set_content(
        f'<article epub:type="bodymatter chapter" role="document">'
        f'<h1>Chapter 1</h1>{body_extra}</article>'
    )
    ch1.add_item(stylesheet)
    book.add_item(ch1)
    book.toc = (ch1,)
    book.spine = ["nav", ch1]
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())

    buf = io.BytesIO()
    ok = epub.write_epub(buf, book, options={"raise_exceptions": True})
    assert ok
    return buf.getvalue()


def _rebuild_zip(
    raw_epub: bytes,
    *,
    drop: Tuple[str, ...] = (),
    replace: Dict[str, bytes] | None = None,
    extra: List[Tuple[str, bytes, int]] | None = None,
    mimetype_first: bool = True,
    mimetype_compress: int = zipfile.ZIP_STORED,
) -> bytes:
    replace = replace or {}
    extra = extra or []
    entries: List[Tuple[str, bytes, int]] = []
    with zipfile.ZipFile(io.BytesIO(raw_epub), "r") as src:
        for info in src.infolist():
            if info.filename in drop:
                continue
            data = replace.get(info.filename, src.read(info.filename))
            comp = (
                mimetype_compress
                if info.filename == "mimetype"
                else info.compress_type
            )
            entries.append((info.filename, data, comp))

    if not mimetype_first:
        entries.sort(key=lambda item: item[0] == "mimetype")

    entries.extend(extra)

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for name, data, comp in entries:
            dst.writestr(name, data, compress_type=comp)
    return out.getvalue()


class EpubVerifierTests(unittest.TestCase):
    def test_valid_epub_passes(self) -> None:
        data = _build_valid_epub_bytes(with_image=True)
        res = epub_verifier.verify_epub_bytes(data, source="valid.epub")
        self.assertTrue(res.valid, msg=res.issues)
        self.assertEqual(res.errors, [])
        self.assertEqual(res.warnings, [])
        self.assertEqual(res.stats["title"], "Test Bengali Book")
        self.assertTrue(res.stats["has_nav"])
        self.assertTrue(res.stats["has_ncx"])

    def test_empty_and_non_zip_inputs_fail(self) -> None:
        empty_res = epub_verifier.verify_epub_bytes(b"")
        self.assertFalse(empty_res.valid)
        self.assertEqual({i.code for i in empty_res.errors}, {"EMPTY_FILE"})

        bad_zip_res = epub_verifier.verify_epub_bytes(b"not a zip archive")
        self.assertFalse(bad_zip_res.valid)
        self.assertEqual({i.code for i in bad_zip_res.errors}, {"INVALID_ZIP"})

    def test_mimetype_rules_enforced(self) -> None:
        base = _build_valid_epub_bytes()

        not_first = _rebuild_zip(base, mimetype_first=False)
        res1 = epub_verifier.verify_epub_bytes(not_first)
        self.assertFalse(res1.valid)
        self.assertIn("MIMETYPE_NOT_FIRST", {i.code for i in res1.errors})

        compressed = _rebuild_zip(base, mimetype_compress=zipfile.ZIP_DEFLATED)
        res2 = epub_verifier.verify_epub_bytes(compressed)
        self.assertFalse(res2.valid)
        self.assertIn("MIMETYPE_COMPRESSED", {i.code for i in res2.errors})

        wrong_content = _rebuild_zip(base, replace={"mimetype": b"text/plain"})
        res3 = epub_verifier.verify_epub_bytes(wrong_content)
        self.assertFalse(res3.valid)
        self.assertIn("INVALID_MIMETYPE_CONTENT", {i.code for i in res3.errors})

    def test_missing_nav_detected(self) -> None:
        base = _build_valid_epub_bytes()
        corrupt = _rebuild_zip(base, drop=("EPUB/nav.xhtml",))
        res = epub_verifier.verify_epub_bytes(corrupt)
        self.assertFalse(res.valid)
        codes = {i.code for i in res.errors}
        self.assertIn("MISSING_MANIFEST_FILE", codes)
        self.assertIn("MISSING_EPUB3_NAV", codes)
        self.assertIn("MISSING_SPINE_FILE", codes)

    def test_duplicate_zip_and_manifest_entries_detected(self) -> None:
        base = _build_valid_epub_bytes()
        with zipfile.ZipFile(io.BytesIO(base), "r") as zf:
            opf = zf.read("EPUB/content.opf").decode("utf-8")

        dup_opf = opf.replace(
            '<item href="chap_001.xhtml" id="chapter_0" media-type="application/xhtml+xml"/>',
            '<item href="chap_001.xhtml" id="chapter_0" media-type="application/xhtml+xml"/>'
            '<item href="chap_001.xhtml" id="chapter_0" media-type="application/xhtml+xml"/>',
        )
        corrupt = _rebuild_zip(
            base,
            replace={"EPUB/content.opf": dup_opf.encode("utf-8")},
            extra=[("EPUB/chap_001.xhtml", b"<html/>", zipfile.ZIP_DEFLATED)],
        )
        res = epub_verifier.verify_epub_bytes(corrupt)
        self.assertFalse(res.valid)
        codes = {i.code for i in res.errors}
        self.assertIn("DUPLICATE_ZIP_ENTRY", codes)
        self.assertIn("DUPLICATE_MANIFEST_ID", codes)
        self.assertIn("DUPLICATE_MANIFEST_HREF", codes)

    def test_malformed_xhtml_detected(self) -> None:
        base = _build_valid_epub_bytes()
        bad_xhtml = b"<?xml version='1.0' encoding='utf-8'?><html xmlns='http://www.w3.org/1999/xhtml'><body><p>A & B</p></body></html>"
        corrupt = _rebuild_zip(base, replace={"EPUB/chap_001.xhtml": bad_xhtml})
        res = epub_verifier.verify_epub_bytes(corrupt)
        self.assertFalse(res.valid)
        self.assertIn("INVALID_XHTML", {i.code for i in res.errors})

    def test_missing_local_image_and_empty_src_detected(self) -> None:
        base = _build_valid_epub_bytes()
        xhtml_missing_img = (
            b"<?xml version='1.0' encoding='utf-8'?>"
            b"<html xmlns='http://www.w3.org/1999/xhtml'><body>"
            b"<img src='images/missing.jpg' alt='m'/>"
            b"<img src='' alt='empty'/>"
            b"</body></html>"
        )
        corrupt = _rebuild_zip(base, replace={"EPUB/chap_001.xhtml": xhtml_missing_img})
        res = epub_verifier.verify_epub_bytes(corrupt)
        self.assertFalse(res.valid)
        self.assertIn("MISSING_IMAGE_ASSET", {i.code for i in res.errors})
        self.assertIn("EMPTY_IMAGE_SRC", {i.code for i in res.warnings})

    def test_broken_ncx_and_guide_links_detected(self) -> None:
        base = _build_valid_epub_bytes()
        with zipfile.ZipFile(io.BytesIO(base), "r") as zf:
            ncx = zf.read("EPUB/toc.ncx").decode("utf-8")
            opf = zf.read("EPUB/content.opf").decode("utf-8")

        bad_ncx = ncx.replace("chap_001.xhtml", "does_not_exist.xhtml")
        bad_opf = opf.replace(
            "</package>",
            '<guide><reference type="cover" title="Cover" href="missing_cover.xhtml"/></guide></package>',
        )
        corrupt = _rebuild_zip(
            base,
            replace={
                "EPUB/toc.ncx": bad_ncx.encode("utf-8"),
                "EPUB/content.opf": bad_opf.encode("utf-8"),
            },
        )
        res = epub_verifier.verify_epub_bytes(corrupt)
        self.assertFalse(res.valid)
        codes = {i.code for i in res.errors}
        self.assertIn("BROKEN_NCX_LINK", codes)
        self.assertIn("BROKEN_GUIDE_REF", codes)

    def test_file_directory_and_cli(self) -> None:
        valid_bytes = _build_valid_epub_bytes()
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            good_path = tmp / "good.epub"
            good_path.write_bytes(valid_bytes)

            results = epub_verifier.verify_epub_directory(tmp)
            self.assertEqual(len(results), 1)
            self.assertTrue(results[0].valid)

            out_buf = io.StringIO()
            with redirect_stdout(out_buf):
                rc = epub_verifier._main([str(tmp), "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(out_buf.getvalue())
            self.assertEqual(len(payload), 1)
            self.assertTrue(payload[0]["valid"])

            bad_path = tmp / "bad.epub"
            bad_path.write_bytes(_rebuild_zip(valid_bytes, drop=("META-INF/container.xml",)))
            with redirect_stdout(io.StringIO()):
                rc_bad = epub_verifier._main([str(tmp)])
            self.assertEqual(rc_bad, 1)


if __name__ == "__main__":
    unittest.main()
