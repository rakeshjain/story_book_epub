import { useMemo } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSearch,
  Info,
  Square,
  Terminal,
  XCircle,
} from "lucide-react";
import { formatBytes, getDownloadUrl } from "../lib/api";
import type { JobSnapshot, LogLevel, VerificationSummary } from "../types/api";

interface ExecutionPanelProps {
  job: JobSnapshot | null;
  showDebug: boolean;
  onCancel: (jobId: string) => void;
  onInspectVerification: (summary: VerificationSummary, title: string) => void;
}

const STATUS_BADGE: Record<string, string> = {
  queued: "bg-stone-100 text-stone-700 dark:bg-stone-800 dark:text-stone-300",
  running: "bg-teal-100 text-teal-800 dark:bg-teal-950 dark:text-teal-300",
  completed: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300",
  failed: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300",
  cancelled: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300",
};

function LogIcon({ level }: { level: LogLevel }) {
  switch (level) {
    case "success":
      return <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />;
    case "warning":
      return <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />;
    case "error":
      return <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-600 dark:text-red-400" />;
    default:
      return <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]" />;
  }
}

export function ExecutionPanel({
  job,
  showDebug,
  onCancel,
  onInspectVerification,
}: ExecutionPanelProps) {
  const visibleLogs = useMemo(() => {
    if (!job) return [];
    return job.logs.filter((entry) => showDebug || entry.level !== "debug");
  }, [job, showDebug]);

  if (!job) {
    return (
      <section
        aria-labelledby="exec-heading"
        className="flex flex-col justify-center rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-6 text-center"
      >
        <Terminal className="mx-auto h-8 w-8 text-[var(--text-muted)]" />
        <h2 id="exec-heading" className="mt-3 text-sm font-semibold text-[var(--text-primary)]">
          2. Execution &amp; Live Progress
        </h2>
        <p className="mt-1 text-xs text-[var(--text-muted)]">
          Configure your source on the left and start a Single or Batch EPUB job to stream live chapter progress, verification reports, and downloads here.
        </p>
      </section>
    );
  }

  const pct = Math.round(job.progress * 100);
  const isActive = job.status === "queued" || job.status === "running";

  return (
    <section
      aria-labelledby="exec-heading"
      className="flex flex-col rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-4 sm:p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-default)] pb-3">
        <div className="flex items-center gap-2">
          <h2 id="exec-heading" className="text-sm font-semibold text-[var(--text-primary)]">
            2. Execution &amp; Live Log
          </h2>
          <span
            className={`rounded px-2 py-0.5 text-[11px] font-semibold uppercase ${
              STATUS_BADGE[job.status] ?? STATUS_BADGE.queued
            }`}
          >
            {job.status}
          </span>
        </div>

        {isActive && (
          <button
            type="button"
            onClick={() => onCancel(job.job_id)}
            className="inline-flex items-center gap-1 rounded border border-red-300 bg-red-50 px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-100 dark:border-red-900 dark:bg-red-950/50 dark:text-red-300"
          >
            <Square className="h-3 w-3 fill-current" />
            Cancel
          </button>
        )}
      </div>

      <div className="mt-3">
        <div className="mb-1.5 flex items-center justify-between text-xs">
          <span className="truncate font-medium text-[var(--text-secondary)]">
            {job.status_message || job.stage}
          </span>
          <span className="ml-2 shrink-0 font-mono text-[var(--text-muted)]">
            {job.total > 0 ? `${job.current}/${job.total} (${pct}%)` : `${pct}%`}
          </span>
        </div>
        <div
          role="progressbar"
          aria-valuenow={pct}
          aria-valuemin={0}
          aria-valuemax={100}
          className="h-2 w-full overflow-hidden rounded-full bg-[var(--bg-subtle)]"
        >
          <div
            className={`h-full transition-all duration-300 ${
              job.status === "failed"
                ? "bg-red-600"
                : job.status === "cancelled"
                  ? "bg-amber-500"
                  : "bg-[var(--accent-primary)]"
            }`}
            style={{ width: `${pct}%` }}
          />
        </div>
      </div>

      {job.error && (
        <div
          role="alert"
          className="mt-3 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-800 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-300"
        >
          {job.error}
        </div>
      )}

      <div className="mt-3 max-h-56 overflow-y-auto rounded-md border border-[var(--border-default)] bg-[var(--bg-subtle)]/50 p-2.5">
        {visibleLogs.length === 0 ? (
          <p className="text-xs text-[var(--text-muted)]">Waiting for job events…</p>
        ) : (
          <ul className="space-y-1.5 text-xs">
            {visibleLogs.map((entry) => (
              <li key={entry.id} className="flex items-start gap-2">
                <LogIcon level={entry.level} />
                <span className="min-w-0 flex-1 break-words text-[var(--text-primary)]">
                  {entry.message}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>

      {job.result && job.result.artifacts.length > 0 && (
        <div className="mt-4 space-y-2 border-t border-[var(--border-default)] pt-3">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            Generated Artifacts ({job.result.artifacts.length})
          </h3>
          <div className="space-y-2">
            {job.result.artifacts.map((artifact) => (
              <div
                key={artifact.relative_path}
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--border-default)] bg-[var(--bg-subtle)]/40 px-3 py-2"
              >
                <div className="min-w-0">
                  <div className="truncate text-sm font-medium text-[var(--text-primary)]">
                    {artifact.title}
                  </div>
                  <div className="truncate font-mono text-[11px] text-[var(--text-muted)]">
                    {artifact.relative_path} · {formatBytes(artifact.size_bytes)}
                    {artifact.reused_existing ? " · reused existing" : ""}
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  {artifact.verification && (
                    <button
                      type="button"
                      onClick={() =>
                        onInspectVerification(artifact.verification!, artifact.file_name)
                      }
                      className={`inline-flex items-center gap-1 rounded px-2 py-1 text-xs font-medium ${
                        artifact.verification.valid
                          ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                          : "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300"
                      }`}
                    >
                      <FileSearch className="h-3 w-3" />
                      {artifact.verification.valid ? "Valid" : "Invalid"}
                    </button>
                  )}
                  <a
                    href={getDownloadUrl(artifact.relative_path)}
                    download={artifact.file_name}
                    className="inline-flex items-center gap-1 rounded bg-[var(--accent-primary)] px-2.5 py-1 text-xs font-semibold text-white hover:bg-[var(--accent-primary-hover)]"
                  >
                    <Download className="h-3 w-3" />
                    Download
                  </a>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
