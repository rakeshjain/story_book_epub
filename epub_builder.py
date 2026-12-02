"""
EPUB assembly and cross-platform output path helpers.
"""

from __future__ import annotations

import html
import io
import os
import re
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Comment, Declaration, ProcessingInstruction
from ebooklib import epub

from scraper import derive_author_full, fetch_binary, is_valid_image_bytes, page_indicates_edited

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


def _clean_chapter_html(
    book: epub.EpubBook,
    content_html: str,
    embed_images: bool,
    image_fetcher: Callable[[str], Tuple[bytes, str]],
    cache: Dict[str, Optional[str]],
    counter: List[int],
) -> str:
    """Strip comments/PIs (which crash EbookLib get_pages) and optionally embed images."""
    soup = BeautifulSoup(content_html or "", "lxml")

    for node in list(
        soup.find_all(
            string=lambda text: isinstance(
                text, (Comment, ProcessingInstruction, Declaration)
            )
        )
    ):
        node.extract()

    if embed_images:
        for img in list(soup.find_all("img")):
            src = (img.get("src") or "").strip()
            if not src:
                img.decompose()
                continue
            parsed = urlparse(src)
            if parsed.scheme not in ("http", "https"):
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


def make_epub(
    book_title: str,
    items: List[Tuple[str, str, str]],
    author: Optional[str] = None,
    cover_image: Optional[Tuple[str, bytes]] = None,
    embed_images: bool = True,
    image_fetcher: Callable[[str], Tuple[bytes, str]] = fetch_binary,
) -> Tuple[bytes, Optional[str]]:
    """Build an EPUB archive from (section_title, url, html_content) items."""
    if not items:
        raise ValueError("Cannot build an EPUB with no chapters.")

    safe_book_title = (book_title or "").strip() or "eBanglaLibrary Collection"

    book = epub.EpubBook()
    book.set_title(safe_book_title)
    book.set_language("bn")
    if author:
        book.add_author(author)

    cover_page: Optional[epub.EpubHtml] = None
    if cover_image and cover_image[1]:
        img_url, img_data = cover_image
        ext = _detect_image_ext(img_url, img_data)
        cover_filename = f"cover.{ext}"

        # create_page=False avoids duplicate cover.xhtml; set_cover adds cover-img + meta
        book.set_cover(cover_filename, img_data, create_page=False)

        cover_page = epub.EpubHtml(title="Cover", file_name="cover.xhtml", lang="bn")
        escaped_book_title = html.escape(safe_book_title, quote=True)
        cover_page.set_content(
            f'<div style="text-align: center; margin: 0; padding: 0;">'
            f'<img src="{html.escape(cover_filename, quote=True)}" '
            f'alt="{escaped_book_title}" style="max-width: 100%; max-height: 100vh;"/>'
            f"</div>"
        )
        book.add_item(cover_page)
        book.guide.append({"type": "cover", "href": "cover.xhtml", "title": "Cover"})

    chapters: List[epub.EpubHtml] = []
    image_cache: Dict[str, Optional[str]] = {}
    image_counter = [0]

    for idx, (title, _url, content_html) in enumerate(items, start=1):
        chap_title = (title or "").strip() or f"Chapter {idx}"
        body_html = _clean_chapter_html(
            book,
            content_html or "",
            embed_images,
            image_fetcher,
            image_cache,
            image_counter,
        )
        chapter = epub.EpubHtml(
            title=chap_title, file_name=f"chap_{idx:03d}.xhtml", lang="bn"
        )
        escaped_title = html.escape(chap_title, quote=True)
        chapter.set_content(f"<h1>{escaped_title}</h1>{body_html}")
        book.add_item(chapter)
        chapters.append(chapter)

    book.toc = tuple(chapters)
    if cover_page is not None:
        book.spine = [cover_page, "nav", *chapters]
    else:
        book.spine = ["nav", *chapters]

    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())

    buf = io.BytesIO()
    ok = epub.write_epub(buf, book, options={"raise_exceptions": True})
    if not ok:
        raise RuntimeError("Failed to write EPUB archive.")

    return buf.getvalue(), author
