# ADR-0001: Metadata fallback strategy

## Status

Accepted

## Context

Generated EPUBs require EPUB 3–recommended metadata (`dc:date`, `dc:identifier`, `dc:publisher`, `dc:rights`). ebanglalibrary.com does not consistently expose these per book, so a fallback source is required.

## Decision

Metadata is scraped per-book where available; when the scrape fails or a field is absent, hardcoded defaults are used:
- `dc:publisher`: `eBanglaLibrary`
- `dc:rights`: `Use only for copyright-free content. Respect the site's terms and applicable laws.`
- `dc:identifier`: URI-based UUID per generated book (`urn:uuid:<uuid>`)
- `dc:date`: publication date from the source, or a default

A warning is logged at job level when a fallback is used; EPUB generation is not blocked.

## Consequences

### Positive

- Every generated EPUB carries complete, spec-compliant metadata.
- Generation never stalls waiting on the source site.

### Negative

- Fallback metadata may be generic rather than book-specific.
- The user cannot easily tell which fields came from defaults without checking job logs.

## Alternatives considered

- **Require metadata before generating**: rejected — would block EPUBs for books the site underspecifies.
- **UI-configurable fallback values**: rejected for Phase 1 — adds UI scope; can be added later if users need it.
