# ADR-0003: Dark mode off by default

## Status

Accepted

## Context

The EPUB stylesheet supports dark mode through CSS `prefers-color-scheme`. Reading apps may or may not honor this preference, and forcing a theme can clash with the reader's own settings.

## Decision

Dark mode is off by default. The stylesheet includes a `prefers-color-scheme: dark` media query so reader apps that support dark mode get automatic adaptation, but no dark theme is forced on generation.

## Consequences

### Positive

- Does not clash with reader-app themes.
- Zero cost when the reader app does not use dark mode.
- Automatic adaptation where the reader app supports it.

### Negative

- Users who want dark mode on a specific EPUB must rely on their reader app's own theme toggle.

## Alternatives considered

- **Dark mode on by default**: rejected — risks clashing with reader-app themes.
- **Per-book dark mode toggle in UI**: deferred — adds UI scope; can be added later.
