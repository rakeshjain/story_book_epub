"""
EPUB assembly and cross-platform output path helpers.

Generates EPUB 3-compliant archives with Bengali-optimized typography,
accessible navigation, and responsive styling for all reader apps.
"""

from __future__ import annotations

import html
import io
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse
from uuid import uuid4

from bs4 import BeautifulSoup, Comment, Declaration, ProcessingInstruction
from ebooklib import epub

from scraper import (
    derive_author_full,
    fetch_binary,
    is_allowed_url,
    is_valid_image_bytes,
    page_indicates_edited,
    strip_unsafe_tags_and_attrs,
)

_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_MIME_TYPES = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
}


# EPUB 3 responsive stylesheet optimized for Bengali typography
# Follows best practices from Readium, DAISY, and W3C EPUB specifications
EPUB_STYLESHEET = """
/* EPUB 3 Responsive Stylesheet - Bengali Literature */
@namespace epub url(http://www.idpf.org/2007/ops);

/* Base typography with mobile-first responsive design */
body {
    margin: 0;
    padding: 0;
    font-family:
        'Noto Sans Bengali',
        'Hind Siliguri',
        'Lohit Bengali',
        'Mukti Narrow',
        sans-serif;
    font-size: 100%;
    line-height: 1.8;
    text-align: justify;
    hyphens: auto;
    orphans: 2;
    widows: 2;
    word-wrap: break-word;
    overflow-wrap: break-word;
}

/* Semantic chapter structure */
article[epub|type~='bodymatter'] {
    padding: 0;
    margin: 0;
}

/* Chapter headings with proper spacing */
h1, h2, h3, h4, h5, h6 {
    page-break-after: avoid;
    break-after: avoid;
    margin-bottom: 1em;
    margin-top: 1.5em;
    font-weight: 600;
    line-height: 1.4;
    text-align: left;
}

h1 {
    font-size: 2em;
    margin-bottom: 0.5em;
    text-align: center;
    page-break-before: always;
    break-before: page;
}

h2 {
    font-size: 1.5em;
    border-bottom: 1px solid #ccc;
    padding-bottom: 0.3em;
}

h3 {
    font-size: 1.3em;
}

/* Prose paragraphs with first-line indentation */
p {
    margin: 1em 0;
    text-indent: 2em;
    hanging-punctuation: first;
}

p:first-child {
    text-indent: 0;
}

/* Drop cap for first paragraph after headings (optional elegant touch) */
h1 + p::first-letter,
h2 + p::first-letter {
    initial-letter: 3 3;
    float: left;
    font-size: 3em;
    line-height: 0.8;
    margin-right: 0.1em;
    margin-top: 0.1em;
}

/* Links within text */
a {
    color: #1a5276;
    text-decoration: underline;
}

a[epub|type~='noteref'] {
    font-size: 0.8em;
    vertical-align: super;
}

/* Images in prose - responsive and constrained */
img {
    max-width: 100%;
    height: auto;
    display: block;
    margin: 1.5em auto;
    page-break-inside: avoid;
    break-inside: avoid;
}

/* Inline images (illustrations within text) */
img[alt^="Illustration"],
img.epub-align-center {
    text-align: center;
}

/* Figure captions */
figcaption {
    text-align: center;
    font-style: italic;
    font-size: 0.9em;
    color: #666;
    margin-top: 0.5em;
    text-indent: 0;
}

/* Block quotes and side notes */
blockquote {
    margin: 1.5em 2em;
    padding: 0;
    font-style: italic;
}

blockquote p {
    text-indent: 1em;
}

aside {
    margin: 1em 0;
    padding: 1em;
    background: #f9f9f9;
    border-left: 3px solid #ccc;
}

/* Lists */
ul, ol {
    margin: 1em 0;
    padding-left: 2em;
}

li {
    margin: 0.5em 0;
}

/* Horizontal rules (section breaks) */
hr {
    border: none;
    height: 0;
    margin: 2em 0;
    text-align: center;
}

hr:before {
    content: "※";
    display: inline-block;
    font-size: 1.5em;
    color: #666;
}

/* Footnotes */
footer {
    margin-top: 2em;
    padding-top: 1em;
    border-top: 1px solid #ccc;
    font-size: 0.9em;
}

/* Tables */
table {
    border-collapse: collapse;
    width: 100%;
    margin: 1.5em 0;
    page-break-inside: avoid;
    break-inside: avoid;
}

th, td {
    padding: 0.5em;
    border: 1px solid #ccc;
    text-align: left;
}

th {
    background: #f0f0f0;
    font-weight: bold;
}

/* Dark mode support */
@media (prefers-color-scheme: dark) {
    body {
        background: #1a1a1a;
        color: #e0e0e0;
    }

    a {
        color: #5dade2;
    }

    blockquote, aside {
        background: #2a2a2a;
        border-left-color: #555;
    }

    th {
        background: #2a2a2a;
    }

    th, td {
        border-color: #555;
    }

    hr:before {
        color: #999;
    }
}

/* Print styles (for print-to-pdf scenarios) */
@media print {
    body {
        font-size: 12pt;
        line-height: 1.6;
    }

    a {
        color: #000;
        text-decoration: underline;
    }

    a[href^="http"]:after {
        content: " (" attr(href) ")";
        font-size: 0.8em;
    }
}

/* Right-to-left support (for future use with other scripts) */
[dir="rtl"] {
    text-align: right;
}

[dir="rtl"] p {
    text-indent: -2em;
}

/* Page breaks for print-friendly reading */
.page-break {
    page-break-before: always;
    break-before: page;
}

/* Utility classes for special content */
.center {
    text-align: center;
}

.right {
    text-align: right;
}

.small-caps {
    font-variant: small-caps;
}

.text-indent-0 {
    text-indent: 0;
}
"""


def fs_safe_basename_from_title(title: str, max_len: int = 180) -> str:
    """Return a cross-platform filesystem-safe basename preserving Bengali characters."""
    s = (title or "").strip()
    if not s:
        return "ebanglalibrary"

    # Replace path separators and strip control characters
    s = s.replace("/", "／").replace("\\", "＼")
    s = re.sub(r"[\x00-\x1f\x7f]", "", s)
    # Replace Windows-forbidden characters
    s = re.sub(r'[:*?"<>|]', "_", s)
    # Collapse whitespace and trim trailing dots/spaces
    s = re.sub(r"\s+", " ", s).strip().rstrip(" .")

    if not s or s in (".", ".."):
        return "ebanglalibrary"

    if s.upper() in _WINDOWS_RESERVED_NAMES:
        s = f"{s}_"

    if len(s) > max_len:
        s = s[:max_len].rstrip(" .") or "ebanglalibrary"

    return s


def build_output_basename(
    raw_full_title: Optional[str],
    title_only: Optional[str],
    author_token: Optional[str],
    start_html: Optional[str],
) -> str:
    """Derive a clean output filename stem from page metadata."""
    r_full = (raw_full_title or "").strip()
    if r_full:
        return fs_safe_basename_from_title(r_full)

    t_only = (title_only or "").strip()
    author_full = derive_author_full(start_html or "", author_token)
    edited = page_indicates_edited(start_html or "")

    if t_only and author_full:
        suffix = " সম্পাদিত" if edited and not author_full.endswith("সম্পাদিত") else ""
        return fs_safe_basename_from_title(f"{t_only} – {author_full}{suffix}")

    base = t_only or "eBanglaLibrary Collection"
    return fs_safe_basename_from_title(base)


def resolve_output_path(
    output_dir: str | os.PathLike[str],
    out_base: str,
    author: Optional[str] = None,
) -> str:
    """Compute a safe .epub output path guaranteed to stay inside output_dir."""
    root = Path(output_dir).resolve()
    safe_base = fs_safe_basename_from_title(out_base)

    target_dir = root
    if author:
        author_dir = fs_safe_basename_from_title(author)
        if author_dir and author_dir != "ebanglalibrary":
            candidate_dir = (root / author_dir).resolve()
            if root in candidate_dir.parents:
                target_dir = candidate_dir

    candidate_path = (target_dir / f"{safe_base}.epub").resolve()
    if root not in candidate_path.parents:
        candidate_path = (root / f"{safe_base}.epub").resolve()
    return str(candidate_path)


def _detect_image_ext(img_url: str, img_data: bytes) -> str:
    """Detect image extension from magic bytes first, then URL."""
    if img_data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if img_data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if img_data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if len(img_data) >= 12 and img_data[:4] == b"RIFF" and img_data[8:12] == b"WEBP":
        return "webp"

    path = urlparse(img_url or "").path.lower()
    if "." in path:
        ext = path.rsplit(".", 1)[-1]
        if ext in _MIME_TYPES:
            return ext
    return "jpg"


def _strip_control_chars(value: Optional[str]) -> str:
    """Remove ASCII control characters that could break XML metadata."""
    return re.sub(r"[\x00-\x1f\x7f]", "", (value or "")).strip()


def _clean_chapter_html(
    book: epub.EpubBook,
    content_html: str,
    embed_images: bool,
    image_fetcher: Callable[[str], Tuple[bytes, str]],
    cache: Dict[str, Optional[str]],
    counter: List[int],
) -> str:
    """Strip comments/PIs (which crash EbookLib get_pages), unsafe HTML, and optionally embed images."""
    soup = BeautifulSoup(content_html or "", "lxml")

    for node in list(
        soup.find_all(
            string=lambda text: isinstance(
                text, (Comment, ProcessingInstruction, Declaration)
            )
        )
    ):
        node.extract()

    strip_unsafe_tags_and_attrs(soup)

    if embed_images:
        for img in list(soup.find_all("img")):
            src = (img.get("src") or "").strip()
            if not src:
                img.decompose()
                continue
            parsed = urlparse(src)
            if parsed.scheme not in ("http", "https"):
                continue
            if not is_allowed_url(src, allow_outside=True):
                img.decompose()
                continue

            if src in cache:
                local_href = cache[src]
            else:
                local_href = None
                try:
                    img_bytes, content_type = image_fetcher(src)
                    if is_valid_image_bytes(img_bytes, content_type):
                        ext = _detect_image_ext(src, img_bytes)
                        media_type = _MIME_TYPES.get(ext, "image/jpeg")
                        counter[0] += 1
                        local_href = f"images/img_{counter[0]:03d}.{ext}"
                        book.add_item(
                            epub.EpubImage(
                                uid=f"chap_img_{counter[0]:03d}",
                                file_name=local_href,
                                media_type=media_type,
                                content=img_bytes,
                            )
                        )
                except Exception:
                    local_href = None
                cache[src] = local_href

            if local_href:
                img["src"] = local_href
                for attr in ("srcset", "data-src", "data-srcset", "data-lazy-src"):
                    if attr in img.attrs:
                        del img.attrs[attr]
            else:
                img.decompose()

    body = soup.body
    return "".join(str(c) for c in body.contents) if body else str(soup)


def _generate_unique_identifier() -> str:
    """Generate a unique identifier for the EPUB (URN-based identifier)."""
    # Use UUID-based URN for uniqueness (EPUB 3 requirement)
    return f"urn:uuid:{uuid4()}"


def _wrap_chapter_content(
    chapter_title: str,
    body_html: str,
    chapter_index: int,
) -> str:
    """Wrap chapter content in semantic structure with accessibility features.

    Note: ebooklib handles the HTML document wrapper automatically. This
    function returns body-only content suitable for ebooklib's set_content().

    Follows best practices:
    - Semantic <article> wrapper with epub:type for landmarks
    - ARIA roles for assistive technologies
    - Proper heading hierarchy
    """
    escaped_title = html.escape(chapter_title, quote=True)

    # Return body-only content (ebooklib adds <html>/<head>/<body> wrapper)
    return f"""<article xmlns:epub="http://www.idpf.org/2007/ops"
            epub:type="bodymatter chapter"
            role="document doc-chapter"
            aria-label="{escaped_title}">
    <header>
        <h1 class="chapter-title">{escaped_title}</h1>
    </header>
    <div epub:type="zhenwen" class="chapter-body">
        {body_html}
    </div>
</article>"""


def _build_cover_page(cover_filename: str, book_title: str) -> str:
    """Build a cover page optimized for all EPUB readers.

    Follows best practices:
    - Minimal, centered layout
    - Full-viewport image display
    - Proper semantic markup
    - No unnecessary styling
    """
    escaped_title = html.escape(book_title, quote=True)
    return f"""<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml"
      xmlns:epub="http://www.idpf.org/2007/ops">
<head>
    <title>Cover</title>
    <style>
        body {{
            margin: 0;
            padding: 0;
            display: flex;
            justify-content: center;
            align-items: center;
            height: 100vh;
            text-align: center;
        }}
        img {{
            max-width: 100%;
            max-height: 100vh;
            object-fit: contain;
        }}
    </style>
</head>
<body>
    <article epub:type="cover">
        <img src="{html.escape(cover_filename, quote=True)}"
             alt="{escaped_title}"
             width="auto"
             height="auto"/>
    </article>
</body>
</html>"""


def _build_title_page(book_title: str, author: Optional[str]) -> str:
    """Build an elegant title page for the book.

    Best practices:
    - Clear hierarchy (title, subtitle, author)
    - Professional centered layout
    - Publisher information
    - Publication date
    """
    escaped_title = html.escape(book_title, quote=True)
    escaped_author = html.escape(author, quote=True) if author else ""
    now = datetime.now().strftime("%Y")

    author_line = f"""<div style="margin-top: 2em; font-size: 1.2em; color: #666;">
        {escaped_author}
    </div>""" if escaped_author else ""

    return f"""<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml"
      xmlns:epub="http://www.idpf.org/2007/ops">
<head>
    <title>Title</title>
    <style>
        body {{
            margin: 0;
            padding: 2em;
            display: flex;
            flex-direction: column;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            text-align: center;
            font-family: serif;
        }}
        .title {{
            font-size: 2.5em;
            font-weight: bold;
            margin-bottom: 0.5em;
            line-height: 1.3;
        }}
        .publisher {{
            margin-top: 3em;
            font-size: 0.9em;
            color: #999;
        }}
    </style>
</head>
<body>
    <article epub:type="frontmatter titlepage">
        <div class="title">{escaped_title}</div>
        {author_line}
        <div class="publisher">
            <p>eBanglaLibrary</p>
            <p>&#169; {now}</p>
        </div>
    </article>
</body>
</html>"""


def make_epub(
    book_title: str,
    items: List[Tuple[str, str, str]],
    author: Optional[str] = None,
    cover_image: Optional[Tuple[str, bytes]] = None,
    embed_images: bool = True,
    image_fetcher: Callable[[str], Tuple[bytes, str]] = fetch_binary,
) -> Tuple[bytes, Optional[str]]:
    """Build an EPUB 3 archive with comprehensive metadata and styling.

    Args:
        book_title: The title of the book.
        items: List of (section_title, url, html_content) tuples.
        author: Optional author name.
        cover_image: Optional tuple of (image_url, image_bytes).
        embed_images: Whether to embed chapter images offline.
        image_fetcher: Callable to fetch binary image data.

    Returns:
        Tuple of (epub_bytes, author).

    Features:
        - EPUB 3 compliant with fallback for EPUB 2 readers
        - Responsive CSS with Bengali-optimized typography
        - Enhanced metadata (identifier, date, publisher, rendition)
        - Semantic HTML5 structure with ARIA roles
        - Accessibility landmarks for navigation
        - Dark mode support
        - Cover page and title page
        - Proper reading order and page progression
    """
    if not items:
        raise ValueError("Cannot build an EPUB with no chapters.")

    safe_book_title = _strip_control_chars(book_title) or "eBanglaLibrary Collection"
    safe_author = _strip_control_chars(author) if author else None

    book = epub.EpubBook()

    # === Enhanced Metadata (EPUB 3 best practices) ===
    book.set_title(safe_book_title)
    book.set_language("bn")
    book.set_identifier(_generate_unique_identifier())
    if safe_author:
        book.add_author(safe_author)
    # Add enhanced metadata fields
    book.add_metadata("DC", "contributor", "eBanglaLibrary")
    book.add_metadata("DC", "subject", "Bengali literature")
    now_str = datetime.now().strftime("%Y-%m-%d")
    book.add_metadata("DC", "date", now_str)
    book.add_metadata("DC", "rights", "Use only for copyright-free content. Respect the site's terms and applicable laws.")
    book.add_metadata("DC", "publisher", "eBanglaLibrary")

    # === EPUB 3 Rendition Metadata (controls reading-app behavior) ===
    book.add_metadata(None, "meta", "", others={"property": "rendition:layout", "content": "reflowable"})
    book.add_metadata(None, "meta", "", others={"property": "rendition:spread", "content": "none"})
    book.add_metadata(None, "meta", "", others={"property": "rendition:orientation", "content": "portrait"})
    book.add_metadata(None, "meta", "", others={"property": "rendition:viewport", "content": "width=1000, height=1200"})

    # === Page progression: Bengali is left-to-right ===
    book.set_direction("ltr")

    # === Add Custom Stylesheet ===
    stylesheet = epub.EpubItem(
        uid="style",
        file_name="style.css",
        media_type="text/css",
        content=EPUB_STYLESHEET.encode("utf-8"),
    )
    book.add_item(stylesheet)

    # === Build Enhanced Table of Contents ===
    enhanced_toc = []
    chapters: List[epub.EpubHtml] = []
    image_cache: Dict[str, Optional[str]] = {}
    image_counter = [0]

    for idx, (title, _url, content_html) in enumerate(items, start=1):
        chap_title = _strip_control_chars(title) or f"Chapter {idx}"

        # Clean chapter HTML (handles image embedding too)
        body_html = _clean_chapter_html(
            book,
            content_html or "",
            embed_images,
            image_fetcher,
            image_cache,
            image_counter,
        )

        # Wrap in semantic EPUB 3 structure with accessibility
        full_content = _wrap_chapter_content(chap_title, body_html, idx)

        chapter = epub.EpubHtml(
            title=chap_title,
            file_name=f"chap_{idx:03d}.xhtml",
            lang="bn",
        )
        chapter.set_content(full_content)

        # Link to stylesheet
        chapter.add_item(stylesheet)

        book.add_item(chapter)
        chapters.append(chapter)

        # Build enhanced TOC entry
        enhanced_toc.append(chapter)

    # === Create Cover Page (if cover image provided) ===
    cover_page: Optional[epub.EpubHtml] = None
    if cover_image and cover_image[1]:
        img_url, img_data = cover_image
        ext = _detect_image_ext(img_url, img_data)
        cover_filename = f"cover.{ext}"

        # Register cover image in the EPUB
        book.set_cover(cover_filename, img_data, create_page=False)

        # Create enhanced cover page
        cover_html_content = _build_cover_page(cover_filename, safe_book_title)
        cover_page = epub.EpubHtml(
            title="Cover",
            file_name="cover.xhtml",
            lang="bn",
        )
        cover_page.set_content(cover_html_content)
        book.add_item(cover_page)

        # Add guide entry for cover
        book.guide.append(
            {"type": "cover", "href": "cover.xhtml", "title": "Cover"}
        )

    # === Create Title Page ===
    title_page_content = _build_title_page(safe_book_title, safe_author)
    title_page = epub.EpubHtml(
        title="Title",
        file_name="title.xhtml",
        lang="bn",
    )
    title_page.set_content(title_page_content)
    book.add_item(title_page)

    # Add guide entry for title page
    book.guide.append(
        {"type": "title-page", "href": "title.xhtml", "title": "Title Page"}
    )

    # Add guide entries for EPUB 3 landmark navigation
    if chapters:
        first_chapter_href = chapters[0].file_name
        book.guide.append(
            {"type": "bodymatter", "href": first_chapter_href, "title": "Body Matter"}
        )
        book.guide.append(
            {
                "type": "page-list",
                "href": first_chapter_href,
                "title": "Page List",
            }
        )

    # === Set Table of Contents ===
    book.toc = enhanced_toc

    # === Set Spine (reading order) ===
    # Typical order: cover → title → nav → chapters
    if cover_page is not None:
        book.spine = [cover_page, title_page, "nav", *chapters]
    else:
        book.spine = [title_page, "nav", *chapters]

    # === Add Navigation Documents (EPUB 2 NCX + EPUB 3 Nav) ===
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())

    # === Write the EPUB ===
    buf = io.BytesIO()
    try:
        ok = epub.write_epub(buf, book, options={"raise_exceptions": True})
        if not ok:
            raise RuntimeError("Failed to write EPUB archive.")
    except Exception as e:
        raise RuntimeError(f"EPUB generation failed: {e}") from e

    return buf.getvalue(), safe_author
