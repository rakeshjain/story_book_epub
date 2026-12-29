import { Activity, BookMarked, Database, ShieldCheck } from "lucide-react";
import type { JobSnapshot, MetricsResponse } from "../types/api";

interface MetricsBarProps {
  metrics: MetricsResponse | null;
  activeJob: JobSnapshot | null;
}

export function MetricsBar({ metrics, activeJob }: MetricsBarProps) {
  const job = activeJob ?? metrics?.latest_job ?? null;
  const pct = job ? Math.round(job.progress * 100) : 0;

  const jobLabel = job
    ? job.status === "running"
      ? `${pct}% · ${job.stage}`
      : `${job.status.toUpperCase()}`
    : "Idle";

  const jobSubtext = job
    ? job.status_message || `${job.current}/${job.total}`
    : "Ready to pack or crawl";

  const validCount = metrics?.valid_count ?? 0;
  const totalCount = metrics?.library_count ?? 0;
  const invalidCount = metrics?.invalid_count ?? 0;

  const cards = [
    {
      label: "Library EPUBs",
      value: metrics ? String(totalCount) : "—",
      subtext: metrics ? "Saved in output/" : "Loading…",
      icon: BookMarked,
    },
    {
      label: "Verified valid",
      value: metrics ? `${validCount} / ${totalCount}` : "—",
      subtext:
        invalidCount > 0
          ? `${invalidCount} invalid archive(s)`
          : totalCount > 0
            ? "All archives passed"
            : "No archives yet",
      icon: ShieldCheck,
      tone: invalidCount > 0 ? "warning" : "normal",
    },
    {
      label: "Active job",
      value: jobLabel,
      subtext: jobSubtext,
      icon: Activity,
    },
    {
      label: "HTML cache",
      value: metrics ? `${metrics.cache.entries} pages` : "—",
      subtext: metrics
        ? `${metrics.cache.hits} hits · ${metrics.cache.misses} misses`
        : "TTL 3600s",
      icon: Database,
    },
  ];

  return (
    <section aria-label="Workspace metrics" className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {cards.map((card) => {
        const Icon = card.icon;
        return (
          <div
            key={card.label}
            className="rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-4"
          >
            <div className="flex items-start justify-between">
              <div className="min-w-0">
                <p className="text-xs font-medium text-[var(--text-muted)]">{card.label}</p>
                <p className="mt-1 truncate text-lg font-semibold tracking-tight text-[var(--text-primary)]">
                  {card.value}
                </p>
                <p
                  className={`mt-0.5 truncate text-xs ${
                    card.tone === "warning"
                      ? "text-amber-700 dark:text-amber-400"
                      : "text-[var(--text-secondary)]"
                  }`}
                >
                  {card.subtext}
                </p>
              </div>
              <span className="ml-3 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-[var(--bg-subtle)] text-[var(--text-secondary)]">
                <Icon className="h-4 w-4" />
              </span>
            </div>
          </div>
        );
      })}
    </section>
  );
}
