import { useMemo, useState } from "react";
import {
  CheckCircle2,
  Download,
  FileSearch,
  FolderOpen,
  RefreshCw,
  Search,
  XCircle,
} from "lucide-react";
import { formatBytes, formatTimestamp, getDownloadUrl } from "../lib/api";
import type { LibraryItem, VerificationSummary } from "../types/api";

interface LibraryPanelProps {
  items: LibraryItem[];
  loading: boolean;
  onRefreshVerify: () => void;
  onInspect: (summary: VerificationSummary, title: string) => void;
}

type FilterTab = "all" | "valid" | "invalid";

export function LibraryPanel({
  items,
  loading,
  onRefreshVerify,
  onInspect,
}: LibraryPanelProps) {
  const [filter, setFilter] = useState<FilterTab>("all");
  const [query, setQuery] = useState("");

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return items.filter((item) => {
      if (filter === "valid" && !item.verification.valid) return false;
      if (filter === "invalid" && item.verification.valid) return false;
      if (!q) return true;
      return (
        item.file_name.toLowerCase().includes(q) ||
        (item.author_dir ?? "").toLowerCase().includes(q)
      );
    });
  }, [items, filter, query]);

  return (
    <section
      aria-labelledby="library-heading"
      className="rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-4 sm:p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-default)] pb-3">
        <div>
          <h2 id="library-heading" className="text-sm font-semibold text-[var(--text-primary)]">
            3. Output Library &amp; Verification Inspector
          </h2>
          <p className="mt-0.5 text-xs text-[var(--text-muted)]">
            Browse generated EPUBs in <code className="font-mono">output/</code>, inspect validation findings, or download archives.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-muted)]" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search books or authors…"
              aria-label="Search output library"
              className="h-8 w-44 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-primary)] focus:outline-none sm:w-56"
            />
          </div>

          <div
            role="tablist"
            aria-label="Filter library by verification status"
            className="inline-flex rounded-md border border-[var(--border-default)] bg-[var(--bg-subtle)] p-0.5 text-xs"
          >
            {(["all", "valid", "invalid"] as FilterTab[]).map((tab) => (
              <button
                key={tab}
                type="button"
                role="tab"
                aria-selected={filter === tab}
                onClick={() => setFilter(tab)}
                className={`rounded px-2.5 py-1 font-medium capitalize transition-colors ${
                  filter === tab
                    ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs"
                    : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                }`}
              >
                {tab}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={onRefreshVerify}
            disabled={loading}
            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 text-xs font-medium text-[var(--text-primary)] hover:border-[var(--border-strong)] disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Verify All
          </button>
        </div>
      </div>

      {loading && items.length === 0 ? (
        <div className="mt-4 space-y-2" aria-busy="true" aria-label="Loading library">
          {Array.from({ length: 3 }).map((_, idx) => (
            <div key={idx} className="h-12 animate-pulse rounded-md bg-[var(--bg-subtle)]" />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <div className="py-10 text-center">
          <FolderOpen className="mx-auto h-8 w-8 text-[var(--text-muted)]" />
          <p className="mt-2 text-xs font-medium text-[var(--text-secondary)]">
            {items.length === 0
              ? "No EPUB files found in output/."
              : "No EPUB files match the current filter."}
          </p>
        </div>
      ) : (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[var(--border-default)] text-[var(--text-muted)]">
                <th className="py-2 pr-3 font-medium">Book / File</th>
                <th className="hidden py-2 px-3 font-medium sm:table-cell">Author Folder</th>
                <th className="hidden py-2 px-3 font-medium md:table-cell">Size</th>
                <th className="hidden py-2 px-3 font-medium lg:table-cell">Modified</th>
                <th className="py-2 px-3 font-medium">Verification</th>
                <th className="py-2 pl-3 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-default)]">
              {filtered.map((item) => (
                <tr key={item.relative_path} className="hover:bg-[var(--bg-subtle)]/40">
                  <td className="py-2.5 pr-3">
                    <div className="font-medium text-[var(--text-primary)]">{item.file_name}</div>
                    <div className="font-mono text-[11px] text-[var(--text-muted)] sm:hidden">
                      {item.author_dir ?? "root"} · {formatBytes(item.size_bytes)}
                    </div>
                  </td>
                  <td className="hidden py-2.5 px-3 text-[var(--text-secondary)] sm:table-cell">
                    {item.author_dir ?? "—"}
                  </td>
                  <td className="hidden py-2.5 px-3 font-mono text-[var(--text-secondary)] md:table-cell">
                    {formatBytes(item.size_bytes)}
                  </td>
                  <td className="hidden py-2.5 px-3 text-[var(--text-muted)] lg:table-cell">
                    {formatTimestamp(item.modified_at)}
                  </td>
                  <td className="py-2.5 px-3">
                    <span
                      className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-semibold ${
                        item.verification.valid
                          ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                          : "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300"
                      }`}
                    >
                      {item.verification.valid ? (
                        <CheckCircle2 className="h-3 w-3" />
                      ) : (
                        <XCircle className="h-3 w-3" />
                      )}
                      {item.verification.valid ? "VALID" : "INVALID"}
                      {item.verification.warning_count > 0 && (
                        <span className="ml-0.5 text-[10px] opacity-80">
                          ({item.verification.warning_count}w)
                        </span>
                      )}
                    </span>
                  </td>
                  <td className="py-2.5 pl-3 text-right">
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => onInspect(item.verification, item.file_name)}
                        className="inline-flex items-center gap-1 rounded border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 py-1 font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                      >
                        <FileSearch className="h-3 w-3" />
                        <span className="hidden sm:inline">Inspect</span>
                      </button>
                      <a
                        href={getDownloadUrl(item.relative_path)}
                        download={item.file_name}
                        className="inline-flex items-center gap-1 rounded bg-[var(--accent-primary)] px-2.5 py-1 font-semibold text-white hover:bg-[var(--accent-primary-hover)]"
                      >
                        <Download className="h-3 w-3" />
                        <span className="hidden sm:inline">Download</span>
                      </a>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
