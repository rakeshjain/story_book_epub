# story_book_epub

Pack Bengali articles and books from `ebanglalibrary.com` into verified EPUB 3 archives for offline reading.

## Key files

- `epub_builder.py` — EPUB 3 packaging, stylesheet, metadata, ARIA chapters
- `epub_verifier.py` — EPUB verification library and CLI (must stay consistent with `epub_builder.py`)
- `tests/test_scraper_and_builder.py` — builder tests
- `tests/test_epub_verifier.py` — verifier tests
- `docs/agents/` — agent skills configuration (issue tracker, triage labels, domain docs)
- `docs/adr/` — architecture decision records
- `GLOSSARY.md` — canonical domain terms

## Agent skills

### Issue tracker

Issues live in GitHub Issues via `gh`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default canonical labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context (root `GLOSSARY.md` + `docs/adr/`). See `docs/agents/domain.md`.
