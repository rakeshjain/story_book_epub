# ADR-0002: System font stack for Bengali typography

## Status

Accepted

## Context

Bengali prose needs a Bengali-capable font stack. Two options: embed a web font in each EPUB, or rely on system fonts with fallbacks.

## Decision

Use a system font stack with fallbacks, embedded as `style.css` linked from each chapter:

`Noto Sans Bengali, "Hind Siliguri", "Lohit Bengali", "Mukti Narrow", sans-serif`

No web font is embedded in the EPUB.

## Consequences

### Positive

- Smaller EPUB files (no font binary inside the archive).
- No font licensing risk.
- Readers that already ship Bengali fonts render correctly.

### Negative

- Readers without any of the listed Bengali fonts fall back to `sans-serif`, which may not support Bengali glyphs.
- Less control over exact rendering than an embedded font.

## Alternatives considered

- **Embed a Bengali web font**: rejected — increases EPUB size and introduces font licensing obligations.
