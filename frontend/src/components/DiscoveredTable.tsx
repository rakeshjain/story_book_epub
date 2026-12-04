import { useMemo, useState } from "react";
import { ExternalLink, Search } from "lucide-react";
import type { DiscoveredItem } from "../types/api";

interface DiscoveredTableProps {
  items: DiscoveredItem[];
  selectedUrls: Set<string>;
  onToggleUrl: (url: string) => void;
  onSelectAll: () => void;
  onClearAll: () => void;
}

function getSafeExternalUrl(rawUrl: string): string | null {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.toString();
    }
  } catch {
    // ignore malformed URL
  }
  return null;
}

export function DiscoveredTable({
  items,
  selectedUrls,
  onToggleUrl,
  onSelectAll,
  onClearAll,
}: DiscoveredTableProps) {
  const [query, setQuery] = useState("");

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (item) =>
        item.title.toLowerCase().includes(q) || item.url.toLowerCase().includes(q),
    );
  }, [items, query]);

  if (items.length === 0) return null;

  return (
    <div className="mt-4 rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)]/40">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-default)] px-3 py-2">
        <div className="text-xs font-medium text-[var(--text-secondary)]">
          Discovered ({selectedUrls.size}/{items.length} selected)
        </div>
        <div className="flex items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-muted)]" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter items…"
              aria-label="Filter discovered items"
              className="h-7 w-40 rounded border border-[var(--border-default)] bg-[var(--bg-surface)] pl-7 pr-2 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-primary)] focus:outline-none"
            />
          </div>
          <button
            type="button"
            onClick={onSelectAll}
            className="rounded border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 py-1 text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          >
            All
          </button>
          <button
            type="button"
            onClick={onClearAll}
            className="rounded border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 py-1 text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          >
            None
          </button>
        </div>
      </div>

      <div className="max-h-60 overflow-y-auto divide-y divide-[var(--border-default)]">
        {filtered.map((item, idx) => {
          const checked = selectedUrls.has(item.url);
          return (
            <label
              key={item.url}
              className="flex cursor-pointer items-center gap-3 px-3 py-2 text-xs hover:bg-[var(--bg-subtle)]"
            >
              <input
                type="checkbox"
                checked={checked}
                onChange={() => onToggleUrl(item.url)}
                className="h-3.5 w-3.5 shrink-0 rounded border-[var(--border-strong)] accent-[var(--accent-primary)]"
              />
              <span className="w-6 shrink-0 font-mono text-[var(--text-muted)]">
                {idx + 1}.
              </span>
              <div className="min-w-0 flex-1">
                <div className="truncate font-medium text-[var(--text-primary)]">
                  {item.title}
                </div>
                <div className="truncate font-mono text-[11px] text-[var(--text-muted)]">
                  {item.url}
                </div>
              </div>
              <span className="shrink-0 rounded bg-[var(--bg-subtle)] px-1.5 py-0.5 text-[10px] font-medium uppercase text-[var(--text-secondary)]">
                {item.kind}
              </span>
              {(() => {
                const safeHref = getSafeExternalUrl(item.url);
                if (!safeHref) return null;
                return (
                  <a
                    href={safeHref}
                    target="_blank"
                    rel="noopener noreferrer"
                    onClick={(e) => e.stopPropagation()}
                    aria-label={`Open ${item.title}`}
                    className="shrink-0 text-[var(--text-muted)] hover:text-[var(--accent-primary)]"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                );
              })()}
            </label>
          );
        })}
        {filtered.length === 0 && (
          <div className="px-3 py-4 text-center text-xs text-[var(--text-muted)]">
            No discovered items match &ldquo;{query}&rdquo;.
          </div>
        )}
      </div>
    </div>
  );
}
