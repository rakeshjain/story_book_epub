# Coding Standards

## Builder ↔ verifier consistency

Any change to chapter markup, metadata, navigation, or ARIA roles in `epub_builder.py`
must be mirrored in `epub_verifier.py`'s chapter-detection and validation logic so that
every EPUB the builder produces passes the verifier with zero errors.

This is a cross-file consistency rule — no linter can enforce it. Reviewers must check
both files together when either one changes.

## Formatting

Lint with `ruff` (configured in `pyproject.toml`): `ruff check .`
Keep line length at 100; docstrings on all public functions.
