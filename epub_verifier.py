"""
Output EPUB verification module.

Validates EPUB archives (bytes, files, or directories) for structural,
package (OPF), navigation (EPUB 3 nav / EPUB 2 NCX), XHTML, and asset integrity.

Can be used programmatically:
    from epub_verifier import verify_epub_bytes, verify_epub_file

Or from the command line:
    python3 epub_verifier.py output/
"""

from __future__ import annotations

import argparse
import io
import json
import os
import posixpath
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Set, Tuple
from urllib.parse import unquote, urlparse

Severity = Literal["error", "warning"]

OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
XHTML_NS = "http://www.w3.org/1999/xhtml"
EPUB_NS = "http://www.idpf.org/2007/ops"
NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"
XLINK_NS = "http://www.w3.org/1999/xlink"

EXPECTED_MIMETYPE = b"application/epub+zip"
XHTML_MEDIA_TYPES = {"application/xhtml+xml", "text/html"}
IMAGE_MEDIA_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/svg+xml",
}
MAX_ZIP_ENTRIES = 10_000
MAX_ARCHIVE_ENTRY_BYTES = 50 * 1024 * 1024  # 50 MiB
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 200 * 1024 * 1024  # 200 MiB
_XML_ENTITY_DECL_RE = re.compile(rb"<!ENTITY\b", re.IGNORECASE)


@dataclass(frozen=True)
class VerificationIssue:
    """Single validation finding inside an EPUB."""

    severity: Severity
    code: str
    message: str
    location: Optional[str] = None


@dataclass
class VerificationResult:
    """Verification outcome for a single EPUB file or byte buffer."""

    source: str
    valid: bool
    issues: List[VerificationIssue] = field(default_factory=list)
    stats: Dict[str, Any] = field(default_factory=dict)

    @property
    def errors(self) -> List[VerificationIssue]:
        """Return only error-severity verification issues."""
        return [issue for issue in self.issues if issue.severity == "error"]

    @property
    def warnings(self) -> List[VerificationIssue]:
        """Return only warning-severity verification issues."""
        return [issue for issue in self.issues if issue.severity == "warning"]

    def summary(self) -> str:
        """Return a one-line human-readable verification summary."""
        status = "VALID" if self.valid else "INVALID"
        return (
            f"{status}: {self.source} "
            f"({len(self.errors)} error(s), {len(self.warnings)} warning(s))"
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the verification result into a JSON-friendly dictionary."""
        return {
            "source": self.source,
            "valid": self.valid,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "stats": self.stats,
            "issues": [asdict(issue) for issue in self.issues],
        }


def _resolve_archive_path(base_dir: str, href: str) -> Optional[str]:
    """Resolve an OPF/XHTML relative href to a normalized ZIP entry path."""
    if not href:
        return None
    raw = href.split("#", 1)[0].split("?", 1)[0].strip()
    if not raw:
        return None
    decoded = unquote(raw)
    if decoded.startswith("/"):
        joined = decoded.lstrip("/")
    elif base_dir:
        joined = posixpath.join(base_dir, decoded)
    else:
        joined = decoded
    normalized = posixpath.normpath(joined)
    if normalized in ("", ".") or normalized.startswith("../"):
        return None
    return normalized


def _is_external_uri(href: str) -> bool:
    """Return True if href uses a non-local scheme (http, https, data, mailto, etc.)."""
    stripped = (href or "").strip()
    if not stripped or stripped.startswith("#"):
        return False
    parsed = urlparse(stripped)
    return bool(parsed.scheme)


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _check_image_magic(data: bytes, media_type: str) -> bool:
    """Lightweight signature check for common EPUB image formats."""
    if not data:
        return False
    mt = (media_type or "").lower()
    if mt in ("image/jpeg", "image/jpg"):
        return data.startswith(b"\xff\xd8\xff")
    if mt == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if mt == "image/gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if mt == "image/webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if mt == "image/svg+xml":
        return b"<svg" in data[:1024].lower()
    return True


def _parse_xml(
    data: bytes,
    location: str,
    issues: List[VerificationIssue],
    code: str = "INVALID_XML",
) -> Optional[ET.Element]:
    if _XML_ENTITY_DECL_RE.search(data):
        issues.append(
            VerificationIssue(
                severity="error",
                code="UNSAFE_XML_ENTITY",
                message="XML document contains disallowed <!ENTITY declaration.",
                location=location,
            )
        )
        return None
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        issues.append(
            VerificationIssue(
                severity="error",
                code=code,
                message=f"Malformed XML: {exc}",
                location=location,
            )
        )
        return None


def _validate_mimetype(
    zf: zipfile.ZipFile,
    infos: List[zipfile.ZipInfo],
    issues: List[VerificationIssue],
) -> None:
    if not infos:
        issues.append(
            VerificationIssue(
                severity="error",
                code="EMPTY_ARCHIVE",
                message="EPUB ZIP archive contains no entries.",
            )
        )
        return

    first = infos[0]
    if first.filename != "mimetype":
        issues.append(
            VerificationIssue(
                severity="error",
                code="MIMETYPE_NOT_FIRST",
                message=f"First ZIP entry must be 'mimetype', found '{first.filename}'.",
                location=first.filename,
            )
        )

    if "mimetype" not in zf.namelist():
        issues.append(
            VerificationIssue(
                severity="error",
                code="MISSING_MIMETYPE",
                message="Missing required 'mimetype' file.",
                location="mimetype",
            )
        )
        return

    mimetype_info = zf.getinfo("mimetype")
    if mimetype_info.compress_type != zipfile.ZIP_STORED:
        issues.append(
            VerificationIssue(
                severity="error",
                code="MIMETYPE_COMPRESSED",
                message="'mimetype' entry must be stored uncompressed (ZIP_STORED).",
                location="mimetype",
            )
        )

    content = zf.read("mimetype")
    if content != EXPECTED_MIMETYPE:
        issues.append(
            VerificationIssue(
                severity="error",
                code="INVALID_MIMETYPE_CONTENT",
                message=f"Expected mimetype {EXPECTED_MIMETYPE!r}, got {content!r}.",
                location="mimetype",
            )
        )


def _find_opf_path(
    zf: zipfile.ZipFile,
    archive_names: Set[str],
    issues: List[VerificationIssue],
) -> Optional[str]:
    container_path = "META-INF/container.xml"
    if container_path not in archive_names:
        issues.append(
            VerificationIssue(
                severity="error",
                code="MISSING_CONTAINER_XML",
                message="Missing required 'META-INF/container.xml'.",
                location=container_path,
            )
        )
        return None

    root = _parse_xml(zf.read(container_path), container_path, issues)
    if root is None:
        return None

    rootfiles = [
        el
        for el in root.iter()
        if _local_name(el.tag) == "rootfile"
    ]
    if not rootfiles:
        issues.append(
            VerificationIssue(
                severity="error",
                code="MISSING_ROOTFILE",
                message="container.xml does not declare any <rootfile>.",
                location=container_path,
            )
        )
        return None

    opf_path: Optional[str] = None
    for rf in rootfiles:
        media_type = rf.attrib.get("media-type", "")
        full_path = rf.attrib.get("full-path", "").strip()
        if media_type == "application/oebps-package+xml" and full_path:
            opf_path = full_path
            break

    if not opf_path:
        opf_path = rootfiles[0].attrib.get("full-path", "").strip()

    if not opf_path:
        issues.append(
            VerificationIssue(
                severity="error",
                code="EMPTY_ROOTFILE_PATH",
                message="<rootfile> in container.xml has an empty 'full-path'.",
                location=container_path,
            )
        )
        return None

    if opf_path not in archive_names:
        issues.append(
            VerificationIssue(
                severity="error",
                code="MISSING_OPF",
                message=f"OPF package file '{opf_path}' declared in container.xml is missing from archive.",
                location=opf_path,
            )
        )
        return None

    return opf_path


def _validate_nav_document(
    zf: zipfile.ZipFile,
    nav_path: str,
    archive_names: Set[str],
    issues: List[VerificationIssue],
) -> None:
    root = _parse_xml(zf.read(nav_path), nav_path, issues, code="INVALID_NAV_XHTML")
    if root is None:
        return

    nav_dir = posixpath.dirname(nav_path)
    toc_navs = []
    for nav_el in root.iter():
        if _local_name(nav_el.tag) != "nav":
            continue
        epub_type = nav_el.attrib.get(f"{{{EPUB_NS}}}type", "")
        role = nav_el.attrib.get("role", "")
        if "toc" in epub_type.split() or "doc-toc" in role.split():
            toc_navs.append(nav_el)

    if not toc_navs:
        issues.append(
            VerificationIssue(
                severity="error",
                code="MISSING_NAV_TOC",
                message="EPUB 3 navigation document has no <nav epub:type='toc'> element.",
                location=nav_path,
            )
        )
        return

    links = [
        a.attrib.get("href", "")
        for nav_el in toc_navs
        for a in nav_el.iter()
        if _local_name(a.tag) == "a" and a.attrib.get("href")
    ]
    if not links:
        issues.append(
            VerificationIssue(
                severity="warning",
                code="EMPTY_NAV_TOC",
                message="Navigation document TOC contains no chapter links.",
                location=nav_path,
            )
        )
        return

    for href in links:
        if _is_external_uri(href):
            continue
        target = _resolve_archive_path(nav_dir, href)
        if not target or target not in archive_names:
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="BROKEN_NAV_LINK",
                    message=f"Navigation link '{href}' points to missing archive entry '{target}'.",
                    location=nav_path,
                )
            )


def _validate_ncx_document(
    zf: zipfile.ZipFile,
    ncx_path: str,
    archive_names: Set[str],
    issues: List[VerificationIssue],
) -> None:
    root = _parse_xml(zf.read(ncx_path), ncx_path, issues, code="INVALID_NCX")
    if root is None:
        return

    ncx_dir = posixpath.dirname(ncx_path)
    contents = [
        el.attrib.get("src", "")
        for el in root.iter()
        if _local_name(el.tag) == "content"
    ]
    if not contents:
        issues.append(
            VerificationIssue(
                severity="warning",
                code="EMPTY_NCX",
                message="NCX table of contents contains no <content> entries.",
                location=ncx_path,
            )
        )
        return

    for src in contents:
        if not src or _is_external_uri(src):
            continue
        target = _resolve_archive_path(ncx_dir, src)
        if not target or target not in archive_names:
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="BROKEN_NCX_LINK",
                    message=f"NCX <content src='{src}'> points to missing archive entry '{target}'.",
                    location=ncx_path,
                )
            )


def _validate_xhtml_item(
    zf: zipfile.ZipFile,
    item_path: str,
    archive_names: Set[str],
    issues: List[VerificationIssue],
) -> None:
    raw = zf.read(item_path)
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        issues.append(
            VerificationIssue(
                severity="error",
                code="INVALID_UTF8",
                message=f"XHTML document is not valid UTF-8: {exc}",
                location=item_path,
            )
        )
        return

    root = _parse_xml(raw, item_path, issues, code="INVALID_XHTML")
    if root is None:
        return

    item_dir = posixpath.dirname(item_path)
    body = None
    for el in root.iter():
        if _local_name(el.tag) == "body":
            body = el
            break

    if body is None:
        issues.append(
            VerificationIssue(
                severity="error",
                code="MISSING_BODY",
                message="XHTML document has no <body> element.",
                location=item_path,
            )
        )
        return

    text = "".join(body.itertext()).strip()
    has_media = any(
        _local_name(el.tag) in ("img", "svg", "image")
        for el in body.iter()
    )
    if not text and not has_media:
        issues.append(
            VerificationIssue(
                severity="warning",
                code="EMPTY_CONTENT_DOCUMENT",
                message="XHTML document body has no text or media content.",
                location=item_path,
            )
        )

    for el in root.iter():
        tag_name = _local_name(el.tag)
        if tag_name == "img":
            src = el.attrib.get("src")
            if src is None or not src.strip():
                issues.append(
                    VerificationIssue(
                        severity="warning",
                        code="EMPTY_IMAGE_SRC",
                        message="<img> element has an empty or missing 'src' attribute.",
                        location=item_path,
                    )
                )
            elif not _is_external_uri(src):
                target = _resolve_archive_path(item_dir, src)
                if not target or target not in archive_names:
                    issues.append(
                        VerificationIssue(
                            severity="error",
                            code="MISSING_IMAGE_ASSET",
                            message=f"<img> src '{src}' points to missing archive entry '{target}'.",
                            location=item_path,
                        )
                    )
        elif tag_name == "image":
            href = el.attrib.get(f"{{{XLINK_NS}}}href") or el.attrib.get("href") or ""
            if href and not _is_external_uri(href):
                target = _resolve_archive_path(item_dir, href)
                if not target or target not in archive_names:
                    issues.append(
                        VerificationIssue(
                            severity="error",
                            code="MISSING_IMAGE_ASSET",
                            message=f"<image> href '{href}' points to missing archive entry '{target}'.",
                            location=item_path,
                        )
                    )
        elif tag_name == "link":
            href = el.attrib.get("href", "")
            if href and not _is_external_uri(href):
                target = _resolve_archive_path(item_dir, href)
                if not target or target not in archive_names:
                    issues.append(
                        VerificationIssue(
                            severity="error",
                            code="MISSING_LINKED_ASSET",
                            message=f"<link href='{href}'> points to missing archive entry '{target}'.",
                            location=item_path,
                        )
                    )


def verify_epub_bytes(data: bytes, source: str = "<bytes>") -> VerificationResult:
    """Verify an in-memory EPUB archive and return a VerificationResult."""
    issues: List[VerificationIssue] = []
    stats: Dict[str, Any] = {"file_size": len(data)}

    if not data:
        issues.append(
            VerificationIssue(
                severity="error",
                code="EMPTY_FILE",
                message="EPUB data is empty (0 bytes).",
            )
        )
        return VerificationResult(source=source, valid=False, issues=issues, stats=stats)

    try:
        zf = zipfile.ZipFile(io.BytesIO(data), "r")
    except zipfile.BadZipFile as exc:
        issues.append(
            VerificationIssue(
                severity="error",
                code="INVALID_ZIP",
                message=f"File is not a valid ZIP archive: {exc}",
            )
        )
        return VerificationResult(source=source, valid=False, issues=issues, stats=stats)

    with zf:
        infos = zf.infolist()
        raw_names = [info.filename for info in infos]
        stats["zip_entries"] = len(raw_names)

        if len(infos) > MAX_ZIP_ENTRIES:
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="ARCHIVE_TOO_LARGE",
                    message=f"ZIP archive has too many entries ({len(infos)} > {MAX_ZIP_ENTRIES}).",
                )
            )
            return VerificationResult(source=source, valid=False, issues=issues, stats=stats)

        total_uncompressed = 0
        for info in infos:
            if info.file_size > MAX_ARCHIVE_ENTRY_BYTES:
                issues.append(
                    VerificationIssue(
                        severity="error",
                        code="ARCHIVE_TOO_LARGE",
                        message=f"ZIP entry '{info.filename}' exceeds max size ({info.file_size} bytes).",
                        location=info.filename,
                    )
                )
                return VerificationResult(source=source, valid=False, issues=issues, stats=stats)
            total_uncompressed += info.file_size
        if total_uncompressed > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="ARCHIVE_TOO_LARGE",
                    message=f"Total uncompressed EPUB size ({total_uncompressed} bytes) exceeds limit.",
                )
            )
            return VerificationResult(source=source, valid=False, issues=issues, stats=stats)

        # Detect duplicate ZIP entry names (e.g. duplicate cover files)
        seen_zip_names: Set[str] = set()
        for name in raw_names:
            if name in seen_zip_names:
                issues.append(
                    VerificationIssue(
                        severity="error",
                        code="DUPLICATE_ZIP_ENTRY",
                        message=f"Duplicate entry '{name}' in ZIP archive.",
                        location=name,
                    )
                )
            seen_zip_names.add(name)

        bad_member = zf.testzip()
        if bad_member is not None:
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="CORRUPT_ZIP_CRC",
                    message=f"CRC checksum failure for archive entry '{bad_member}'.",
                    location=bad_member,
                )
            )

        _validate_mimetype(zf, infos, issues)
        opf_path = _find_opf_path(zf, seen_zip_names, issues)
        if opf_path is None:
            return VerificationResult(
                source=source,
                valid=not any(i.severity == "error" for i in issues),
                issues=issues,
                stats=stats,
            )

        opf_root = _parse_xml(zf.read(opf_path), opf_path, issues, code="INVALID_OPF")
        if opf_root is None:
            return VerificationResult(
                source=source,
                valid=False,
                issues=issues,
                stats=stats,
            )

        opf_dir = posixpath.dirname(opf_path)
        epub_version = opf_root.attrib.get("version", "").strip()
        stats["epub_version"] = epub_version

        # Metadata checks
        titles = [
            (el.text or "").strip()
            for el in opf_root.iter()
            if el.tag == f"{{{DC_NS}}}title"
        ]
        languages = [
            (el.text or "").strip()
            for el in opf_root.iter()
            if el.tag == f"{{{DC_NS}}}language"
        ]
        identifiers = [
            (el.text or "").strip()
            for el in opf_root.iter()
            if el.tag == f"{{{DC_NS}}}identifier"
        ]
        stats["title"] = next((t for t in titles if t), None)
        if not stats["title"]:
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="MISSING_TITLE",
                    message="OPF metadata is missing a non-empty <dc:title>.",
                    location=opf_path,
                )
            )
        if not any(languages):
            issues.append(
                VerificationIssue(
                    severity="warning",
                    code="MISSING_LANGUAGE",
                    message="OPF metadata is missing a non-empty <dc:language>.",
                    location=opf_path,
                )
            )
        if not any(identifiers):
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="MISSING_IDENTIFIER",
                    message="OPF metadata is missing a non-empty <dc:identifier>.",
                    location=opf_path,
                )
            )

        dates = [
            (el.text or "").strip()
            for el in opf_root.iter()
            if el.tag == f"{{{DC_NS}}}date"
        ]
        if not any(dates):
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="MISSING_DATE",
                    message="OPF metadata is missing a non-empty <dc:date>.",
                    location=opf_path,
                )
            )

        publishers = [
            (el.text or "").strip()
            for el in opf_root.iter()
            if el.tag == f"{{{DC_NS}}}publisher"
        ]
        if not any(publishers):
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="MISSING_PUBLISHER",
                    message="OPF metadata is missing a non-empty <dc:publisher>.",
                    location=opf_path,
                )
            )

        rendition_props = [
            el.attrib.get("property", "")
            for el in opf_root.iter()
            if _local_name(el.tag) == "meta"
            and el.attrib.get("property", "").startswith("rendition:")
        ]
        if not rendition_props:
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="MISSING_RENDITION_METADATA",
                    message="OPF metadata is missing EPUB 3 rendition:* metadata (layout/spread/orientation/viewport).",
                    location=opf_path,
                )
            )

        # Manifest checks
        manifest_el = next(
            (el for el in opf_root if _local_name(el.tag) == "manifest"), None
        )
        if manifest_el is None:
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="MISSING_MANIFEST",
                    message="OPF package is missing <manifest>.",
                    location=opf_path,
                )
            )
            return VerificationResult(
                source=source, valid=False, issues=issues, stats=stats
            )

        manifest_by_id: Dict[str, Tuple[str, str, str]] = {}
        seen_href_paths: Dict[str, str] = {}
        nav_paths: List[str] = []
        ncx_items: Dict[str, str] = {}
        has_cover_image = False

        for item in manifest_el:
            if _local_name(item.tag) != "item":
                continue
            item_id = item.attrib.get("id", "").strip()
            href = item.attrib.get("href", "").strip()
            media_type = item.attrib.get("media-type", "").strip()
            properties = item.attrib.get("properties", "").split()

            if not item_id:
                issues.append(
                    VerificationIssue(
                        severity="error",
                        code="MISSING_MANIFEST_ID",
                        message=f"Manifest item with href='{href}' is missing 'id'.",
                        location=opf_path,
                    )
                )
                continue
            if item_id in manifest_by_id:
                issues.append(
                    VerificationIssue(
                        severity="error",
                        code="DUPLICATE_MANIFEST_ID",
                        message=f"Duplicate manifest item id '{item_id}'.",
                        location=opf_path,
                    )
                )

            if not href:
                issues.append(
                    VerificationIssue(
                        severity="error",
                        code="MISSING_MANIFEST_HREF",
                        message=f"Manifest item '{item_id}' is missing 'href'.",
                        location=opf_path,
                    )
                )
                continue

            resolved = _resolve_archive_path(opf_dir, href)
            if not resolved:
                issues.append(
                    VerificationIssue(
                        severity="error",
                        code="INVALID_MANIFEST_HREF",
                        message=f"Manifest item '{item_id}' has invalid href '{href}'.",
                        location=opf_path,
                    )
                )
                continue

            if resolved in seen_href_paths:
                issues.append(
                    VerificationIssue(
                        severity="error",
                        code="DUPLICATE_MANIFEST_HREF",
                        message=f"Manifest items '{seen_href_paths[resolved]}' and '{item_id}' both reference '{resolved}'.",
                        location=opf_path,
                    )
                )
            else:
                seen_href_paths[resolved] = item_id

            if not media_type:
                issues.append(
                    VerificationIssue(
                        severity="warning",
                        code="MISSING_MEDIA_TYPE",
                        message=f"Manifest item '{item_id}' is missing 'media-type'.",
                        location=opf_path,
                    )
                )

            manifest_by_id[item_id] = (resolved, media_type, " ".join(properties))

            if resolved not in seen_zip_names:
                issues.append(
                    VerificationIssue(
                        severity="error",
                        code="MISSING_MANIFEST_FILE",
                        message=f"Manifest item '{item_id}' references missing archive file '{resolved}'.",
                        location=resolved,
                    )
                )
                continue

            if "nav" in properties:
                nav_paths.append(resolved)
            if media_type == "application/x-dtbncx+xml":
                ncx_items[item_id] = resolved
            if "cover-image" in properties or item_id == "cover-img":
                has_cover_image = True

            if media_type in XHTML_MEDIA_TYPES and resolved not in nav_paths:
                _validate_xhtml_item(zf, resolved, seen_zip_names, issues)
            elif media_type in IMAGE_MEDIA_TYPES:
                img_bytes = zf.read(resolved)
                if not img_bytes:
                    issues.append(
                        VerificationIssue(
                            severity="error",
                            code="EMPTY_IMAGE_FILE",
                            message=f"Image file '{resolved}' is empty (0 bytes).",
                            location=resolved,
                        )
                    )
                elif not _check_image_magic(img_bytes, media_type):
                    issues.append(
                        VerificationIssue(
                            severity="warning",
                            code="IMAGE_FORMAT_MISMATCH",
                            message=f"Image '{resolved}' bytes do not match declared media-type '{media_type}'.",
                            location=resolved,
                        )
                    )

        stats["manifest_count"] = len(manifest_by_id)
        stats["has_cover"] = has_cover_image
        stats["has_nav"] = len(nav_paths) > 0
        stats["has_ncx"] = len(ncx_items) > 0

        if epub_version.startswith("3") and not nav_paths:
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="MISSING_EPUB3_NAV",
                    message="EPUB 3 package is missing a valid navigation document (properties='nav').",
                    location=opf_path,
                )
            )

        for nav_path in nav_paths:
            _validate_nav_document(zf, nav_path, seen_zip_names, issues)

        for ncx_path in ncx_items.values():
            _validate_ncx_document(zf, ncx_path, seen_zip_names, issues)

        # Spine checks
        spine_el = next(
            (el for el in opf_root if _local_name(el.tag) == "spine"), None
        )
        if spine_el is None:
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="MISSING_SPINE",
                    message="OPF package is missing <spine>.",
                    location=opf_path,
                )
            )
        else:
            spine_toc_id = spine_el.attrib.get("toc")
            if spine_toc_id and spine_toc_id not in ncx_items:
                issues.append(
                    VerificationIssue(
                        severity="error",
                        code="INVALID_SPINE_TOC",
                        message=f"<spine toc='{spine_toc_id}'> does not reference a valid NCX manifest item.",
                        location=opf_path,
                    )
                )

            itemrefs = [
                el for el in spine_el if _local_name(el.tag) == "itemref"
            ]
            stats["spine_count"] = len(itemrefs)
            if not itemrefs:
                issues.append(
                    VerificationIssue(
                        severity="error",
                        code="EMPTY_SPINE",
                        message="OPF <spine> contains no <itemref> elements.",
                        location=opf_path,
                    )
                )
            for ref in itemrefs:
                idref = ref.attrib.get("idref", "").strip()
                if not idref or idref not in manifest_by_id:
                    issues.append(
                        VerificationIssue(
                            severity="error",
                            code="BROKEN_SPINE_REF",
                            message=f"Spine <itemref idref='{idref}'> does not match any manifest item.",
                            location=opf_path,
                        )
                    )
                else:
                    target_path = manifest_by_id[idref][0]
                    if target_path not in seen_zip_names:
                        issues.append(
                            VerificationIssue(
                                severity="error",
                                code="MISSING_SPINE_FILE",
                                message=f"Spine item '{idref}' targets missing archive file '{target_path}'.",
                                location=target_path,
                            )
                        )

        # Spine page-progression-direction (Bengali is left-to-right)
        spine_direction = spine_el.attrib.get("page-progression-direction", "").strip() if spine_el is not None else ""
        if spine_direction and spine_direction not in ("ltr", "rtl", "auto", "default"):
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="INVALID_PAGE_PROGRESSION_DIRECTION",
                    message=f"<spine page-progression-direction='{spine_direction}'> must be 'ltr', 'rtl', 'auto', or 'default'.",
                    location=opf_path,
                )
            )

        # Stylesheet presence: a text/css manifest item should exist
        has_css = any(
            media_type == "text/css"
            for resolved, media_type, _props in manifest_by_id.values()
        )
        if not has_css:
            issues.append(
                VerificationIssue(
                    severity="error",
                    code="MISSING_STYLESHEET",
                    message="EPUB package is missing a text/css stylesheet in the manifest.",
                    location=opf_path,
                )
            )

        # ARIA role checks on chapter content documents only.
        # Chapter documents carry <article epub:type="bodymatter chapter">;
        # cover/title/nav pages are exempt.
        chapter_items = []
        for resolved, media_type, _props in manifest_by_id.values():
            if media_type not in XHTML_MEDIA_TYPES:
                continue
            if resolved not in seen_zip_names:
                continue
            root = _parse_xml(zf.read(resolved), resolved, issues, code="INVALID_XHTML_ARIA_SCOPE")
            if root is None:
                continue
            # Only treat XHTML documents that contain an <article epub:type=...chapter>
            # as chapter documents. Cover/title/nav pages are exempt.
            for article in root.iter():
                if _local_name(article.tag) != "article":
                    continue
                epub_type = article.attrib.get(f"{{{EPUB_NS}}}type", "")
                if "chapter" in epub_type.split():
                    chapter_items.append(resolved)
                    break

        for xhtml_path in chapter_items:
            root = _parse_xml(zf.read(xhtml_path), xhtml_path, issues, code="INVALID_XHTML_ARIA")
            if root is None:
                continue
            has_doc_role = any(
                "document" in (el.attrib.get("role", "")).split()
                or "doc-chapter" in (el.attrib.get("role", "")).split()
                for el in root.iter()
            )
            if not has_doc_role:
                issues.append(
                    VerificationIssue(
                        severity="error",
                        code="MISSING_ARIA_ROLE",
                        message=f"Chapter document '{xhtml_path}' has no element with role='document' or role='doc-chapter'.",
                        location=xhtml_path,
                    )
                )

        # Guide checks (EPUB 2 / compatibility)
        guide_el = next(
            (el for el in opf_root if _local_name(el.tag) == "guide"), None
        )
        if guide_el is not None:
            for ref in guide_el:
                if _local_name(ref.tag) != "reference":
                    continue
                href = ref.attrib.get("href", "").strip()
                if href and not _is_external_uri(href):
                    target = _resolve_archive_path(opf_dir, href)
                    if not target or target not in seen_zip_names:
                        issues.append(
                            VerificationIssue(
                                severity="error",
                                code="BROKEN_GUIDE_REF",
                                message=f"<guide> reference '{href}' points to missing archive file '{target}'.",
                                location=opf_path,
                            )
                        )

    is_valid = not any(issue.severity == "error" for issue in issues)
    return VerificationResult(source=source, valid=is_valid, issues=issues, stats=stats)


def verify_epub_file(path: str | os.PathLike[str]) -> VerificationResult:
    """Read an EPUB file from disk and verify its integrity."""
    p = Path(path)
    if not p.exists():
        return VerificationResult(
            source=str(p),
            valid=False,
            issues=[
                VerificationIssue(
                    severity="error",
                    code="FILE_NOT_FOUND",
                    message=f"EPUB file does not exist: {p}",
                    location=str(p),
                )
            ],
        )
    if not p.is_file():
        return VerificationResult(
            source=str(p),
            valid=False,
            issues=[
                VerificationIssue(
                    severity="error",
                    code="NOT_A_FILE",
                    message=f"Path is not a file: {p}",
                    location=str(p),
                )
            ],
        )
    return verify_epub_bytes(p.read_bytes(), source=str(p))


def verify_epub_directory(
    directory: str | os.PathLike[str], recursive: bool = True
) -> List[VerificationResult]:
    """Verify all *.epub files in a directory."""
    root = Path(directory)
    if not root.exists():
        return []
    pattern = "**/*.epub" if recursive else "*.epub"
    epub_files = sorted(p for p in root.glob(pattern) if p.is_file())
    return [verify_epub_file(p) for p in epub_files]


def _main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify generated EPUB files for structural and XML corruption."
    )
    parser.add_argument(
        "target",
        nargs="?",
        default="output",
        help="Path to an .epub file or a directory containing .epub files (default: output)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat warnings as verification failures.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output results as JSON.",
    )
    args = parser.parse_args(argv)

    target = Path(args.target)
    if target.is_dir():
        results = verify_epub_directory(target, recursive=True)
    else:
        results = [verify_epub_file(target)]

    if not results:
        if args.as_json:
            print(json.dumps([], indent=2))
        else:
            print(f"No EPUB files found under: {target}")
        return 1

    failed = False
    for res in results:
        if not res.valid or (args.strict and res.warnings):
            failed = True

    if args.as_json:
        print(
            json.dumps(
                [r.to_dict() for r in results],
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        for res in results:
            print(res.summary())
            for issue in res.issues:
                loc = f" [{issue.location}]" if issue.location else ""
                print(
                    f"  - {issue.severity.upper()} ({issue.code}){loc}: {issue.message}"
                )

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_main())
