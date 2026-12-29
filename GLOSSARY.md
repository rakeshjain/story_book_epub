# Glossary

Canonical terms for the story_book_epub project. Use these terms in issue titles, refactor proposals, hypotheses, and test names. Do not drift to synonyms.

## book

A logical work on ebanglalibrary.com, identified by an author and title. A book may contain one or more chapters. In batch generation, one EPUB is produced per book.

## chapter

A single addressable unit of content within a book, scraped from a URL on ebanglalibrary.com. A chapter becomes one XHTML document inside the generated EPUB.

## article

Synonym for chapter when the content is a standalone article rather than a book chapter. Use "chapter" as the canonical term; "article" appears only in legacy UI copy.

## author

The person or entity credited as the writer of a book. Resolved from ebanglalibrary.com's books/authors index pages. When no author is resolved, output is written to `output/<title>.epub` without an author folder.

## index

A listing page on ebanglalibrary.com (books index or authors index) used to discover targets for batch generation.

## crawl job

A discovery run started from a TOC/start URL with depth and page caps plus include/exclude regex filters, producing a previewable list of chapter URLs before packing.

## batch job

A generation run over the books or authors index that produces one EPUB per discovered book.

## EPUB package

The `.epub` archive: a ZIP container holding XHTML chapter documents, a `style.css` stylesheet, a navigation document, an OPF package document, and embedded assets (cover, chapter images).

## rendition metadata

EPUB 3 package-level metadata in the OPF that controls reading-app behavior: `rendition:layout`, `rendition:spread`, `rendition:orientation`, and `rendition:viewport`.

## cover

The representative image for a book, extracted from the source page (logos, icons, and non-content assets filtered out) and embedded in the EPUB with landmark navigation.

## page-list

A landmark in the EPUB navigation document pointing to a back-cover-style page. Page numbers are not emitted because EPUB is reflowable and page numbers are reader-dependent.

## landmark navigation

Entries in the EPUB navigation document (`cover`, `body`, `page-list`) that let reading apps jump directly to significant parts of the book.

## verification

The structural, OPF, navigation, XHTML, and asset-integrity checks performed by `epub_verifier.py` on generated and existing EPUBs. Acceptance criterion: zero errors.

## sanitization

The stripping of active tags (`script`, `style`, `iframe`, `object`, `embed`, `svg`), inline `on*` handlers, `srcdoc`, and unsafe URI schemes (`javascript:`, `vbscript:`, `data:`) from scraped chapter HTML before embedding.
