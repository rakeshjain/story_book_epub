"""
Web scraping and HTML sanitization helpers for eBanglaLibrary -> EPUB.
"""

from __future__ import annotations

import io
import ipaddress
import json
import os
import re
import socket
import time
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Deque, List, Optional, Set, Tuple
from urllib.parse import unquote, urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup, Comment, Declaration, ProcessingInstruction

try:
    from readability import Document  # optional

    _READABILITY_OK = True
except Exception:  # ImportError or others
    Document = None  # type: ignore
    _READABILITY_OK = False

try:
    from PIL import Image  # optional, used to validate/convert WebP covers

    _PIL_OK = True
except Exception:
    Image = None  # type: ignore
    _PIL_OK = False

SESSION_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124 Safari/537.36"
    )
}

_HTTP_SESSION: Optional[requests.Session] = None

# Use segment/token boundaries so legitimate paths like "/wp-content/uploads/" are not matched by "ads".
_SKIP_IMAGE_PATH_RE = re.compile(
    r"(?:^|[/_.-])("
    r"logo|favicon|sprite|ads?|advert|banner|placeholder|"
    r"comment|emoji|gravatar|profile|avatar|share|social|button|icon"
    r")(?:[/_.-]|$)",
    re.I,
)
_SKIP_IMAGE_DIRS = ("/wp-includes/", "/themes/")

_IMAGE_MAGIC_PREFIXES = (
    b"\xff\xd8\xff",  # JPEG
    b"\x89PNG\r\n\x1a\n",  # PNG
    b"GIF87a",
    b"GIF89a",
)

MAX_HTML_BYTES = 15 * 1024 * 1024  # 15 MiB
MAX_BINARY_BYTES = 20 * 1024 * 1024  # 20 MiB
MAX_REDIRECTS = 5
MAX_RETRY_AFTER_SECONDS = 60.0
MAX_REGEX_LENGTH = 256

_BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".arpa")


def _is_public_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True only for globally routable unicast IP addresses."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return (
        ip_obj.is_global
        and not ip_obj.is_private
        and not ip_obj.is_loopback
        and not ip_obj.is_link_local
        and not ip_obj.is_multicast
        and not ip_obj.is_reserved
        and not ip_obj.is_unspecified
    )


def validate_outbound_url(url: str, *, resolve_dns: bool = True) -> str:
    """Validate an outbound HTTP(S) URL against SSRF targets and unsafe schemes."""
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Unsupported or invalid URL: {url!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs with embedded credentials are not permitted.")

    host = parsed.hostname.rstrip(".").lower()
    if not host or host in _BLOCKED_HOSTNAMES or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise ValueError(f"Blocked internal hostname: {host!r}")

    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if not _is_public_ip(ip_literal):
            raise ValueError(f"Blocked non-public IP address: {host}")
        return cleaned

    if resolve_dns:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValueError(f"DNS resolution failed for {host}: {exc}") from exc
        if not infos:
            raise ValueError(f"No DNS addresses resolved for {host}")
        for info in infos:
            addr = info[4][0].split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(addr)
            except ValueError as exc:
                raise ValueError(f"Invalid resolved IP {addr!r} for {host}") from exc
            if not _is_public_ip(resolved_ip):
                raise ValueError(
                    f"Blocked URL resolving to non-public IP ({addr}) for host {host}"
                )

    return cleaned


def get_http_session() -> requests.Session:
    """Return a shared requests.Session configured with browser headers."""
    global _HTTP_SESSION
    if _HTTP_SESSION is None:
        session = requests.Session()
        session.headers.update(SESSION_HEADERS)
        _HTTP_SESSION = session
    return _HTTP_SESSION


def _parse_retry_after(val: Optional[str]) -> float:
    if not val:
        return 0.0
    try:
        return min(MAX_RETRY_AFTER_SECONDS, max(0.0, float(val.strip())))
    except Exception:
        pass
    try:
        dt = parsedate_to_datetime(val)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        return min(MAX_RETRY_AFTER_SECONDS, max(0.0, (dt - now).total_seconds()))
    except Exception:
        return 0.0


def _read_bounded_response(resp: requests.Response, max_bytes: int) -> bytes:
    """Read response body up to max_bytes to prevent memory exhaustion."""
    content_len = resp.headers.get("Content-Length")
    if content_len:
        try:
            if int(content_len) > max_bytes:
                raise ValueError(f"Response exceeds maximum allowed size ({max_bytes} bytes).")
        except ValueError as exc:
            if "exceeds maximum" in str(exc):
                raise

    chunks: List[bytes] = []
    total = 0
    for chunk in resp.iter_content(chunk_size=65536):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(f"Response exceeds maximum allowed size ({max_bytes} bytes).")
        chunks.append(chunk)
    return b"".join(chunks)


def _get_with_safe_redirects(
    sess: requests.Session,
    url: str,
    timeout: int,
    max_bytes: int,
) -> Tuple[requests.Response, bytes]:
    """Perform GET while validating the initial URL and every redirect hop against SSRF."""
    current_url = validate_outbound_url(url, resolve_dns=True)
    for _ in range(MAX_REDIRECTS + 1):
        resp = sess.get(
            current_url,
            timeout=timeout,
            allow_redirects=False,
            stream=True,
        )
        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location")
            resp.close()
            if not location:
                raise ValueError("Redirect response missing Location header.")
            next_url = urljoin(current_url, location.strip())
            current_url = validate_outbound_url(next_url, resolve_dns=True)
            continue
        try:
            body = _read_bounded_response(resp, max_bytes=max_bytes)
        except Exception:
            resp.close()
            raise
        return resp, body
    raise ValueError(f"Too many redirects while fetching {url}")


def _http_get_with_retry(
    url: str,
    timeout: int = 30,
    max_retries: int = 3,
    session: Optional[requests.Session] = None,
    max_bytes: int = MAX_HTML_BYTES,
) -> Tuple[requests.Response, bytes]:
    """Perform GET with SSRF protection, size limits, and retry/backoff on 429/5xx."""
    sess = session or get_http_session()
    attempt = 0
    backoff = 1.0
    last_exc: Optional[Exception] = None

    while attempt <= max_retries:
        try:
            resp, body = _get_with_safe_redirects(
                sess, url, timeout=timeout, max_bytes=max_bytes
            )
            if resp.status_code == 429:
                retry_after = _parse_retry_after(resp.headers.get("Retry-After"))
                wait_s = retry_after if retry_after > 0 else min(60.0, backoff)
                time.sleep(wait_s)
                attempt += 1
                backoff *= 2
                continue
            if 500 <= resp.status_code < 600:
                time.sleep(min(30.0, backoff))
                attempt += 1
                backoff *= 2
                continue
            resp.raise_for_status()
            return resp, body
        except requests.RequestException as exc:
            last_exc = exc
            if attempt >= max_retries:
                break
            time.sleep(min(30.0, backoff))
            attempt += 1
            backoff *= 2

    if last_exc:
        raise last_exc
    raise RuntimeError(f"HTTP request failed after retries: {url}")


def fetch_html(url: str, session: Optional[requests.Session] = None) -> str:
    """Download a URL and return decoded HTML text preserving Bengali characters."""
    resp, body = _http_get_with_retry(
        url, timeout=30, session=session, max_bytes=MAX_HTML_BYTES
    )
    encoding = resp.encoding
    if not encoding or encoding.lower() == "iso-8859-1":
        encoding = resp.apparent_encoding or "utf-8"
    try:
        return body.decode(encoding, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def fetch_binary(url: str, session: Optional[requests.Session] = None) -> Tuple[bytes, str]:
    """Download a binary asset and return (bytes, content_type)."""
    resp, body = _http_get_with_retry(
        url, timeout=30, session=session, max_bytes=MAX_BINARY_BYTES
    )
    content_type = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
    return body, content_type


def is_valid_image_bytes(data: bytes, content_type: str = "") -> bool:
    """Validate basic raster image headers (or Pillow decoding when available)."""
    if not data:
        return False
    if data.startswith(_IMAGE_MAGIC_PREFIXES):
        return True
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True
    if _PIL_OK and Image is not None:
        try:
            with Image.open(io.BytesIO(data)) as im:
                im.verify()
            return True
        except Exception:
            return False
    return False


def _normalize_cover_bytes(img_url: str, img_data: bytes) -> Tuple[str, bytes]:
    """Convert WebP cover images to JPEG when Pillow is installed for wide reader support."""
    is_webp = (
        len(img_data) >= 12 and img_data[:4] == b"RIFF" and img_data[8:12] == b"WEBP"
    )
    if is_webp and _PIL_OK and Image is not None:
        try:
            with Image.open(io.BytesIO(img_data)) as im:
                rgb = im.convert("RGB")
                out = io.BytesIO()
                rgb.save(out, format="JPEG", quality=90)
                base_url = img_url.split("?", 1)[0]
                if base_url.lower().endswith(".webp"):
                    new_url = base_url[:-5] + ".jpg"
                else:
                    new_url = "cover.jpg"
                return new_url, out.getvalue()
        except Exception:
            pass
    return img_url, img_data


def _should_skip_image_url(u: str) -> bool:
    low = (u or "").strip().lower()
    if not low or low.startswith("data:"):
        return True
    path_only = urlparse(low).path
    if any(d in path_only for d in _SKIP_IMAGE_DIRS):
        return True
    if _SKIP_IMAGE_PATH_RE.search(path_only):
        return True
    if path_only.endswith((".svg", ".gif", ".ico")):
        return True
    return False


def extract_cover_image(
    html: str,
    base_url: str,
    session: Optional[requests.Session] = None,
) -> Optional[Tuple[str, bytes]]:
    """Heuristically find and download a valid cover image from a page."""
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        return None

    candidates: List[Tuple[str, int, str]] = []

    # 1) Preload image links (href or imagesrcset)
    for link in soup.find_all("link", rel=lambda v: v and "preload" in v):
        if link.get("as") != "image":
            continue
        href = link.get("href")
        if href:
            candidates.append((href, 10, "preload href"))
        srcset = (link.get("imagesrcset") or "").strip()
        if srcset:
            parts = [part.strip() for part in srcset.split(",") if part.strip()]
            if parts:
                candidates.append((parts[0].split()[0], 9, "preload imagesrcset"))

    # 2) OpenGraph / Twitter meta images
    for attr_name, attr_val in (("property", "og:image"), ("name", "twitter:image")):
        meta = soup.find("meta", attrs={attr_name: attr_val})
        if meta and meta.get("content"):
            candidates.append((meta["content"].strip(), 8, attr_val))

    # 3) WordPress featured / post thumbnail / entry images
    for img in soup.select(
        "img.wp-post-image, img.entry-image, .featured-image img, .post-thumbnail img"
    ):
        src = img.get("data-src") or img.get("src")
        if src:
            candidates.append((src, 7, "featured image"))

    # 4) Fallback: images in the first 3 paragraphs
    for p in soup.find_all("p")[:3]:
        for img in p.find_all("img"):
            src = img.get("data-src") or img.get("src")
            if src:
                candidates.append((src, 3, "first paragraphs"))

    filtered: List[Tuple[str, int, str]] = []
    seen_keys: Set[str] = set()
    for raw_url, prio, reason in candidates:
        if _should_skip_image_url(raw_url):
            continue
        abs_url = urljoin(base_url, raw_url.strip())
        key = abs_url.split("?", 1)[0]
        if key in seen_keys:
            continue
        seen_keys.add(key)
        if "cdn.ebanglalibrary.com" in abs_url:
            prio += 2
        filtered.append((abs_url, prio, reason))

    filtered.sort(key=lambda x: x[1], reverse=True)

    for img_url, _, _ in filtered:
        try:
            img_data, content_type = fetch_binary(img_url, session=session)
            if not content_type.startswith("image/"):
                continue
            if not is_valid_image_bytes(img_data, content_type):
                continue
            return _normalize_cover_bytes(img_url, img_data)
        except Exception:
            continue

    return None


def _norm_text(s: str) -> str:
    """Normalize whitespace, dashes, and case for heading matching."""
    normalized = re.sub(r"[–—−]", "-", (s or "").strip().lower())
    return re.sub(r"\s+", " ", normalized)


# WordPress / LearnDash boilerplate classes and IDs to strip during sanitization.
# Avoid matching broad wrappers like `content-sidebar-wrap`, `learndash-wrapper`, or `ld-tabs`
# that wrap `.ld-tab-content.entry-content` on eBanglaLibrary pages.
_BOILERPLATE_ATTR_RE = re.compile(
    r"(?:^|\s)(?:"
    r"comments?|commentlist|commentform|respond|reply|share|social|"
    r"breadcrumbs?|sidebar|widget|advert|ad-[a-z0-9_-]*|"
    r"entry-comments|comments-area|comment-respond|comment-list|comment-body|comment-content|"
    r"comment-reply(?:-link|-title)?|comment-form(?:-[a-z0-9_-]+)?|comment-notes|"
    r"wp-block-comments|disqus_thread|reply-title|"
    r"comment-\d+|article-comment-\d+|"
    r"ld-focus-comments?(?:__[a-z0-9_-]+)?|ld-focus-comment|"
    r"ld-comments?(?:-[a-z0-9_-]+)?|ld-comment(?:-[a-z0-9_-]+)?|ld-expand-button-comments|"
    r"ld-lesson-status|ld-lesson-topic-list|ld-table-list|ld-item-list|ld-lesson-list|ld-topic-list|"
    r"ld-content-actions|ld-tabs-navigation|ld-breadcrumbs|ld-course-status|"
    r"ld-focus-header|ld-focus-sidebar|"
    r"ld-modal(?:-[a-z0-9_-]+)?|ld-login-modal(?:-[a-z0-9_-]+)?|"
    r"learndash-wrapper-login-modal|ld-js-register-account|"
    r"related-posts|site-header|site-footer|nav-primary|nav-secondary|genesis-sidebar|"
    r"adjacent-entry-pagination"
    r")(?:\s|$)",
    re.I,
)
_META_EXACT_RE = re.compile(r"(entry-meta|post-meta|postmetadata|meta-info)", re.I)
_ARCHIVE_INDEX_PATH_RE = re.compile(
    r"^/(?:books|authors)(?:/page/\d+)?/?$|^/authors/[^/]+(?:/page/\d+)?/?$"
)


_UNSAFE_TAGS = [
    "script",
    "style",
    "noscript",
    "form",
    "iframe",
    "object",
    "embed",
    "applet",
    "base",
    "meta",
    "link",
    "svg",
    "header",
    "footer",
    "nav",
    "aside",
]
_URI_ATTRS = ("href", "src", "xlink:href", "action", "formaction")
_ALLOWED_LINK_SCHEMES = {"", "http", "https", "mailto", "tel"}


def _is_safe_html_uri(raw_uri: str, *, allow_mailto: bool = False) -> bool:
    """Return True if a URI inside scraped HTML uses a safe scheme."""
    val = (raw_uri or "").strip()
    if not val or val.startswith("#"):
        return True
    # Strip ASCII control/whitespace characters before scheme parsing (blocks 'java\nscript:')
    normalized = re.sub(r"[\x00-\x20]+", "", val)
    parsed = urlparse(normalized)
    scheme = (parsed.scheme or "").lower()
    if allow_mailto:
        return scheme in _ALLOWED_LINK_SCHEMES
    return scheme in {"", "http", "https"}


def strip_unsafe_tags_and_attrs(soup: BeautifulSoup) -> None:
    """Remove active/dangerous HTML tags, inline event handlers, and unsafe URI schemes."""
    for tag in soup.find_all(_UNSAFE_TAGS):
        tag.decompose()

    for el in soup.find_all(True):
        for attr in list(el.attrs.keys()):
            low_attr = attr.lower()
            if low_attr.startswith("on") or low_attr == "srcdoc":
                del el.attrs[attr]
                continue
            if low_attr in _URI_ATTRS:
                val = el.attrs.get(attr)
                if isinstance(val, list):
                    val = " ".join(str(x) for x in val)
                allow_mailto = el.name == "a" and low_attr == "href"
                if not _is_safe_html_uri(str(val or ""), allow_mailto=allow_mailto):
                    del el.attrs[attr]


def sanitize_article_html(html_fragment: str) -> str:
    """Remove boilerplate, HTML comments, LearnDash UI widgets, active content, and broken images."""
    soup = BeautifulSoup(html_fragment or "", "lxml")

    # 0) Strip HTML comments / processing instructions (prevents lxml HtmlComment NoneType bugs in EbookLib)
    for node in list(
        soup.find_all(
            string=lambda text: isinstance(
                text, (Comment, ProcessingInstruction, Declaration)
            )
        )
    ):
        node.extract()

    # 1) Remove obvious non-content / active tags, inline event handlers, and unsafe URIs
    strip_unsafe_tags_and_attrs(soup)

    # 2) Remove LearnDash course navigation / status widgets, comment threads, and boilerplate classes
    to_remove = []
    for el in soup.find_all(True):
        el_id = el.get("id") or ""
        el_classes_raw = el.get("class")
        el_classes = " ".join(el_classes_raw) if isinstance(el_classes_raw, list) else str(el_classes_raw or "")
        el_role = el.get("role") or ""
        combined = f"{el_id} {el_classes} {el_role}"
        if _BOILERPLATE_ATTR_RE.search(combined) or _META_EXACT_RE.search(combined):
            to_remove.append(el)
    for el in to_remove:
        if getattr(el, "parent", None) is not None:
            el.decompose()

    # 3) Remove explicit comment-prompt blocks and comment count headers without harming Bengali story prose
    comment_prompt_re = re.compile(
        r"^(?:"
        r"(?:leave a comment|leave a reply|মন্তব্য\s*(?:করুন|লিখুন)|প্রতিক্রিয়া\s*(?:জানান|দিন))\b|"
        r"(?:\d+\s+comments?|(?:collapse|expand)\s+comments?)$"
        r")",
        re.I,
    )
    for tag_name in ("p", "div", "h2", "h3", "h4", "span", "button"):
        for el in list(soup.find_all(tag_name)):
            txt = el.get_text(" ", strip=True)
            if txt and len(txt) <= 80 and comment_prompt_re.search(txt):
                el.decompose()

    # 4) Remove anchors to comment sections
    for a in list(soup.find_all("a", href=True)):
        href = a["href"]
        if any(x in href for x in ("#respond", "#comments", "?replytocom=")):
            a.decompose()

    # 5) Remove navigation-only buttons/links (Bookmark, Next Lesson, Previous Lesson, etc.)
    nav_link_re = re.compile(
        r"^(?:back to book|next lesson|previous lesson|prev lesson|"
        r"bookmark(?:\s*[☆★])?|বুকমার্ক(?:\s*[☆★])?|"
        r"পূর্ববর্তী(?:\s*অধ্যায়)?|পরবর্তী(?:\s*অধ্যায়)?)$",
        re.I,
    )
    for el in list(soup.find_all(["a", "button"])):
        txt = el.get_text(" ", strip=True)
        id_cls = " ".join([el.get("id") or "", " ".join(el.get("class") or [])])
        if (txt and nav_link_re.match(txt)) or re.search(r"\bbookmark\b", id_cls, re.I):
            parent = el.parent
            if parent and parent.name in ("p", "div", "li", "span"):
                remaining = parent.get_text(" ", strip=True).replace(txt, "").strip()
                if not remaining:
                    parent.decompose()
                    continue
            el.decompose()

    # 6) Promote lazy-loaded images to `src`, or drop unusable/unsafe <img> tags
    for img in list(soup.find_all("img")):
        src = (img.get("src") or "").strip()
        lazy_src = (
            img.get("data-src")
            or img.get("data-lazy-src")
            or img.get("data-original")
            or ""
        ).strip()
        if (not src or src.startswith("data:image/")) and lazy_src:
            if _is_safe_html_uri(lazy_src):
                img["src"] = lazy_src
                src = lazy_src
            else:
                src = ""
        if not src or not _is_safe_html_uri(src):
            img.decompose()

    body = soup.body
    if body:
        return "".join(str(c) for c in body.contents)
    return str(soup)


def strip_redundant_headings(title: str, html_fragment: str) -> str:
    """Remove headings duplicating the chapter title (since make_epub prepends <h1>{title}</h1>)."""
    try:
        soup = BeautifulSoup(html_fragment, "lxml")
        want = _norm_text(title)
        for tag_name in ("h1", "h2", "h3"):
            for h in list(soup.find_all(tag_name)):
                txt = _norm_text(h.get_text(" ", strip=True))
                if not txt or not want:
                    continue
                if txt == want or txt in want or want in txt:
                    h.decompose()

        seen_texts: Set[str] = set()
        for tag_name in ("h1", "h2", "h3"):
            for h in list(soup.find_all(tag_name)):
                txt = _norm_text(h.get_text(" ", strip=True))
                key = f"{tag_name}:{txt}"
                if txt and key in seen_texts:
                    h.decompose()
                else:
                    seen_texts.add(key)

        body = soup.body
        return "".join(str(c) for c in body.contents) if body else str(soup)
    except Exception:
        return html_fragment


def html_has_meaningful_content(html_fragment: str) -> bool:
    """Return True if an HTML fragment contains visible text or embedded images."""
    soup = BeautifulSoup(html_fragment or "", "lxml")
    if soup.get_text(strip=True):
        return True
    if soup.find("img", src=True):
        return True
    return False


def extract_content(url: str, html: str) -> Tuple[str, str]:
    """Return (title, clean_html) from LearnDash tab containers, readability, or fallback selectors."""
    soup = BeautifulSoup(html, "lxml")
    title_tag = soup.find(["h1", "h2", "title"]) or soup.title
    fallback_title = title_tag.get_text(strip=True) if title_tag else "Untitled"

    # Prefer LearnDash's primary visible content container when present so course TOCs,
    # comments (.ld-focus-comments), login modals, and related-book grids are excluded.
    ld_tab = soup.select_one(".ld-tab-content.ld-visible.entry-content") or soup.select_one(
        ".ld-tab-content.entry-content"
    )
    if ld_tab is not None:
        cleaned = sanitize_article_html(str(ld_tab))
        cleaned = strip_redundant_headings(fallback_title, cleaned)
        return fallback_title, cleaned

    if _READABILITY_OK and Document is not None:
        try:
            doc = Document(html)
            title = doc.short_title() or fallback_title or "Untitled"
            content_html = doc.summary(html_partial=True)
            if content_html:
                cleaned = sanitize_article_html(content_html)
                cleaned = strip_redundant_headings(title, cleaned)
                if len(BeautifulSoup(cleaned, "lxml").get_text(strip=True)) > 150:
                    return title, cleaned
        except Exception:
            pass

    candidates = [
        {"name": "article"},
        {"name": "main"},
        {
            "name": "div",
            "attrs": {"class": re.compile(r"(post|entry|content|article|chapter|chap)", re.I)},
        },
        {
            "name": "section",
            "attrs": {"class": re.compile(r"content|chapter|chap", re.I)},
        },
    ]
    best = None
    for cand in candidates:
        nodes = soup.find_all(cand.get("name"), cand.get("attrs", {}))
        for n in nodes:
            text_len = len(n.get_text(strip=True))
            if text_len > 300 and (best is None or text_len > best[0]):
                best = (text_len, n)
    if best is not None:
        cleaned = sanitize_article_html(str(best[1]))
        cleaned = strip_redundant_headings(fallback_title, cleaned)
        return fallback_title, cleaned

    body = soup.body or soup
    cleaned = sanitize_article_html(str(body))
    cleaned = strip_redundant_headings(fallback_title, cleaned)
    return fallback_title, cleaned


def extract_landing_page_item(
    url: str,
    html: str,
    title: Optional[str] = None,
) -> Optional[Tuple[str, str, str]]:
    """Extract clean frontmatter/landing-page content from a book or start URL if meaningful."""
    if not url or not html:
        return None
    path_dec = unquote(urlparse(url).path or "")
    if _ARCHIVE_INDEX_PATH_RE.match(path_dec):
        return None

    extracted_title, content_html = extract_content(url, html)
    section_title = (title or "").strip() or extracted_title or "Introduction"
    content_html = strip_redundant_headings(section_title, content_html)
    if not html_has_meaningful_content(content_html):
        return None
    return section_title, url, content_html


def _clean_link(base_url: str, href: str) -> Optional[str]:
    """Resolve href to an absolute HTTP(S) URL and filter out non-HTML assets."""
    if not href:
        return None
    stripped = href.strip()
    if stripped.startswith(("mailto:", "tel:", "javascript:", "#")):
        return None
    abs_url = urljoin(base_url, stripped)
    abs_url, _frag = urldefrag(abs_url)
    parsed = urlparse(abs_url)
    if parsed.scheme not in ("http", "https"):
        return None
    if re.search(
        r"\.(jpg|jpeg|png|gif|webp|svg|pdf|zip|rar|7z|mp3|mp4|avi|webm)(?:\?|$)",
        abs_url,
        re.I,
    ):
        return None
    return abs_url


def _normalized_host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        return host[4:]
    return host


def _same_domain(u1: str, u2: str) -> bool:
    """Check if two URLs share the same site host (ignoring leading www.)."""
    h1 = _normalized_host(u1)
    h2 = _normalized_host(u2)
    return bool(h1 and h1 == h2)


def is_allowed_url(
    url: str,
    allowed_domain: str = "ebanglalibrary.com",
    allow_outside: bool = False,
) -> bool:
    """Validate URL scheme, block internal/SSRF hosts, and check allowed_domain."""
    try:
        cleaned = validate_outbound_url(url, resolve_dns=False)
    except ValueError:
        return False
    if allow_outside:
        return True
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    dom = allowed_domain.lower().lstrip(".")
    return host == dom or host.endswith("." + dom)


def pretty_display_name_from_url(u: str) -> str:
    """Derive a human-readable display name from the final URL path segment."""
    try:
        p = urlparse(u)
        path = (p.path or "/").rstrip("/")
        seg = path.split("/")[-1]
        seg = unquote(seg).replace("-", " ").replace("_", " ").strip()
        return seg or u
    except Exception:
        return u


def extract_lesson_pairs_from_book_page(start_url: str, html: str) -> List[Tuple[str, str]]:
    """Extract ordered, deduplicated (display_name, absolute_url) pairs for chapters."""
    soup = BeautifulSoup(html, "lxml")
    pairs: List[Tuple[str, str]] = []
    seen: Set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a.get("href")
        if not href or ("/lessons/" not in href and "/topics/" not in href):
            continue
        abs_link = _clean_link(start_url, href)
        if not abs_link or not _same_domain(start_url, abs_link) or abs_link in seen:
            continue
        seen.add(abs_link)
        txt = (a.get_text(" ", strip=True) or "").strip()
        if not txt:
            txt = os.path.basename(abs_link.split("?", 1)[0]) or abs_link
        pairs.append((txt, abs_link))
    return pairs


def extract_lessons_from_book_page(
    start_url: str, html: str, max_chapters: int = 50
) -> List[str]:
    """Extract ordered, deduplicated chapter URLs from a book page.

    The LearnDash TOC renders only ``num`` (default 50) chapters per load.
    For books whose pager reports more chapters than that (``total_items``
    > ``max_chapters``), follow the per-lesson "Next Lesson" chain starting
    from the last TOC chapter so all chapters are collected.

    Small books (<= max_chapters chapters) are unaffected: a single fast
    fetch, no extra requests, no aggressive crawling.
    """
    pairs = extract_lesson_pairs_from_book_page(start_url, html)
    urls = [url for _, url in pairs]

    pager = _read_pager_metadata(html)
    total_items = int(pager.get("total_items", 0) or 0)

    if total_items > max_chapters and urls:
        seed = urls[-1]
        urls = _follow_next_lesson_chain(start_url, seed, urls, total_items)

    return urls


def _read_pager_metadata(html: str) -> dict:
    """Read LearnDash pager metadata (total_items, total_pages, num) from a book page."""
    soup = BeautifulSoup(html, "lxml")
    pager = soup.select_one(".ld-pagination[data-pager-results]")
    if pager and pager.get("data-pager-results"):
        try:
            raw = pager["data-pager-results"].replace("&quot;", '"')
            return json.loads(raw)
        except Exception:
            pass
    return {}


def find_next_lesson_url(start_url: str, html: str) -> Optional[str]:
    """Find the "Next Lesson" link on a lesson page, if any."""
    soup = BeautifulSoup(html, "lxml")
    for a in soup.find_all("a", href=True):
        text = (a.get_text(" ", strip=True) or "").strip().lower()
        href = a["href"]
        if "/lessons/" not in href and "/topics/" not in href:
            continue
        if text in ("next lesson", "next") or "পরবর্তী" in text or "পাঠ" in text:
            abs_link = _clean_link(start_url, href)
            if abs_link and _same_domain(start_url, abs_link):
                return abs_link
    return None


def _follow_next_lesson_chain(
    start_url: str,
    seed_url: str,
    known_urls: List[str],
    total_items: int,
    max_steps: int = 500,
) -> List[str]:
    """Walk the "Next Lesson" chain from seed_url, appending new chapter URLs.

    Bounded by ``total_items`` and ``max_steps`` so it cannot run away.
    """
    chain_urls = list(known_urls)
    seen: Set[str] = set(chain_urls)
    current = seed_url
    steps = 0
    while steps < max_steps and len(chain_urls) < total_items:
        try:
            html = fetch_html(current)
        except Exception:
            break
        next_url = find_next_lesson_url(current, html)
        if not next_url or next_url in seen:
            break
        chain_urls.append(next_url)
        seen.add(next_url)
        current = next_url
        steps += 1
    return chain_urls


def parse_title_author_from_html(
    html: str,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Parse page title into (raw_full_title, title_only, author) using '-' or '–' separator."""
    soup = BeautifulSoup(html, "lxml")
    raw = None
    if soup.title and soup.title.string:
        raw = soup.title.string.strip()
    else:
        h1 = soup.find("h1")
        if h1:
            raw = h1.get_text(strip=True)
    if not raw:
        return None, None, None
    parts = re.split(r"\s[-–]\s", raw, maxsplit=1)
    if len(parts) == 2:
        title = parts[0].strip() or None
        author = parts[1].strip() or None
        return raw, title, author
    return raw, raw, None


def derive_author_full(html: str, author_token: Optional[str]) -> Optional[str]:
    """Expand an abbreviated author token using nearby Bengali text from the page."""
    if not html or not author_token:
        return author_token
    try:
        soup = BeautifulSoup(html, "lxml")
        corpus = soup.get_text(" ", strip=True)
        if not corpus:
            return author_token
        pat = re.compile(
            rf"([\u0980-\u09FF\s]{{0,20}}{re.escape(author_token)}[\u0980-\u09FF\s]{{0,20}})"
        )
        matches = pat.findall(corpus)
        if not matches:
            return author_token
        cand = re.sub(r"\s+", " ", max(matches, key=len)).strip()
        words = cand.split()
        if len(words) > 4:
            cand = " ".join(words[:4])
        return cand or author_token
    except Exception:
        return author_token


def page_indicates_edited(html: str) -> bool:
    """Return True if the page text contains Bengali editorial markers."""
    if not html:
        return False
    text = BeautifulSoup(html, "lxml").get_text(" ", strip=True)
    return any(tok in text for tok in ("সম্পাদিত", "সম্পাদক", "সম্পাদনা"))


def _compile_optional_regex(pattern: str, label: str) -> Optional[re.Pattern]:
    if not pattern:
        return None
    if len(pattern) > MAX_REGEX_LENGTH:
        raise ValueError(
            f"{label.capitalize()} regex exceeds maximum length ({MAX_REGEX_LENGTH} characters)."
        )
    try:
        return re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"Invalid {label} regex '{pattern}': {exc}") from exc


def discover_links(
    start_url: str,
    max_depth: int = 1,
    allow_outside: bool = False,
    include_pattern: str = "",
    exclude_pattern: str = "",
    max_pages: int = 100,
) -> List[str]:
    """Discover chapter/article links from a TOC/start page."""
    include_re = _compile_optional_regex(include_pattern, "include")
    exclude_re = _compile_optional_regex(exclude_pattern, "exclude")

    try:
        start_html = fetch_html(start_url)
        lessons = extract_lessons_from_book_page(start_url, start_html)
        if lessons:
            if include_re:
                lessons = [u for u in lessons if include_re.search(u)]
            if exclude_re:
                lessons = [u for u in lessons if not exclude_re.search(u)]
            if not allow_outside:
                lessons = [u for u in lessons if _same_domain(start_url, u)]
            return lessons[:max_pages]
    except Exception:
        pass

    queue: Deque[Tuple[str, int]] = deque([(start_url, 0)])
    visited_pages: Set[str] = set()
    found: List[str] = []

    while queue and len(visited_pages) < max_pages:
        url, depth = queue.popleft()
        if url in visited_pages:
            continue
        visited_pages.add(url)
        try:
            html = fetch_html(url)
        except Exception:
            continue
        soup = BeautifulSoup(html, "lxml")

        for a in soup.find_all("a", href=True):
            link = _clean_link(url, a.get("href"))
            if not link:
                continue
            if not allow_outside and not _same_domain(start_url, link):
                continue
            if include_re and not include_re.search(link):
                continue
            if exclude_re and exclude_re.search(link):
                continue
            if link not in found:
                found.append(link)

        if depth < max_depth:
            neighbors_added = 0
            for a in soup.find_all("a", href=True):
                link = _clean_link(url, a.get("href"))
                if not link or link in visited_pages:
                    continue
                if not allow_outside and not _same_domain(start_url, link):
                    continue
                if include_re and not include_re.search(link):
                    continue
                if exclude_re and exclude_re.search(link):
                    continue
                queue.append((link, depth + 1))
                neighbors_added += 1
                if neighbors_added >= 50:
                    break

    found = [u for u in found if u != start_url]
    found.sort(key=lambda u: (len(urlparse(u).path), u))
    return found[:max_pages]


def discover_books_from_index(
    index_url: str,
    max_books: int = 500,
    max_index_pages: int = 20,
) -> List[str]:
    """Discover individual book pages from Books, Authors, or single Author index pages."""

    def _is_books_index_path(path_dec: str) -> bool:
        return re.match(r"^/books/(?:page/\d+/?)?$", path_dec) is not None

    def _is_authors_index_path(path_dec: str) -> bool:
        return re.match(r"^/authors/(?:page/\d+/?)?$", path_dec) is not None

    def _is_index_path(path_dec: str) -> bool:
        return _is_books_index_path(path_dec) or _is_authors_index_path(path_dec)

    def _author_slug_from_path(path_dec: str) -> Optional[str]:
        m = re.match(r"^/authors/([^/]+)/(?:page/\d+/?)?$", path_dec)
        return m.group(1) if m else None

    def _looks_like_book_page_path(path_dec: str) -> bool:
        return bool(re.search(r"/books?/", path_dec))

    start_path_dec = unquote(urlparse(index_url).path or "")
    starting_author_slug = _author_slug_from_path(start_path_dec)

    queue: Deque[str] = deque([index_url])
    visited_index_pages: Set[str] = set()
    found_books: List[str] = []
    seen_books: Set[str] = set()

    while (
        queue
        and len(visited_index_pages) < max_index_pages
        and len(found_books) < max_books
    ):
        page_url = queue.popleft()
        if page_url in visited_index_pages:
            continue
        visited_index_pages.add(page_url)
        try:
            html = fetch_html(page_url)
        except Exception:
            continue
        soup = BeautifulSoup(html, "lxml")

        for a in soup.find_all("a", href=True):
            link = _clean_link(page_url, a.get("href"))
            if not link or not _same_domain(index_url, link):
                continue
            path_dec = unquote(urlparse(link).path or "")
            if not _looks_like_book_page_path(path_dec) or _is_books_index_path(path_dec):
                continue
            if link not in seen_books:
                seen_books.add(link)
                found_books.append(link)
                if len(found_books) >= max_books:
                    break

        if len(visited_index_pages) < max_index_pages:
            for a in soup.find_all("a", href=True):
                link = _clean_link(page_url, a.get("href"))
                if not link or not _same_domain(index_url, link):
                    continue
                path_dec = unquote(urlparse(link).path or "")
                slug = _author_slug_from_path(path_dec)
                if starting_author_slug:
                    allow = slug == starting_author_slug
                else:
                    allow = _is_index_path(path_dec) or slug is not None
                if allow and link not in visited_index_pages:
                    queue.append(link)

    return found_books[:max_books]
