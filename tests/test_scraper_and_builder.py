"""Unit tests for scraper and epub_builder modules."""

from __future__ import annotations

import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import epub_builder
import epub_verifier
import scraper


class ScraperTests(unittest.TestCase):
    def test_sanitize_preserves_bengali_story_prose_and_removes_learndash(self) -> None:
        html = """
        <div class="ld-focus-content">
          <h1>গল্পের শিরোনাম</h1>
          <div class="ld-lesson-status"><span>0% Complete</span></div>
          <div class="ld-lesson-topic-list"><a href="/topics/1">Topic 1</a></div>
          <p>সে বলল, "তোমার মন্তব্য শুনে পরবর্তী দিন সকালেই রওনা হলাম।"</p>
          <p><a href="#respond">Leave a comment</a></p>
          <p>মন্তব্য করুন</p>
          <p><a href="/book">Back to Book</a></p>
          <img src="" data-src="https://cdn.ebanglalibrary.com/pic.png" alt="pic"/>
          <img src="" alt="broken"/>
        </div>
        """
        cleaned = scraper.sanitize_article_html(html)
        cleaned = scraper.strip_redundant_headings("গল্পের শিরোনাম", cleaned)

        self.assertIn("তোমার মন্তব্য শুনে পরবর্তী দিন সকালেই রওনা হলাম", cleaned)
        self.assertNotIn("0% Complete", cleaned)
        self.assertNotIn("Topic 1", cleaned)
        self.assertNotIn("Leave a comment", cleaned)
        self.assertNotIn("মন্তব্য করুন", cleaned)
        self.assertNotIn("Back to Book", cleaned)
        self.assertNotIn("<h1>গল্পের শিরোনাম</h1>", cleaned)
        self.assertIn('src="https://cdn.ebanglalibrary.com/pic.png"', cleaned)
        self.assertNotIn('alt="broken"', cleaned)

    def test_is_allowed_url_blocks_substring_bypass(self) -> None:
        self.assertTrue(scraper.is_allowed_url("https://www.ebanglalibrary.com/books/a/"))
        self.assertTrue(scraper.is_allowed_url("https://ebanglalibrary.com/books/a/"))
        self.assertFalse(scraper.is_allowed_url("https://evil.com/?next=ebanglalibrary.com"))
        self.assertFalse(scraper.is_allowed_url("javascript:alert(1)"))
        self.assertTrue(scraper.is_allowed_url("https://example.org/a", allow_outside=True))

    def test_discover_links_rejects_invalid_regex(self) -> None:
        with self.assertRaises(ValueError):
            scraper.discover_links("https://www.ebanglalibrary.com/", include_pattern="[unclosed")

    def test_discover_books_author_slug_scoped(self) -> None:
        author_html = """
        <html><body>
          <a href="/books/book-one/">Book One</a>
          <a href="/authors/target-author/page/2/">Page 2</a>
          <a href="/authors/other-author/">Other Author</a>
        </body></html>
        """
        page2_html = """
        <html><body>
          <a href="/books/book-two/">Book Two</a>
        </body></html>
        """
        other_html = """
        <html><body>
          <a href="/books/other-book/">Other Book</a>
        </body></html>
        """
        pages = {
            "https://www.ebanglalibrary.com/authors/target-author/": author_html,
            "https://www.ebanglalibrary.com/authors/target-author/page/2/": page2_html,
            "https://www.ebanglalibrary.com/authors/other-author/": other_html,
        }
        with patch("scraper.fetch_html", side_effect=lambda u: pages[u]):
            books = scraper.discover_books_from_index(
                "https://www.ebanglalibrary.com/authors/target-author/"
            )
        self.assertEqual(
            books,
            [
                "https://www.ebanglalibrary.com/books/book-one/",
                "https://www.ebanglalibrary.com/books/book-two/",
            ],
        )

    def test_cover_extraction_allows_wp_uploads_and_lazy_entry_images(self) -> None:
        self.assertFalse(
            scraper._should_skip_image_url(
                "https://cdn.ebanglalibrary.com/wp-content/uploads/2026/11/Niren-Bhaduri-Samagra-4.jpg.webp"
            )
        )
        self.assertTrue(
            scraper._should_skip_image_url("https://example.com/ads/banner.jpg")
        )
        self.assertTrue(
            scraper._should_skip_image_url("https://example.com/wp-includes/icon.png")
        )

        book_html = """
        <html>
          <head>
            <meta property="og:image" content="https://cdn.ebanglalibrary.com/wp-content/uploads/2026/11/Niren-Bhaduri-Samagra-4.jpg"/>
          </head>
          <body>
            <img class="entry-image size-large" src="data:image/svg+xml;base64,PHN2Zz4=" data-src="https://cdn.ebanglalibrary.com/wp-content/uploads/2026/11/Niren-Bhaduri-Samagra-4.jpg.webp"/>
          </body>
        </html>
        """
        jpg_bytes = b"\xff\xd8\xff\xe0" + b"\x00" * 32
        with patch("scraper.fetch_binary", return_value=(jpg_bytes, "image/jpeg")):
            cover = scraper.extract_cover_image(
                book_html, "https://www.ebanglalibrary.com/books/test/"
            )
        self.assertIsNotNone(cover)
        assert cover is not None
        self.assertEqual(
            cover[0],
            "https://cdn.ebanglalibrary.com/wp-content/uploads/2026/11/Niren-Bhaduri-Samagra-4.jpg",
        )
        self.assertEqual(cover[1], jpg_bytes)


class EpubBuilderTests(unittest.TestCase):
    def test_fs_safe_basename_and_path_traversal_guard(self) -> None:
        self.assertEqual(epub_builder.fs_safe_basename_from_title(".."), "ebanglalibrary")
        self.assertEqual(epub_builder.fs_safe_basename_from_title("CON"), "CON_")
        self.assertEqual(
            epub_builder.fs_safe_basename_from_title('কথা: "গল্প"?*'),
            "কথা_ _গল্প___",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            resolved = Path(
                epub_builder.resolve_output_path(root, "বই", author="../../etc")
            )
            self.assertIn(root, resolved.parents)

    def test_make_epub_with_cover_and_escaped_titles_passes_verifier(self) -> None:
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
        items = [
            ("Chapter 1 & Intro", "https://example.com/1", "<p>বাংলা গল্প</p>"),
            ("Chapter 2 <Part>", "https://example.com/2", "<p>দ্বিতীয় অধ্যায়</p>"),
        ]
        data, author = epub_builder.make_epub(
            book_title="নীরেন ভাদুড়ি & সমগ্র",
            items=items,
            author="সৌভিক চক্রবর্তী",
            cover_image=("https://cdn.ebanglalibrary.com/cover.png?v=1", png_bytes),
        )
        self.assertEqual(author, "সৌভিক চক্রবর্তী")
        res = epub_verifier.verify_epub_bytes(data, source="generated.epub")
        self.assertTrue(res.valid, msg=res.issues)
        self.assertEqual(res.errors, [])
        self.assertEqual(res.warnings, [])
        self.assertTrue(res.stats["has_cover"])
        self.assertTrue(res.stats["has_nav"])
        self.assertTrue(res.stats["has_ncx"])

    def test_make_epub_embeds_chapter_images_offline(self) -> None:
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        items = [
            (
                "Ch 1",
                "https://example.com/1",
                '<p>Text <img src="https://cdn.ebanglalibrary.com/fig.png" alt="fig"/></p>',
            )
        ]
        data, _ = epub_builder.make_epub(
            book_title="Image Book",
            items=items,
            embed_images=True,
            image_fetcher=lambda _u: (png_bytes, "image/png"),
        )
        res = epub_verifier.verify_epub_bytes(data, source="img.epub")
        self.assertTrue(res.valid, msg=res.issues)
        self.assertEqual(res.warnings, [])
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            self.assertIn("EPUB/images/img_001.png", zf.namelist())
            chap = zf.read("EPUB/chap_001.xhtml").decode("utf-8")
            self.assertIn('src="images/img_001.png"', chap)

    def test_make_epub_strips_comments_pi_and_boolean_attrs(self) -> None:
        # Regression test for EbookLib get_pages() TypeError on HtmlComment nodes
        items = [
            (
                "Ch 1",
                "https://example.com/1",
                "<div><!--/.ld-tabs--><p>Hello</p><!--/ld-focus-comments--></div>",
            ),
            (
                "Ch 2",
                "https://example.com/2",
                '<div><?xml-stylesheet href="x.css"?><div epub:type><p>World</p></div></div>',
            ),
            (
                "Ch 3",
                "https://example.com/3",
                "<!-- only a comment -->",
            ),
        ]
        data, _ = epub_builder.make_epub("Comment Regression", items)
        res = epub_verifier.verify_epub_bytes(data, source="comments.epub")
        self.assertTrue(res.valid, msg=res.issues)
        self.assertEqual(res.errors, [])
        self.assertEqual(res.warnings, [])

    def test_end_to_end_learndash_extract_build_verify(self) -> None:
        page_html = """
        <!DOCTYPE html>
        <html lang="bn">
        <head><title>তিতাস উদ্ধার - ১ – সৌভিক চক্রবর্তী</title></head>
        <body>
          <div class="ld-focus-content">
            <h1>তিতাস উদ্ধার - ১</h1>
            <!--/.ld-tabs-->
            <div class="ld-lesson-status">0% Complete</div>
            <p>সন্ধ্যার অন্ধকারে তিতাস নদীর পাড়ে দাঁড়িয়ে ছিল সে।</p>
            <p>আরও অনেক কথা বাকি ছিল, পরবর্তী অধ্যায়ে দেখা যাবে।</p>
            <!--/ld-focus-comments-->
          </div>
        </body>
        </html>
        """
        title, content_html = scraper.extract_content(
            "https://www.ebanglalibrary.com/topics/titas-1/", page_html
        )
        self.assertNotIn("<!--", content_html)
        data, _ = epub_builder.make_epub(
            "তিতাস সমগ্র",
            [(title, "https://www.ebanglalibrary.com/topics/titas-1/", content_html)],
            author="সৌভিক চক্রবর্তী",
        )
        res = epub_verifier.verify_epub_bytes(data, source="e2e.epub")
        self.assertTrue(res.valid, msg=res.issues)
        self.assertEqual(res.errors, [])


if __name__ == "__main__":
    unittest.main()
