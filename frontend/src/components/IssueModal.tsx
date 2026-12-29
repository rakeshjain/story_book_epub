import { useEffect, useRef } from "react";
import { AlertTriangle, CheckCircle2, X, XCircle } from "lucide-react";
import type { VerificationSummary } from "../types/api";

interface IssueModalProps {
  title: string;
  verification: VerificationSummary | null;
  onClose: () => void;
}

export function IssueModal({ title, verification, onClose }: IssueModalProps) {
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!verification) return;
    closeRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [verification, onClose]);

  if (!verification) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="issue-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
      onClick={onClose}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="max-h-[85vh] w-full max-w-2xl overflow-hidden rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] shadow-xl flex flex-col"
      >
        <div className="flex items-center justify-between gap-3 border-b border-[var(--border-default)] px-4 py-3">
          <div className="min-w-0">
            <h2 id="issue-modal-title" className="truncate font-serif text-sm font-semibold text-[var(--text-primary)]">
              Verification report · {title}
            </h2>
            <p className="mt-0.5 truncate text-xs text-[var(--text-muted)]">
              {verification.summary}
            </p>
          </div>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label="Close verification report"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-[var(--border-default)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="overflow-y-auto p-4 space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span
              className={`inline-flex items-center gap-1 rounded px-2 py-1 font-semibold ${
                verification.valid
                  ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                  : "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300"
              }`}
            >
              {verification.valid ? (
                <CheckCircle2 className="h-3.5 w-3.5" />
              ) : (
                <XCircle className="h-3.5 w-3.5" />
              )}
              {verification.valid ? "Valid" : "Invalid"}
            </span>
            <span className="rounded bg-[var(--bg-subtle)] px-2 py-1 font-mono text-[var(--text-secondary)]">
              {verification.error_count} error(s) · {verification.warning_count} warning(s)
            </span>
            {Object.entries(verification.stats).map(([key, val]) => (
              <span
                key={key}
                className="rounded bg-[var(--bg-subtle)] px-2 py-1 font-mono text-[var(--text-secondary)]"
              >
                {key}: {String(val)}
              </span>
            ))}
          </div>

          {verification.issues.length === 0 ? (
            <div className="rounded-md border border-[var(--border-default)] bg-[var(--bg-subtle)]/40 p-4 text-center text-xs text-[var(--text-secondary)]">
              No errors or warnings found in this EPUB archive.
            </div>
          ) : (
            <div className="divide-y divide-[var(--border-default)] rounded-md border border-[var(--border-default)]">
              {verification.issues.map((issue, i) => (
                <div key={`${issue.code}-${i}`} className="flex items-start gap-2.5 p-3 text-xs">
                  {issue.severity === "error" ? (
                    <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-600 dark:text-red-400" />
                  ) : (
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                  )}
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono font-semibold text-[var(--text-primary)]">
                        {issue.code}
                      </span>
                      {issue.location && (
                        <span className="rounded bg-[var(--bg-subtle)] px-1.5 py-0.5 font-mono text-[11px] text-[var(--text-muted)]">
                          {issue.location}
                        </span>
                      )}
                    </div>
                    <p className="text-[var(--text-secondary)]">{issue.message}</p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
