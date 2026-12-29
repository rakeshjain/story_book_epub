"""Unit tests for scraper and epub_builder modules."""

from __future__ import annotations

import io
import json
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

    def test_read_pager_metadata_parses_total_items(self) -> None:
        pager_html = (
            '<div class="ld-pagination ld-pagination-page-course_content_shortcode" '
            'data-pager-results="{&quot;paged&quot;:1,&quot;total_items&quot;:102,'
            '&quot;total_pages&quot;:3,&quot;num&quot;:50}">'
            "<div></div></div>"
        )
        meta = scraper._read_pager_metadata(pager_html)
        self.assertEqual(meta.get("total_items"), 102)
        self.assertEqual(meta.get("total_pages"), 3)
        self.assertEqual(meta.get("num"), 50)

    def test_read_pager_metadata_empty_when_missing(self) -> None:
        self.assertEqual(scraper._read_pager_metadata("<html><body>no pager</body></html>"), {})

    def test_find_next_lesson_url_extracts_next_lesson(self) -> None:
        lesson_html = (
            '<html><body>'
            '<a class="button button-secondary button-small" href="/lessons/chapter-51/">Next Lesson</a>'
            "</body></html>"
        )
        url = scraper.find_next_lesson_url(
            "https://www.ebanglalibrary.com/lessons/chapter-50/", lesson_html
        )
        self.assertEqual(
            url, "https://www.ebanglalibrary.com/lessons/chapter-51/"
        )

    def test_find_next_lesson_url_returns_none_without_next(self) -> None:
        lesson_html = "<html><body><p>some content</p></body></html>"
        self.assertIsNone(
            scraper.find_next_lesson_url(
                "https://www.ebanglalibrary.com/lessons/chapter-50/", lesson_html
            )
        )

    def test_extract_lessons_from_book_page_large_book_follows_chain(self) -> None:
        # Book TOC reports 102 total items; first page lists 50 chapters.
        toc_html = (
            '<html><body>'
            '<div class="ld-pagination ld-pagination-page-course_content_shortcode" '
            'data-pager-results="{&quot;total_items&quot;:102,&quot;total_pages&quot;:3,'
            '&quot;num&quot;:50}">'
            '<a href="/lessons/chapter-1/">Chapter 1</a>'
            '<a href="/lessons/chapter-50/">Chapter 50</a>'
            "</div>"
            "</body></html>"
        )
        chain_html = (
            '<html><body>'
            '<a class="button button-secondary button-small" href="/lessons/chapter-51/">Next Lesson</a>'
            "</body></html>"
        )
        pages = {
            "https://www.ebanglalibrary.com/books/big-book/": toc_html,
            "https://www.ebanglalibrary.com/lessons/chapter-50/": chain_html,
            "https://www.ebanglalibrary.com/lessons/chapter-51/": "<html><body>end</body></html>",
        }
        with patch("scraper.fetch_html", side_effect=lambda u: pages[u]):
            urls = scraper.extract_lessons_from_book_page(
                "https://www.ebanglalibrary.com/books/big-book/", toc_html
            )
        self.assertEqual(
            urls[:2],
            [
                "https://www.ebanglalibrary.com/lessons/chapter-1/",
                "https://www.ebanglalibrary.com/lessons/chapter-50/",
            ],
        )
        self.assertIn("https://www.ebanglalibrary.com/lessons/chapter-51/", urls)

    def test_extract_lessons_from_book_page_small_book_no_chain(self) -> None:
        toc_html = (
            '<html><body>'
            '<div class="ld-pagination ld-pagination-page-course_content_shortcode" '
            'data-pager-results="{&quot;total_items&quot;:2,&quot;total_pages&quot;:1,'
            '&quot;num&quot;:50}">'
            '<a href="/lessons/chapter-1/">Chapter 1</a>'
            '<a href="/lessons/chapter-20/">Chapter 20</a>'
            "</div>"
            "</body></html>"
        )
        pages = {
            "https://www.ebanglalibrary.com/books/small-book/": toc_html,
        }
        with patch("scraper.fetch_html", side_effect=lambda u: pages[u]):
            urls = scraper.extract_lessons_from_book_page(
                "https://www.ebanglalibrary.com/books/small-book/", toc_html
            )
        self.assertEqual(len(urls), 2)
        self.assertEqual(
            urls,
            [
                "https://www.ebanglalibrary.com/lessons/chapter-1/",
                "https://www.ebanglalibrary.com/lessons/chapter-20/",
            ],
        )

    def test_extract_lessons_from_book_page_no_pager_uses_toc_only(self) -> None:
        toc_html = (
            "<html><body>"
            '<a href="/lessons/chapter-1/">Chapter 1</a>'
            '<a href="/lessons/chapter-2/">Chapter 2</a>'
            "</body></html>"
        )
        urls = scraper.extract_lessons_from_book_page(
            "https://www.ebanglalibrary.com/books/no-pager/", toc_html
        )
        self.assertEqual(
            urls,
            [
                "https://www.ebanglalibrary.com/lessons/chapter-1/",
                "https://www.ebanglalibrary.com/lessons/chapter-2/",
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

    def test_sanitize_removes_learndash_comments_and_login_modal(self) -> None:
        lesson_wrapper_html = """
        <!DOCTYPE html>
        <html lang="bn">
        <head><title>মহাসিন্ধুর ওপার থেকে (অন্তপর্ব : নরক গমন)</title></head>
        <body>
          <div class="ld-focus-content">
            <h1>মহাসিন্ধুর ওপার থেকে (অন্তপর্ব : নরক গমন)</h1>
            <div class="learndash learndash_post_sfwd-lessons">
              <div class="learndash-wrapper">
                <div class="ld-lesson-status"><span>0% Complete</span></div>
                <div class="ld-tabs">
                  <div class="ld-tabs-content">
                    <div class="ld-tab-content ld-visible entry-content">
                      <button class="bookmark">Bookmark</button>
                    </div>
                  </div>
                </div>
                <div class="ld-table-list ld-topic-list">
                  <a href="/topics/titas-1/">প্রথম ভাগ : তিতাস উদ্ধার – ১</a>
                </div>
              </div>
            </div>
            <div class="ld-focus-comments">
              <div class="ld-focus-comments__heading">
                <div class="ld-focus-comments__header">2 Comments</div>
                <div class="ld-focus-comments__heading-actions">
                  <button id="ld-expand-button-comments" class="ld-expand-button">
                    <span class="ld-text">Collapse Comments</span>
                  </button>
                </div>
              </div>
              <div id="ld-comments" class="ld-focus-comments__comments ld-expanded">
                <div id="comment-44531" class="ld-focus-comment">
                  <div class="ld-comment-body">Nice story!</div>
                </div>
              </div>
              <div id="respond" class="comment-respond">Leave a reply</div>
            </div>
            <div class="learndash-wrapper learndash-wrapper-login-modal ld-modal-closed">
              <div class="ld-content">
                <p class="ld-modal-heading">Register</p>
                <p class="ld-modal-text">Don't have an account? Register one!</p>
                <p><a href="#ld-user-register" class="ld-js-register-account">Register an Account</a></p>
              </div>
            </div>
          </div>
        </body>
        </html>
        """
        _title, cleaned = scraper.extract_content(
            "https://www.ebanglalibrary.com/lessons/wrapper/", lesson_wrapper_html
        )
        self.assertFalse(scraper.html_has_meaningful_content(cleaned))
        self.assertNotIn("2 Comments", cleaned)
        self.assertNotIn("Collapse Comments", cleaned)
        self.assertNotIn("Nice story!", cleaned)
        self.assertNotIn("Register an Account", cleaned)

    def test_extract_landing_page_item_and_preserves_content_sidebar_wrap(self) -> None:
        book_html = """
        <!DOCTYPE html>
        <html lang="bn">
        <head><title>নীরেন ভাদুড়ি সমগ্র ৪ - সৌভিক চক্রবর্তী</title></head>
        <body>
          <div class="content-sidebar-wrap">
            <main id="genesis-content" class="content">
              <article class="entry entry-single">
                <div class="entry-content entry-content-single">
                  <div class="learndash learndash_post_sfwd-courses">
                    <div class="learndash-wrapper">
                      <div class="ld-tabs ld-tab-count-1">
                        <div class="ld-tabs-content">
                          <div class="ld-tab-content ld-visible entry-content" id="ld-tab-content-1">
                            <h2>নীরেন ভাদুড়ি সমগ্র ৪ – সৌভিক চক্রবর্তী</h2>
                            <p>কথামুখ</p>
                            <p>অবশেষে ‘মহাসিন্ধুর ও’পার থেকে’ গল্পের শেষ খণ্ড প্রকাশিত হলো।</p>
                            <button class="bookmark">Bookmark</button>
                          </div>
                        </div>
                      </div>
                      <div class="ld-item-list ld-lesson-list">
                        <a href="/lessons/part-1/">অন্তপর্ব</a>
                      </div>
                    </div>
                  </div>
                </div>
                <div id="comments" class="entry-comments">
                  <ol class="comment-list"><li>পাঠকের মন্তব্য</li></ol>
                </div>
              </article>
            </main>
          </div>
        </body>
        </html>
        """
        # Landing page item must extract preface/blurb without TOC or comments
        with patch.object(scraper, "_READABILITY_OK", False):
            item = scraper.extract_landing_page_item(
                "https://www.ebanglalibrary.com/books/niren-4/",
                book_html,
                title="নীরেন ভাদুড়ি সমগ্র ৪",
            )
        self.assertIsNotNone(item)
        assert item is not None
        sec_title, sec_url, sec_html = item
        self.assertEqual(sec_title, "নীরেন ভাদুড়ি সমগ্র ৪")
        self.assertEqual(sec_url, "https://www.ebanglalibrary.com/books/niren-4/")
        self.assertIn("কথামুখ", sec_html)
        self.assertIn("মহাসিন্ধুর ও’পার থেকে", sec_html)
        self.assertNotIn("নীরেন ভাদুড়ি সমগ্র ৪ – সৌভিক চক্রবর্তী", sec_html)
        self.assertNotIn("পাঠকের মন্তব্য", sec_html)
        self.assertNotIn("অন্তপর্ব", sec_html)
        self.assertNotIn("Bookmark", sec_html)

        # Archive index pages must not be treated as book landing page content
        self.assertIsNone(
            scraper.extract_landing_page_item(
                "https://www.ebanglalibrary.com/books/", book_html
            )
        )
        self.assertIsNone(
            scraper.extract_landing_page_item(
                "https://www.ebanglalibrary.com/authors/some-author/page/2/", book_html
            )
        )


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

    def test_end_to_end_book_landing_page_and_clean_chapter_order(self) -> None:
        book_html = """
        <!DOCTYPE html>
        <html lang="bn">
        <head><title>বইয়ের নাম - লেখক</title></head>
        <body>
          <div class="ld-tab-content ld-visible entry-content">
            <h2>বইয়ের নাম – লেখক</h2>
            <p>ভূমিকা: এটি বইয়ের প্রথম পাতার বিষয়বস্তু।</p>
          </div>
          <div class="entry-comments"><p>Reader comment</p></div>
        </body>
        </html>
        """
        chapter_html = """
        <!DOCTYPE html>
        <html lang="bn">
        <head><title>প্রথম অধ্যায়</title></head>
        <body>
          <div class="ld-tab-content ld-visible entry-content">
            <p>প্রথম অধ্যায়ের মূল গল্প শুরু হলো।</p>
          </div>
          <div class="ld-focus-comments">
            <div class="ld-focus-comments__header">2 Comments</div>
            <button id="ld-expand-button-comments">Collapse Comments</button>
          </div>
        </body>
        </html>
        """
        landing_item = scraper.extract_landing_page_item(
            "https://www.ebanglalibrary.com/books/test-book/",
            book_html,
            title="বইয়ের নাম",
        )
        self.assertIsNotNone(landing_item)
        assert landing_item is not None
        chap_title, chap_clean = scraper.extract_content(
            "https://www.ebanglalibrary.com/topics/chap-1/", chapter_html
        )
        items = [
            landing_item,
            (chap_title, "https://www.ebanglalibrary.com/topics/chap-1/", chap_clean),
        ]
        data, _ = epub_builder.make_epub("বইয়ের নাম – লেখক", items, author="লেখক")
        res = epub_verifier.verify_epub_bytes(data, source="landing_e2e.epub")
        self.assertTrue(res.valid, msg=res.issues)
        self.assertEqual(res.errors, [])
        self.assertEqual(res.warnings, [])
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            chap1 = zf.read("EPUB/chap_001.xhtml").decode("utf-8")
            chap2 = zf.read("EPUB/chap_002.xhtml").decode("utf-8")
            self.assertIn("ভূমিকা: এটি বইয়ের প্রথম পাতার বিষয়বস্তু।", chap1)
            self.assertNotIn("Reader comment", chap1)
            self.assertIn("প্রথম অধ্যায়ের মূল গল্প শুরু হলো।", chap2)
            self.assertNotIn("2 Comments", chap2)
            self.assertNotIn("Collapse Comments", chap2)

    def test_make_epub_has_landmark_nav_and_aria_roles(self) -> None:
        """Phase 2: nav has cover/body/page-list landmarks; chapters carry ARIA doc roles."""
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
        items = [
            ("Chapter 1", "https://example.com/1", "<p>বাংলা গল্প</p>"),
            ("Chapter 2", "https://example.com/2", "<p>দ্বিতীয় অধ্যায়</p>"),
        ]
        data, _ = epub_builder.make_epub(
            book_title="নীরেন ভাদুড়ি & সমগ্র",
            items=items,
            author="সৌভিক চক্রবর্তী",
            cover_image=("https://cdn.ebanglalibrary.com/cover.png?v=1", png_bytes),
        )
        res = epub_verifier.verify_epub_bytes(data, source="landmarks.epub")
        self.assertTrue(res.valid, msg=res.issues)
        self.assertEqual(res.errors, [])
        self.assertEqual(res.warnings, [])
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            nav = zf.read("EPUB/nav.xhtml").decode("utf-8")
            self.assertIn("epub:type=\"landmarks\"", nav)
            self.assertIn("epub:type=\"cover\"", nav)
            self.assertIn("epub:type=\"bodymatter\"", nav)
            self.assertIn("epub:type=\"page-list\"", nav)
            chap = zf.read("EPUB/chap_001.xhtml").decode("utf-8")
            self.assertIn('role="document doc-chapter"', chap)
            self.assertIn("doc-chapter", chap)

    def test_make_epub_has_chapter_semantic_classes(self) -> None:
        """Phase 3: chapters use semantic classes chapter-title and chapter-body."""
        items = [
            ("Chapter 1", "https://example.com/1", "<p>বাংলা গল্প</p>"),
        ]
        data, _ = epub_builder.make_epub(
            book_title="বই", items=items, author="লেখক"
        )
        res = epub_verifier.verify_epub_bytes(data, source="classes.epub")
        self.assertTrue(res.valid, msg=res.issues)
        self.assertEqual(res.errors, [])
        self.assertEqual(res.warnings, [])
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            chap = zf.read("EPUB/chap_001.xhtml").decode("utf-8")
            self.assertIn('<h1 class="chapter-title">', chap)
            self.assertIn('class="chapter-body"', chap)


if __name__ == "__main__":
    unittest.main()
