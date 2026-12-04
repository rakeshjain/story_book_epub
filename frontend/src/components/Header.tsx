import { BookOpen, FolderOutput, Moon, PanelLeft, Sun, Trash2 } from "lucide-react";

interface HeaderProps {
  sidebarOpen: boolean;
  onToggleSidebar: () => void;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  outputDir: string;
  cacheEntries: number;
  onClearCache: () => void;
  clearingCache: boolean;
}

export function Header({
  sidebarOpen,
  onToggleSidebar,
  theme,
  onToggleTheme,
  outputDir,
  cacheEntries,
  onClearCache,
  clearingCache,
}: HeaderProps) {
  return (
    <header className="sticky top-0 z-30 border-b border-[var(--border-default)] bg-[var(--bg-surface)]/95 backdrop-blur-sm">
      <div className="flex h-14 items-center justify-between gap-3 px-4 lg:px-6">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={onToggleSidebar}
            aria-label={sidebarOpen ? "Collapse settings sidebar" : "Expand settings sidebar"}
            aria-expanded={sidebarOpen}
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--accent-primary)]"
          >
            <PanelLeft className="h-4 w-4" />
          </button>

          <div className="flex items-center gap-2.5 min-w-0">
            <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-[var(--accent-primary)] text-white">
              <BookOpen className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <h1 className="truncate text-sm font-semibold tracking-tight text-[var(--text-primary)] sm:text-base">
                eBanglaLibrary → EPUB
              </h1>
              <p className="hidden truncate text-xs text-[var(--text-muted)] sm:block">
                Pack &amp; verify Bengali literature archives for offline reading
              </p>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {outputDir && (
            <div
              title={outputDir}
              className="hidden items-center gap-1.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-1 text-xs text-[var(--text-secondary)] md:flex max-w-64"
            >
              <FolderOutput className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]" />
              <span className="truncate font-mono">{outputDir.split("/").slice(-2).join("/")}</span>
            </div>
          )}

          <button
            type="button"
            onClick={onClearCache}
            disabled={clearingCache || cacheEntries === 0}
            title="Clear cached HTML pages"
            className="inline-flex h-9 items-center gap-1.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2.5 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Trash2 className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Clear Cache ({cacheEntries})</span>
          </button>

          <button
            type="button"
            onClick={onToggleTheme}
            aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
          >
            {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
        </div>
      </div>
    </header>
  );
}
