import { useCallback, useEffect, useRef, useState } from "react";
import { ExecutionPanel } from "./components/ExecutionPanel";
import { Header } from "./components/Header";
import { IssueModal } from "./components/IssueModal";
import { LibraryPanel } from "./components/LibraryPanel";
import { MetricsBar } from "./components/MetricsBar";
import { Sidebar } from "./components/Sidebar";
import { SourcePanel } from "./components/SourcePanel";
import {
  cancelJob,
  clearHtmlCache,
  fetchLibrary,
  fetchMetrics,
  startBatchJob,
  startSingleJob,
  subscribeJobEvents,
  verifyAllLibrary,
} from "./lib/api";
import type {
  AppSettings,
  IndexType,
  JobSnapshot,
  LibraryItem,
  MetricsResponse,
  VerificationSummary,
} from "./types/api";

const DEFAULT_SETTINGS: AppSettings = {
  mode: "manual",
  allowOutside: false,
  debugLogs: false,
  media: {
    extract_covers: true,
    embed_images: true,
  },
  verification: {
    verify_output: true,
    block_invalid_output: true,
    overwrite_existing: false,
  },
};

export function App() {
  const [sidebarOpen, setSidebarOpen] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth >= 1024 : true,
  );
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    if (typeof window === "undefined") return "light";
    const saved = window.localStorage.getItem("ebangla_theme");
    if (saved === "light" || saved === "dark") return saved;
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  });

  const [settings, setSettings] = useState<AppSettings>(DEFAULT_SETTINGS);
  const [metrics, setMetrics] = useState<MetricsResponse | null>(null);
  const [libraryItems, setLibraryItems] = useState<LibraryItem[]>([]);
  const [libraryLoading, setLibraryLoading] = useState(true);
  const [clearingCache, setClearingCache] = useState(false);
  const [activeJob, setActiveJob] = useState<JobSnapshot | null>(null);
  const [globalError, setGlobalError] = useState<string | null>(null);
  const [inspectedReport, setInspectedReport] = useState<{
    title: string;
    summary: VerificationSummary;
  } | null>(null);

  const unsubscribeRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    window.localStorage.setItem("ebangla_theme", theme);
  }, [theme]);

  const refreshAll = useCallback(async (verify = false) => {
    setLibraryLoading(true);
    try {
      const [m, lib] = await Promise.all([
        fetchMetrics(),
        verify ? verifyAllLibrary() : fetchLibrary(),
      ]);
      setMetrics(m);
      setLibraryItems(lib.items);
      setGlobalError(null);
      return m;
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : "Failed to load workspace data.");
      return null;
    } finally {
      setLibraryLoading(false);
    }
  }, []);

  const attachJobStream = useCallback(
    (jobId: string) => {
      unsubscribeRef.current?.();
      unsubscribeRef.current = subscribeJobEvents(
        jobId,
        (snapshot) => {
          setActiveJob(snapshot);
          if (
            snapshot.status === "completed" ||
            snapshot.status === "failed" ||
            snapshot.status === "cancelled"
          ) {
            void refreshAll(false);
          }
        },
        () => {
          void fetchMetrics().then((m) => setMetrics(m)).catch(() => undefined);
        },
      );
    },
    [refreshAll],
  );

  useEffect(() => {
    void refreshAll(false).then((m) => {
      if (m?.latest_job) {
        setActiveJob(m.latest_job);
        if (m.latest_job.status === "running" || m.latest_job.status === "queued") {
          attachJobStream(m.latest_job.job_id);
        }
      }
    });
    return () => {
      unsubscribeRef.current?.();
    };
  }, [attachJobStream, refreshAll]);

  const handleClearCache = async () => {
    setClearingCache(true);
    try {
      await clearHtmlCache();
      await refreshAll(false);
    } finally {
      setClearingCache(false);
    }
  };

  const handleStartSingle = async (payload: {
    mode: "manual" | "crawl";
    urls: string[];
    selected_urls: string[] | null;
    start_url: string;
    max_depth: number;
    max_pages: number;
    include_pattern: string;
    exclude_pattern: string;
    throttle_min: number;
  }) => {
    const snapshot = await startSingleJob({
      ...payload,
      allow_outside: settings.allowOutside,
      debug: settings.debugLogs,
      media: settings.media,
      verification: settings.verification,
    });
    setActiveJob(snapshot);
    attachJobStream(snapshot.job_id);
  };

  const handleStartBatch = async (payload: {
    index_type: IndexType;
    author_slug: string;
    index_url: string;
    selected_book_urls: string[] | null;
    max_index_pages: number;
    max_books: number;
    per_book_cap: number;
    throttle_min: number;
  }) => {
    const snapshot = await startBatchJob({
      ...payload,
      debug: settings.debugLogs,
      media: settings.media,
      verification: settings.verification,
    });
    setActiveJob(snapshot);
    attachJobStream(snapshot.job_id);
  };

  const handleCancelJob = async (jobId: string) => {
    try {
      const snapshot = await cancelJob(jobId);
      setActiveJob(snapshot);
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : "Failed to cancel job.");
    }
  };

  const isJobRunning =
    activeJob?.status === "running" || activeJob?.status === "queued";

  return (
    <div className="min-h-screen flex flex-col bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <Header
        sidebarOpen={sidebarOpen}
        onToggleSidebar={() => setSidebarOpen((open) => !open)}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
        outputDir={metrics?.output_dir ?? ""}
        cacheEntries={metrics?.cache.entries ?? 0}
        onClearCache={() => void handleClearCache()}
        clearingCache={clearingCache}
      />

      <div className="flex flex-1 min-h-0">
        <Sidebar
          open={sidebarOpen}
          onCloseMobile={() => {
            if (window.innerWidth < 1024) setSidebarOpen(false);
          }}
          settings={settings}
          onChange={setSettings}
          onVerifyDirectory={() => void refreshAll(true)}
          verifyingLibrary={libraryLoading}
        />

        <main className="flex-1 min-w-0 p-4 lg:p-6 space-y-5">
          {globalError && (
            <div
              role="alert"
              className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-800 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-300"
            >
              {globalError}
            </div>
          )}

          <MetricsBar metrics={metrics} activeJob={activeJob} />

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
            <div className="xl:col-span-7">
              <SourcePanel
                settings={settings}
                isJobRunning={isJobRunning}
                onStartSingle={handleStartSingle}
                onStartBatch={handleStartBatch}
              />
            </div>
            <div className="xl:col-span-5">
              <ExecutionPanel
                job={activeJob}
                showDebug={settings.debugLogs}
                onCancel={(id) => void handleCancelJob(id)}
                onInspectVerification={(summary, title) =>
                  setInspectedReport({ summary, title })
                }
              />
            </div>
          </div>

          <LibraryPanel
            items={libraryItems}
            loading={libraryLoading}
            onRefreshVerify={() => void refreshAll(true)}
            onInspect={(summary, title) => setInspectedReport({ summary, title })}
          />
        </main>
      </div>

      <IssueModal
        title={inspectedReport?.title ?? ""}
        verification={inspectedReport?.summary ?? null}
        onClose={() => setInspectedReport(null)}
      />
    </div>
  );
}

export default App;
