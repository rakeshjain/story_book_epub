"""
Streamlit app: eBanglaLibrary → EPUB

Fetch Bengali articles/chapters from ebanglalibrary.com and bundle them into
verified EPUB archives for offline reading.
"""

from __future__ import annotations

import os
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote

import streamlit as st

from epub_builder import (
    build_output_basename,
    make_epub,
    resolve_output_path,
)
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
    fetch_html as _fetch_html_uncached,
    html_has_meaningful_content,
    is_allowed_url,
    parse_title_author_from_html,
    pretty_display_name_from_url,
)

DEBUG = False

APP_TITLE = "eBanglaLibrary → EPUB"
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_html(url: str) -> str:
    """Cached wrapper around scraper.fetch_html."""
    return _fetch_html_uncached(url)


def _render_verification_result(result: VerificationResult) -> bool:
    """Display EPUB verification findings in Streamlit and return True if valid."""
    if result.valid:
        st.success(f"✅ {result.summary()}")
    else:
        details = "\n".join(
            f"- **{issue.severity.upper()}** (`{issue.code}`)"
            + (f" [{issue.location}]" if issue.location else "")
            + f": {issue.message}"
            for issue in result.errors
        )
        st.error(f"❌ {result.summary()}\n\n{details}")

    if result.warnings:
        warn_details = "\n".join(
            f"- `{issue.code}`"
            + (f" [{issue.location}]" if issue.location else "")
            + f": {issue.message}"
            for issue in result.warnings
        )
        st.warning(f"⚠️ Verification warnings:\n\n{warn_details}")

    return result.valid


def _serve_existing_if_valid(out_path: str, file_name: str) -> bool:
    """Return True and render download button if out_path exists and passes verification."""
    if not os.path.exists(out_path):
        return False
    existing_check = verify_epub_file(out_path)
    if not existing_check.valid:
        st.warning(
            f"Existing EPUB at `{out_path}` is corrupt and will be regenerated."
        )
        return False
    st.write(f"Existing valid file found: {out_path}")
    with open(out_path, "rb") as f:
        existing_data = f.read()
    st.download_button(
        label="Download Existing EPUB",
        data=existing_data,
        file_name=file_name,
        mime="application/epub+zip",
    )
    return True


def _fetch_chapters(
    urls: List[str],
    name_map: Optional[Dict[str, str]] = None,
    throttle_min: float = 0.0,
    progress_bar=None,
    status_slot=None,
) -> List[Tuple[str, str, str]]:
    """Fetch and sanitize chapter items, skipping empty LearnDash wrapper pages."""
    items: List[Tuple[str, str, str]] = []
    total = len(urls)
    for i, url in enumerate(urls, start=1):
        try:
            html_text = fetch_html(url)
            raw_full, title_only, _ = parse_title_author_from_html(html_text)
            display_name = (
                raw_full
                or title_only
                or (name_map.get(url) if name_map else None)
                or pretty_display_name_from_url(url)
            )
            if status_slot is not None:
                status_slot.write(f"Fetching ({i}/{total}): {display_name}")
            title, content_html = extract_content(url, html_text)
            if not html_has_meaningful_content(content_html):
                if DEBUG:
                    st.info(f"Debug: Skipping empty wrapper page: {url}")
            else:
                items.append((title, url, content_html))
        except Exception as exc:
            st.error(f"Failed: {url} ({exc})")

        if throttle_min and i < total:
            time.sleep(throttle_min * 60.0)
        if progress_bar is not None:
            progress_bar.progress(i / total)
    return items


def main() -> None:
    """Render the Streamlit UI and handle Single and Batch EPUB workflows."""
    st.set_page_config(page_title=APP_TITLE, page_icon="📚", layout="wide")
    st.title("📚 eBanglaLibrary → EPUB")
    st.caption(
        "Pack copyright-free Bengali articles from ebanglalibrary.com into an EPUB for offline reading."
    )

    urls_text = ""
    start_url = ""
    max_depth = 1
    max_pages = 100
    include_pattern = ""
    exclude_pattern = ""
    throttle_min = 0.0
    index_url = ""
    max_index_pages = 10
    max_books = 5
    per_book_cap = 100

    with st.sidebar:
        st.header("Input")
        mode = st.radio(
            "Mode", ["Manual URLs", "Crawl from URL", "Batch from Books Index"], index=0
        )

        if mode == "Manual URLs":
            urls_text = st.text_area(
                "Paste one or more article URLs (one per line)",
                placeholder="https://www.ebanglalibrary.com/some-article\nhttps://www.ebanglalibrary.com/another-article",
                height=150,
            )
        elif mode == "Crawl from URL":
            start_url = st.text_input(
                "Start (TOC) URL", placeholder="https://www.ebanglalibrary.com/..."
            )
            max_depth = st.slider("Crawl depth", 0, 3, 1)
            max_pages = st.slider("Max pages", 5, 300, 100, step=5)
            include_pattern = st.text_input("Include pattern (regex)", value="")
            exclude_pattern = st.text_input("Exclude pattern (regex)", value="")
            throttle_min = st.number_input(
                "Request delay (minutes)",
                min_value=0.0,
                max_value=10.0,
                value=0.5,
                step=0.1,
            )
        else:
            index_choice = st.selectbox(
                "Index type",
                ["Books index", "Authors index"],
                index=0,
                help="Choose Books or Authors. For Authors, you can specify a particular author slug.",
            )
            if index_choice == "Books index":
                default_index_url = "https://www.ebanglalibrary.com/books/"
            else:
                author_slug = st.text_input(
                    "Author slug (optional)",
                    value="",
                    help="If provided, will crawl only that author's pages, e.g., rabindranath-tagore",
                    placeholder="e.g., rabindranath-tagore",
                )
                if author_slug.strip():
                    default_index_url = (
                        f"https://www.ebanglalibrary.com/authors/{quote(author_slug.strip(), safe='')}/"
                    )
                else:
                    default_index_url = "https://www.ebanglalibrary.com/authors/"

            index_url = st.text_input(
                "Index URL (Books/Authors)",
                value=default_index_url,
                placeholder=default_index_url,
            )
            st.info(f"Max index pages: {max_index_pages} (default)")
            st.info(f"Max books: {max_books} (default)")
            st.info(f"Max chapters per book: {per_book_cap} (default)")

            if st.checkbox("Override default values", value=False):
                max_index_pages = int(
                    st.number_input("Max index pages", min_value=1, max_value=50, value=10)
                )
                max_books = int(
                    st.number_input("Max books", min_value=1, max_value=1000, value=5)
                )
                per_book_cap = int(
                    st.number_input("Max chapters per book", min_value=1, max_value=500, value=100)
                )
            throttle_min = st.number_input(
                "Request delay (minutes)",
                min_value=0.0,
                max_value=10.0,
                value=0.5,
                step=0.1,
            )

        allow_outside = st.checkbox("Allow non-ebanglalibrary.com URLs", value=False)

        st.subheader("📖 Cover & Media Settings")
        extract_covers = st.checkbox("Extract cover images from title pages", value=True)
        embed_images = st.checkbox("Embed chapter images offline", value=True)

        st.subheader("✅ Verification")
        verify_output = st.checkbox("Verify generated EPUBs before saving", value=True)
        block_invalid_output = st.checkbox(
            "Skip saving corrupt EPUBs", value=True, disabled=not verify_output
        )
        overwrite_existing = st.checkbox("Overwrite existing EPUBs", value=False)
        if st.button("Verify existing EPUBs in output/"):
            existing_results = verify_epub_directory(OUTPUT_DIR)
            if not existing_results:
                st.info("No EPUB files found in output/.")
            else:
                invalid_count = sum(1 for r in existing_results if not r.valid)
                st.write(
                    f"Checked {len(existing_results)} file(s): "
                    f"{len(existing_results) - invalid_count} valid, {invalid_count} invalid."
                )
                for res in existing_results:
                    _render_verification_result(res)

    st.info(
        "Tip: For TOC pages, use Crawl mode; otherwise paste URLs manually. Use Batch mode to generate one EPUB per book from the books index."
    )

    # Single EPUB workflow (Manual URLs or Crawl)
    if st.button("Pack EPUB", type="primary"):
        start_html_for_meta: Optional[str] = None
        name_map: Dict[str, str] = {}

        if mode == "Manual URLs":
            raw_urls = [u.strip() for u in urls_text.splitlines() if u.strip()]
        elif mode == "Crawl from URL":
            if not start_url:
                st.warning("Please enter a start URL.")
                st.stop()
            if not is_allowed_url(start_url, allow_outside=allow_outside):
                st.error("Start URL is not allowed.")
                st.stop()
            with st.spinner("Discovering chapter links…"):
                try:
                    discovered = discover_links(
                        start_url=start_url,
                        max_depth=max_depth,
                        allow_outside=allow_outside,
                        include_pattern=include_pattern,
                        exclude_pattern=exclude_pattern,
                        max_pages=max_pages,
                    )
                except ValueError as exc:
                    st.error(str(exc))
                    st.stop()
            try:
                start_html_for_meta = fetch_html(start_url)
            except Exception:
                start_html_for_meta = None

            if not discovered:
                landing_only = (
                    extract_landing_page_item(start_url, start_html_for_meta)
                    if start_html_for_meta
                    else None
                )
                if landing_only is None:
                    st.error("No links discovered. Adjust depth/filters and try again.")
                    st.stop()
                st.info("No child chapter links found; packing landing page content.")
            else:
                st.success(f"Discovered {len(discovered)} links.")

            if start_html_for_meta and discovered:
                pairs = extract_lesson_pairs_from_book_page(start_url, start_html_for_meta)
                name_map = {url: name for (name, url) in pairs}
            if discovered:
                display_names = [
                    name_map.get(u) or pretty_display_name_from_url(u) for u in discovered
                ]
                st.dataframe({"name": display_names, "url": discovered})
            raw_urls = discovered or [start_url]
        else:
            st.warning(
                "Batch mode uses the button below. Choose Manual or Crawl for single EPUB packing."
            )
            st.stop()

        if not raw_urls:
            st.warning("Please provide at least one URL.")
            st.stop()

        urls = list(
            dict.fromkeys(u for u in raw_urls if is_allowed_url(u, allow_outside=allow_outside))
        )
        if not urls:
            st.warning("No valid URLs to process.")
            st.stop()

        author_meta: Optional[str] = None
        raw_full_title: Optional[str] = None
        meta_title_only: Optional[str] = None
        landing_item: Optional[Tuple[str, str, str]] = None
        if start_html_for_meta:
            raw_full_title, meta_title_only, author_meta = parse_title_author_from_html(
                start_html_for_meta
            )
            landing_item = extract_landing_page_item(
                start_url,
                start_html_for_meta,
                title=meta_title_only or raw_full_title,
            )
            early_base = build_output_basename(
                raw_full_title, meta_title_only, author_meta, start_html_for_meta
            )
            early_path = resolve_output_path(OUTPUT_DIR, early_base, author=author_meta)
            if not overwrite_existing and _serve_existing_if_valid(
                early_path, f"{early_base}.epub"
            ):
                st.stop()

        progress = st.progress(0)
        status = st.empty()
        items = _fetch_chapters(
            urls,
            name_map=name_map,
            throttle_min=throttle_min if mode == "Crawl from URL" else 0.0,
            progress_bar=progress,
            status_slot=status,
        )
        if landing_item is not None and all(u != start_url for _, u, _ in items):
            items.insert(0, landing_item)

        if not items:
            st.error("No items extracted. Please check the URLs.")
            st.stop()

        book_title: Optional[str] = raw_full_title or meta_title_only
        cover_image: Optional[Tuple[str, bytes]] = None

        if start_html_for_meta and extract_covers:
            cover_image = extract_cover_image(start_html_for_meta, start_url)

        if not book_title:
            try:
                first_html = fetch_html(urls[0])
                rf, to, first_author = parse_title_author_from_html(first_html)
                book_title = rf or to or "eBanglaLibrary Collection"
                author_meta = author_meta or first_author
                if not cover_image and extract_covers:
                    cover_image = extract_cover_image(first_html, urls[0])
            except Exception:
                book_title = "eBanglaLibrary Collection"

        st.success(f"Collected {len(items)} chapter(s). Building EPUB…")
        if cover_image:
            st.info(
                f"📖 Cover image: {cover_image[0].split('/')[-1]} ({len(cover_image[1])} bytes)"
            )
        else:
            st.info("📖 No cover image will be included in this EPUB")

        data, author = make_epub(
            book_title,
            items,
            author=author_meta,
            cover_image=cover_image,
            embed_images=embed_images,
        )

        out_base = build_output_basename(
            raw_full_title or book_title,
            meta_title_only,
            author_meta,
            start_html_for_meta,
        )
        out_path = resolve_output_path(OUTPUT_DIR, out_base, author=author)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)

        if not overwrite_existing and _serve_existing_if_valid(out_path, f"{out_base}.epub"):
            st.stop()

        if verify_output:
            verification = verify_epub_bytes(data, source=f"{out_base}.epub")
            if not _render_verification_result(verification) and block_invalid_output:
                st.error(
                    "Skipped saving corrupt EPUB. Uncheck 'Skip saving corrupt EPUBs' to save anyway."
                )
                st.stop()

        with open(out_path, "wb") as f:
            f.write(data)

        st.download_button(
            label="Download EPUB",
            data=data,
            file_name=f"{out_base}.epub",
            mime="application/epub+zip",
        )
        st.write(f"Saved to: {out_path}")

    # Batch mode: generate one EPUB per book discovered from the books/authors index
    if mode == "Batch from Books Index" and st.button(
        "Batch Generate EPUBs", type="primary"
    ):
        if not index_url:
            st.warning("Please enter the books index URL.")
            st.stop()
        if not is_allowed_url(index_url, allow_outside=False):
            st.error("Batch index URL must be a valid ebanglalibrary.com HTTP(S) URL.")
            st.stop()

        with st.spinner("Discovering books from index…"):
            book_urls = discover_books_from_index(
                index_url=index_url,
                max_books=max_books,
                max_index_pages=max_index_pages,
            )

        if not book_urls:
            st.error("No books discovered from the index.")
            st.stop()

        st.success(f"Discovered {len(book_urls)} book(s).")
        with st.spinner("Resolving book titles…"):
            book_titles: List[str] = []
            for bu in book_urls:
                try:
                    bh = fetch_html(bu)
                    rf, to, _ = parse_title_author_from_html(bh)
                    nm = rf or to or pretty_display_name_from_url(bu)
                except Exception:
                    nm = pretty_display_name_from_url(bu)
                book_titles.append(nm)
        st.dataframe({"title": book_titles, "url": book_urls})

        os.makedirs(OUTPUT_DIR, exist_ok=True)
        overall = st.progress(0)
        status = st.empty()
        saved_files: List[str] = []

        for b_idx, book_url in enumerate(book_urls, start=1):
            resolved_label = book_titles[b_idx - 1]
            try:
                status.write(f"Book {b_idx}/{len(book_urls)}: {resolved_label}")
                book_html = fetch_html(book_url)
                raw_full_title, meta_title_only, meta_author = parse_title_author_from_html(
                    book_html
                )
                book_title = raw_full_title or meta_title_only or "eBanglaLibrary Book"
                out_base = build_output_basename(
                    raw_full_title, meta_title_only, meta_author, book_html
                )
                out_path = resolve_output_path(OUTPUT_DIR, out_base, author=meta_author)
                os.makedirs(os.path.dirname(out_path), exist_ok=True)

                if (
                    not overwrite_existing
                    and os.path.exists(out_path)
                    and verify_epub_file(out_path).valid
                ):
                    status.write(f"Skipping existing valid file: {out_path}")
                    overall.progress(b_idx / len(book_urls))
                    continue

                cover_image: Optional[Tuple[str, bytes]] = None
                if extract_covers:
                    try:
                        cover_image = extract_cover_image(book_html, book_url)
                    except Exception as exc:
                        status.write(f"⚠️ Cover extraction failed for '{book_title}': {exc}")

                pairs = extract_lesson_pairs_from_book_page(book_url, book_html)
                lesson_name_map = {url: name for (name, url) in pairs}
                lessons = extract_lessons_from_book_page(book_url, book_html)[:per_book_cap]
                landing_item = extract_landing_page_item(
                    book_url,
                    book_html,
                    title=meta_title_only or raw_full_title,
                )
                items = (
                    _fetch_chapters(lessons, name_map=lesson_name_map, status_slot=status)
                    if lessons
                    else []
                )
                if landing_item is not None and all(u != book_url for _, u, _ in items):
                    items.insert(0, landing_item)

                if not items:
                    st.warning(f"No chapters extracted for book: {book_url}")
                else:
                    data, author = make_epub(
                        book_title,
                        items,
                        author=meta_author,
                        cover_image=cover_image,
                        embed_images=embed_images,
                    )
                    final_path = resolve_output_path(OUTPUT_DIR, out_base, author=author)
                    os.makedirs(os.path.dirname(final_path), exist_ok=True)

                    if (
                        not overwrite_existing
                        and os.path.exists(final_path)
                        and verify_epub_file(final_path).valid
                    ):
                        status.write(f"Skipping existing valid file: {final_path}")
                    elif (
                        verify_output
                        and not _render_verification_result(
                            verify_epub_bytes(data, source=f"{out_base}.epub")
                        )
                        and block_invalid_output
                    ):
                        st.error(f"Skipped saving corrupt EPUB: {final_path}")
                    else:
                        with open(final_path, "wb") as f:
                            f.write(data)
                        saved_files.append(final_path)
                        st.write(f"Saved: {final_path}")
            except Exception as exc:
                st.error(f"Book failed: {book_url} ({exc})")

            overall.progress(b_idx / len(book_urls))
            if throttle_min and b_idx < len(book_urls):
                time.sleep(throttle_min * 60.0)

        if saved_files:
            st.success(f"Generated {len(saved_files)} EPUB file(s).")
        else:
            st.error("No EPUBs were generated.")


if __name__ == "__main__":
    main()
