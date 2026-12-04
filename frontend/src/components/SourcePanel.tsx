import { useMemo, useState } from "react";
import { AlertCircle, Compass, Play, RotateCcw } from "lucide-react";
import { discoverBatch, discoverCrawl } from "../lib/api";
import type { AppSettings, DiscoveredItem, IndexType } from "../types/api";
import { DiscoveredTable } from "./DiscoveredTable";

interface SourcePanelProps {
  settings: AppSettings;
  isJobRunning: boolean;
  onStartSingle: (payload: {
    mode: "manual" | "crawl";
    urls: string[];
    selected_urls: string[] | null;
    start_url: string;
    max_depth: number;
    max_pages: number;
    include_pattern: string;
    exclude_pattern: string;
    throttle_min: number;
  }) => Promise<void>;
  onStartBatch: (payload: {
    index_type: IndexType;
    author_slug: string;
    index_url: string;
    selected_book_urls: string[] | null;
    max_index_pages: number;
    max_books: number;
    per_book_cap: number;
    throttle_min: number;
  }) => Promise<void>;
}

function buildDefaultIndexUrl(indexType: IndexType, authorSlug: string): string {
  if (indexType === "books") return "https://www.ebanglalibrary.com/books/";
  const trimmed = authorSlug.trim();
  return trimmed
    ? `https://www.ebanglalibrary.com/authors/${encodeURIComponent(trimmed)}/`
    : "https://www.ebanglalibrary.com/authors/";
}

export function SourcePanel({
  settings,
  isJobRunning,
  onStartSingle,
  onStartBatch,
}: SourcePanelProps) {
  const [urlsText, setUrlsText] = useState("");
  const [startUrl, setStartUrl] = useState("");
  const [maxDepth, setMaxDepth] = useState(1);
  const [maxPages, setMaxPages] = useState(100);
  const [includePattern, setIncludePattern] = useState("");
  const [excludePattern, setExcludePattern] = useState("");
  const [crawlThrottleMin, setCrawlThrottleMin] = useState(0.5);

  const [indexType, setIndexType] = useState<IndexType>("books");
  const [authorSlug, setAuthorSlug] = useState("");
  const [customIndexUrl, setCustomIndexUrl] = useState<string | null>(null);
  const [overrideLimits, setOverrideLimits] = useState(false);
  const [maxIndexPages, setMaxIndexPages] = useState(10);
  const [maxBooks, setMaxBooks] = useState(5);
  const [perBookCap, setPerBookCap] = useState(100);
  const [batchThrottleMin, setBatchThrottleMin] = useState(0.5);

  const [discovering, setDiscovering] = useState(false);
  const [discoveryNote, setDiscoveryNote] = useState<string | null>(null);
  const [discoveredItems, setDiscoveredItems] = useState<DiscoveredItem[]>([]);
  const [selectedUrls, setSelectedUrls] = useState<Set<string>>(new Set());
  const [formError, setFormError] = useState<string | null>(null);

  const autoIndexUrl = useMemo(
    () => buildDefaultIndexUrl(indexType, authorSlug),
    [indexType, authorSlug],
  );
  const effectiveIndexUrl = customIndexUrl ?? autoIndexUrl;

  const manualUrls = useMemo(
    () => urlsText.split(/\r?\n/).map((u) => u.trim()).filter(Boolean),
    [urlsText],
  );

  const effMaxIndexPages = overrideLimits ? maxIndexPages : 10;
  const effMaxBooks = overrideLimits ? maxBooks : 5;
  const effPerBookCap = overrideLimits ? perBookCap : 100;

  const toggleUrl = (url: string) => {
    setSelectedUrls((prev) => {
      const next = new Set(prev);
      if (next.has(url)) next.delete(url);
      else next.add(url);
      return next;
    });
  };

  const handlePreviewCrawl = async () => {
    setFormError(null);
    setDiscoveryNote(null);
    if (!startUrl.trim()) {
      setFormError("Please enter a start (TOC) URL.");
      return;
    }
    setDiscovering(true);
    try {
      const res = await discoverCrawl({
        start_url: startUrl.trim(),
        max_depth: maxDepth,
        max_pages: maxPages,
        include_pattern: includePattern,
        exclude_pattern: excludePattern,
        allow_outside: settings.allowOutside,
      });
      setDiscoveredItems(res.items);
      setSelectedUrls(new Set(res.items.map((item) => item.url)));
      setDiscoveryNote(res.note);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to discover links.");
    } finally {
      setDiscovering(false);
    }
  };

  const handlePreviewBatch = async () => {
    setFormError(null);
    setDiscoveryNote(null);
    if (!effectiveIndexUrl.trim()) {
      setFormError("Please enter a books or authors index URL.");
      return;
    }
    setDiscovering(true);
    try {
      const res = await discoverBatch({
        index_type: indexType,
        author_slug: authorSlug,
        index_url: effectiveIndexUrl.trim(),
        max_index_pages: effMaxIndexPages,
        max_books: effMaxBooks,
        resolve_titles: true,
      });
      setDiscoveredItems(res.items);
      setSelectedUrls(new Set(res.items.map((item) => item.url)));
      setDiscoveryNote(res.note);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to discover books.");
    } finally {
      setDiscovering(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);

    try {
      if (settings.mode === "manual") {
        if (manualUrls.length === 0) {
          setFormError("Please provide at least one URL.");
          return;
        }
        await onStartSingle({
          mode: "manual",
          urls: manualUrls,
          selected_urls: null,
          start_url: "",
          max_depth: 1,
          max_pages: 100,
          include_pattern: "",
          exclude_pattern: "",
          throttle_min: 0,
        });
      } else if (settings.mode === "crawl") {
        if (!startUrl.trim()) {
          setFormError("Please enter a start URL.");
          return;
        }
        const hasPreview = discoveredItems.some((i) => i.kind !== "book");
        if (hasPreview && selectedUrls.size === 0) {
          setFormError("Select at least one discovered link to pack.");
          return;
        }
        await onStartSingle({
          mode: "crawl",
          urls: [],
          selected_urls: hasPreview ? Array.from(selectedUrls) : null,
          start_url: startUrl.trim(),
          max_depth: maxDepth,
          max_pages: maxPages,
          include_pattern: includePattern,
          exclude_pattern: excludePattern,
          throttle_min: crawlThrottleMin,
        });
      } else {
        if (!effectiveIndexUrl.trim()) {
          setFormError("Please enter the books index URL.");
          return;
        }
        const hasBatchPreview = discoveredItems.some((i) => i.kind === "book");
        if (hasBatchPreview && selectedUrls.size === 0) {
          setFormError("Select at least one discovered book to generate.");
          return;
        }
        await onStartBatch({
          index_type: indexType,
          author_slug: authorSlug,
          index_url: effectiveIndexUrl.trim(),
          selected_book_urls: hasBatchPreview ? Array.from(selectedUrls) : null,
          max_index_pages: effMaxIndexPages,
          max_books: effMaxBooks,
          per_book_cap: effPerBookCap,
          throttle_min: batchThrottleMin,
        });
      }
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to start job.");
    }
  };

  const inputCls =
    "w-full rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 py-2 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-primary)] focus:outline-none";

  return (
    <section
      aria-labelledby="source-heading"
      className="rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-4 sm:p-5"
    >
      <div className="mb-4 flex items-center justify-between gap-2 border-b border-[var(--border-default)] pb-3">
        <div>
          <h2 id="source-heading" className="text-sm font-semibold text-[var(--text-primary)]">
            {settings.mode === "manual"
              ? "1. Manual Article URLs"
              : settings.mode === "crawl"
                ? "1. Crawl Table of Contents"
                : "1. Batch from Books / Authors Index"}
          </h2>
          <p className="mt-0.5 text-xs text-[var(--text-muted)]">
            {settings.mode === "manual"
              ? "Paste article links (one per line) to bundle into a single EPUB."
              : settings.mode === "crawl"
                ? "Discover chapter links from a TOC/book page, preview them, then pack."
                : "Discover books from an index and generate one verified EPUB per book."}
          </p>
        </div>
      </div>

      <form onSubmit={handleSubmit} className="space-y-4">
        {settings.mode === "manual" && (
          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <label htmlFor="manual-urls" className="text-xs font-medium text-[var(--text-secondary)]">
                Article URLs (one per line)
              </label>
              <span className="font-mono text-xs text-[var(--text-muted)]">
                {manualUrls.length} URL(s)
              </span>
            </div>
            <textarea
              id="manual-urls"
              rows={6}
              value={urlsText}
              onChange={(e) => setUrlsText(e.target.value)}
              placeholder={"https://www.ebanglalibrary.com/some-article\nhttps://www.ebanglalibrary.com/another-article"}
              className={`${inputCls} font-mono text-xs`}
            />
          </div>
        )}

        {settings.mode === "crawl" && (
          <div className="space-y-3">
            <div>
              <label htmlFor="crawl-start-url" className="mb-1 block text-xs font-medium text-[var(--text-secondary)]">
                Start (TOC) URL
              </label>
              <input
                id="crawl-start-url"
                type="url"
                value={startUrl}
                onChange={(e) => setStartUrl(e.target.value)}
                placeholder="https://www.ebanglalibrary.com/..."
                className={`${inputCls} font-mono text-xs`}
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label htmlFor="crawl-depth" className="mb-1 flex justify-between text-xs font-medium text-[var(--text-secondary)]">
                  <span>Crawl depth</span>
                  <span className="font-mono">{maxDepth}</span>
                </label>
                <input
                  id="crawl-depth"
                  type="range"
                  min={0}
                  max={3}
                  step={1}
                  value={maxDepth}
                  onChange={(e) => setMaxDepth(Number(e.target.value))}
                  className="w-full accent-[var(--accent-primary)]"
                />
              </div>
              <div>
                <label htmlFor="crawl-max-pages" className="mb-1 flex justify-between text-xs font-medium text-[var(--text-secondary)]">
                  <span>Max pages</span>
                  <span className="font-mono">{maxPages}</span>
                </label>
                <input
                  id="crawl-max-pages"
                  type="range"
                  min={5}
                  max={300}
                  step={5}
                  value={maxPages}
                  onChange={(e) => setMaxPages(Number(e.target.value))}
                  className="w-full accent-[var(--accent-primary)]"
                />
              </div>
              <div>
                <label htmlFor="crawl-delay" className="mb-1 block text-xs font-medium text-[var(--text-secondary)]">
                  Request delay (min)
                </label>
                <input
                  id="crawl-delay"
                  type="number"
                  min={0}
                  max={10}
                  step={0.1}
                  value={crawlThrottleMin}
                  onChange={(e) => setCrawlThrottleMin(Number(e.target.value))}
                  className={inputCls}
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="crawl-include" className="mb-1 block text-xs font-medium text-[var(--text-secondary)]">
                  Include pattern (regex)
                </label>
                <input
                  id="crawl-include"
                  type="text"
                  value={includePattern}
                  onChange={(e) => setIncludePattern(e.target.value)}
                  placeholder="Optional regex"
                  className={`${inputCls} font-mono text-xs`}
                />
              </div>
              <div>
                <label htmlFor="crawl-exclude" className="mb-1 block text-xs font-medium text-[var(--text-secondary)]">
                  Exclude pattern (regex)
                </label>
                <input
                  id="crawl-exclude"
                  type="text"
                  value={excludePattern}
                  onChange={(e) => setExcludePattern(e.target.value)}
                  placeholder="Optional regex"
                  className={`${inputCls} font-mono text-xs`}
                />
              </div>
            </div>
          </div>
        )}

        {settings.mode === "batch" && (
          <div className="space-y-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="batch-index-type" className="mb-1 block text-xs font-medium text-[var(--text-secondary)]">
                  Index type
                </label>
                <select
                  id="batch-index-type"
                  value={indexType}
                  onChange={(e) => setIndexType(e.target.value as IndexType)}
                  className={inputCls}
                >
                  <option value="books">Books index</option>
                  <option value="authors">Authors index</option>
                </select>
              </div>

              {indexType === "authors" ? (
                <div>
                  <label htmlFor="batch-author-slug" className="mb-1 block text-xs font-medium text-[var(--text-secondary)]">
                    Author slug (optional)
                  </label>
                  <input
                    id="batch-author-slug"
                    type="text"
                    value={authorSlug}
                    onChange={(e) => setAuthorSlug(e.target.value)}
                    placeholder="e.g., rabindranath-tagore"
                    className={`${inputCls} font-mono text-xs`}
                  />
                </div>
              ) : (
                <div>
                  <label htmlFor="batch-delay" className="mb-1 block text-xs font-medium text-[var(--text-secondary)]">
                    Request delay (min)
                  </label>
                  <input
                    id="batch-delay"
                    type="number"
                    min={0}
                    max={10}
                    step={0.1}
                    value={batchThrottleMin}
                    onChange={(e) => setBatchThrottleMin(Number(e.target.value))}
                    className={inputCls}
                  />
                </div>
              )}
            </div>

            {indexType === "authors" && (
              <div>
                <label htmlFor="batch-delay-auth" className="mb-1 block text-xs font-medium text-[var(--text-secondary)]">
                  Request delay (min)
                </label>
                <input
                  id="batch-delay-auth"
                  type="number"
                  min={0}
                  max={10}
                  step={0.1}
                  value={batchThrottleMin}
                  onChange={(e) => setBatchThrottleMin(Number(e.target.value))}
                  className={inputCls}
                />
              </div>
            )}

            <div>
              <div className="mb-1 flex items-center justify-between">
                <label htmlFor="batch-index-url" className="text-xs font-medium text-[var(--text-secondary)]">
                  Index URL (Books/Authors)
                </label>
                {customIndexUrl !== null && (
                  <button
                    type="button"
                    onClick={() => setCustomIndexUrl(null)}
                    className="inline-flex items-center gap-1 text-xs text-[var(--accent-primary)] hover:underline"
                  >
                    <RotateCcw className="h-3 w-3" />
                    Reset to auto URL
                  </button>
                )}
              </div>
              <input
                id="batch-index-url"
                type="url"
                value={effectiveIndexUrl}
                onChange={(e) => setCustomIndexUrl(e.target.value)}
                className={`${inputCls} font-mono text-xs`}
              />
            </div>

            <div className="rounded-md border border-[var(--border-default)] bg-[var(--bg-subtle)]/50 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-[var(--text-primary)]">
                  <input
                    type="checkbox"
                    checked={overrideLimits}
                    onChange={(e) => setOverrideLimits(e.target.checked)}
                    className="h-4 w-4 rounded border-[var(--border-strong)] accent-[var(--accent-primary)]"
                  />
                  Override default limits
                </label>
                <span className="font-mono text-[11px] text-[var(--text-muted)]">
                  {effMaxIndexPages} index pages · {effMaxBooks} books · {effPerBookCap} ch/book
                </span>
              </div>

              {overrideLimits && (
                <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div>
                    <label htmlFor="limit-index-pages" className="mb-1 block text-xs text-[var(--text-secondary)]">
                      Max index pages
                    </label>
                    <input
                      id="limit-index-pages"
                      type="number"
                      min={1}
                      max={50}
                      value={maxIndexPages}
                      onChange={(e) => setMaxIndexPages(Number(e.target.value))}
                      className={inputCls}
                    />
                  </div>
                  <div>
                    <label htmlFor="limit-books" className="mb-1 block text-xs text-[var(--text-secondary)]">
                      Max books
                    </label>
                    <input
                      id="limit-books"
                      type="number"
                      min={1}
                      max={1000}
                      value={maxBooks}
                      onChange={(e) => setMaxBooks(Number(e.target.value))}
                      className={inputCls}
                    />
                  </div>
                  <div>
                    <label htmlFor="limit-chapters" className="mb-1 block text-xs text-[var(--text-secondary)]">
                      Max chapters / book
                    </label>
                    <input
                      id="limit-chapters"
                      type="number"
                      min={1}
                      max={500}
                      value={perBookCap}
                      onChange={(e) => setPerBookCap(Number(e.target.value))}
                      className={inputCls}
                    />
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {formError && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-800 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-300"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{formError}</span>
          </div>
        )}

        {discoveryNote && !formError && (
          <div
            role="status"
            className="rounded-md border border-[var(--border-default)] bg-[var(--accent-soft)] px-3 py-2 text-xs text-[var(--text-primary)]"
          >
            {discoveryNote}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2 pt-1">
          {settings.mode !== "manual" && (
            <button
              type="button"
              disabled={discovering || isJobRunning}
              onClick={settings.mode === "crawl" ? handlePreviewCrawl : handlePreviewBatch}
              className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3.5 py-2 text-xs font-medium text-[var(--text-primary)] hover:border-[var(--border-strong)] disabled:opacity-50"
            >
              <Compass className="h-3.5 w-3.5" />
              {discovering
                ? "Discovering…"
                : settings.mode === "crawl"
                  ? "Preview Links"
                  : "Preview Books"}
            </button>
          )}

          <button
            type="submit"
            disabled={isJobRunning || discovering}
            className="inline-flex items-center gap-1.5 rounded-md bg-[var(--accent-primary)] px-4 py-2 text-xs font-semibold text-white hover:bg-[var(--accent-primary-hover)] disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {isJobRunning
              ? "Job Running…"
              : settings.mode === "batch"
                ? "Batch Generate EPUBs"
                : "Pack EPUB"}
          </button>
        </div>
      </form>

      {settings.mode !== "manual" && (
        <DiscoveredTable
          items={discoveredItems}
          selectedUrls={selectedUrls}
          onToggleUrl={toggleUrl}
          onSelectAll={() => setSelectedUrls(new Set(discoveredItems.map((i) => i.url)))}
          onClearAll={() => setSelectedUrls(new Set())}
        />
      )}
    </section>
  );
}
