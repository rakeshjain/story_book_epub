import { BookCopy, CheckSquare, FileText, Globe, Layers, ShieldCheck, X } from "lucide-react";
import type { AppSettings, WorkflowMode } from "../types/api";

interface SidebarProps {
  open: boolean;
  onCloseMobile: () => void;
  settings: AppSettings;
  onChange: (next: AppSettings) => void;
  onVerifyDirectory: () => void;
  verifyingLibrary: boolean;
}

const MODE_OPTIONS: Array<{
  id: WorkflowMode;
  label: string;
  description: string;
  icon: typeof FileText;
}> = [
  {
    id: "manual",
    label: "Manual URLs",
    description: "Paste one or more article links",
    icon: FileText,
  },
  {
    id: "crawl",
    label: "Crawl from URL",
    description: "Discover chapters from a TOC page",
    icon: Globe,
  },
  {
    id: "batch",
    label: "Batch from Index",
    description: "Build one EPUB per book from index",
    icon: Layers,
  },
];

function ToggleRow({
  id,
  label,
  checked,
  disabled = false,
  onChange,
}: {
  id: string;
  label: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label
      htmlFor={id}
      className={`flex items-start gap-2.5 rounded-lg px-3 py-1.5 text-sm transition-colors ${
        disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer hover:bg-[var(--bg-subtle)]"
      }`}
    >
      <input
        id={id}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 h-4 w-4 rounded border-[var(--border-strong)] accent-[var(--accent-primary)]"
      />
      <span className="leading-snug text-[var(--text-primary)]">{label}</span>
    </label>
  );
}

export function Sidebar({
  open,
  onCloseMobile,
  settings,
  onChange,
  onVerifyDirectory,
  verifyingLibrary,
}: SidebarProps) {
  const content = (
    <div className="flex h-full flex-col gap-5 overflow-y-auto p-4">
      <div className="flex items-center justify-between lg:hidden">
        <span className="font-serif text-xs font-semibold tracking-tight text-[var(--text-muted)]">
          Settings
        </span>
        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="Close settings drawer"
          className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-[var(--border-default)] text-[var(--text-secondary)]"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <section aria-labelledby="mode-heading" className="rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-4">
        <h2
          id="mode-heading"
          className="mb-3 font-serif text-sm font-semibold text-[var(--text-primary)]"
        >
          Workflow mode
        </h2>
        <div className="space-y-1.5" role="radiogroup" aria-label="Workflow mode">
          {MODE_OPTIONS.map((option) => {
            const Icon = option.icon;
            const active = settings.mode === option.id;
            return (
              <button
                key={option.id}
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => {
                  onChange({ ...settings, mode: option.id });
                  onCloseMobile();
                }}
                className={`flex w-full items-start gap-2.5 rounded-lg border px-3 py-2.5 text-left transition-colors ${
                  active
                    ? "border-[var(--accent-primary)] bg-[var(--accent-soft)] text-[var(--text-primary)]"
                    : "border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
                }`}
              >
                <Icon
                  className={`mt-0.5 h-4 w-4 shrink-0 ${
                    active ? "text-[var(--accent-primary)]" : "text-[var(--text-muted)]"
                  }`}
                />
                <div className="min-w-0">
                  <div className="font-serif text-sm font-medium text-[var(--text-primary)]">
                    {option.label}
                  </div>
                  <div className="text-xs text-[var(--text-muted)]">{option.description}</div>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      <section aria-labelledby="media-heading" className="rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-4 mt-4">
        <h2
          id="media-heading"
          className="mb-3 flex items-center gap-1.5 font-serif text-sm font-semibold text-[var(--text-primary)]"
        >
          <BookCopy className="h-3.5 w-3.5" />
          Cover &amp; media
        </h2>
        <div className="space-y-1">
          <ToggleRow
            id="opt-extract-covers"
            label="Extract cover images from title pages"
            checked={settings.media.extract_covers}
            onChange={(checked) =>
              onChange({
                ...settings,
                media: { ...settings.media, extract_covers: checked },
              })
            }
          />
          <ToggleRow
            id="opt-embed-images"
            label="Embed chapter images offline"
            checked={settings.media.embed_images}
            onChange={(checked) =>
              onChange({
                ...settings,
                media: { ...settings.media, embed_images: checked },
              })
            }
          />
        </div>
      </section>

      <section aria-labelledby="verify-heading" className="rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-4 mt-4">
        <h2
          id="verify-heading"
          className="mb-3 flex items-center gap-1.5 font-serif text-sm font-semibold text-[var(--text-primary)]"
        >
          <ShieldCheck className="h-3.5 w-3.5" />
          Verification
        </h2>
        <div className="space-y-1">
          <ToggleRow
            id="opt-verify-output"
            label="Verify generated EPUBs before saving"
            checked={settings.verification.verify_output}
            onChange={(checked) =>
              onChange({
                ...settings,
                verification: { ...settings.verification, verify_output: checked },
              })
            }
          />
          <ToggleRow
            id="opt-block-invalid"
            label="Skip saving corrupt EPUBs"
            checked={settings.verification.block_invalid_output}
            disabled={!settings.verification.verify_output}
            onChange={(checked) =>
              onChange({
                ...settings,
                verification: { ...settings.verification, block_invalid_output: checked },
              })
            }
          />
          <ToggleRow
            id="opt-overwrite"
            label="Overwrite existing EPUBs"
            checked={settings.verification.overwrite_existing}
            onChange={(checked) =>
              onChange({
                ...settings,
                verification: { ...settings.verification, overwrite_existing: checked },
              })
            }
          />
        </div>

        <button
          type="button"
          onClick={onVerifyDirectory}
          disabled={verifyingLibrary}
          className="mt-3 inline-flex w-full items-center justify-center gap-1.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-2 text-xs font-medium text-[var(--text-primary)] hover:border-[var(--border-strong)] disabled:opacity-50"
        >
          <CheckSquare className="h-3.5 w-3.5" />
          {verifyingLibrary ? "Verifying output/…" : "Verify existing EPUBs"}
        </button>
      </section>

      <section aria-labelledby="advanced-heading" className="rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-4 mt-4">
        <h2
          id="advanced-heading"
          className="mb-3 font-serif text-sm font-semibold text-[var(--text-primary)]"
        >
          Advanced
        </h2>
        <div className="space-y-1">
          <ToggleRow
            id="opt-allow-outside"
            label="Allow non-ebanglalibrary.com URLs"
            checked={settings.allowOutside}
            onChange={(checked) => onChange({ ...settings, allowOutside: checked })}
          />
          <ToggleRow
            id="opt-debug-logs"
            label="Show debug logs (empty wrappers)"
            checked={settings.debugLogs}
            onChange={(checked) => onChange({ ...settings, debugLogs: checked })}
          />
        </div>
      </section>
    </div>
  );

  return (
    <>
      {open && (
        <div
          onClick={onCloseMobile}
          className="fixed inset-0 z-40 bg-black/40 lg:hidden"
          aria-hidden="true"
        />
      )}

      <aside
        aria-label="Workflow settings"
        className={`fixed inset-y-0 left-0 z-50 w-72 border-r border-[var(--border-default)] bg-[var(--bg-surface)] transition-transform duration-200 lg:static lg:z-0 lg:shrink-0 lg:transition-all ${
          open
            ? "translate-x-0 lg:w-72"
            : "-translate-x-full lg:w-0 lg:overflow-hidden lg:border-r-0"
        }`}
      >
        {content}
      </aside>
    </>
  );
}
