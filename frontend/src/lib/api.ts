import type {
  DiscoveryResponse,
  IndexType,
  JobSnapshot,
  LibraryResponse,
  MediaSettings,
  MetricsResponse,
  VerificationSettings,
} from "../types/api";

interface ApiErrorPayload {
  error?: {
    code?: string;
    message?: string;
  };
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const data = (await res.json()) as ApiErrorPayload;
      if (data?.error?.message) {
        message = data.error.message;
      }
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(message);
  }
  return (await res.json()) as T;
}

export function fetchMetrics(): Promise<MetricsResponse> {
  return requestJson<MetricsResponse>("/api/metrics");
}

export function clearHtmlCache(): Promise<{ cleared: number }> {
  return requestJson<{ cleared: number }>("/api/cache/clear", { method: "POST" });
}

export function fetchLibrary(): Promise<LibraryResponse> {
  return requestJson<LibraryResponse>("/api/library");
}

export function verifyAllLibrary(): Promise<LibraryResponse> {
  return requestJson<LibraryResponse>("/api/library/verify", { method: "POST" });
}

export function discoverCrawl(payload: {
  start_url: string;
  max_depth: number;
  max_pages: number;
  include_pattern: string;
  exclude_pattern: string;
  allow_outside: boolean;
}): Promise<DiscoveryResponse> {
  return requestJson<DiscoveryResponse>("/api/discover/crawl", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function discoverBatch(payload: {
  index_type: IndexType;
  author_slug: string;
  index_url: string;
  max_index_pages: number;
  max_books: number;
  resolve_titles: boolean;
}): Promise<DiscoveryResponse> {
  return requestJson<DiscoveryResponse>("/api/discover/batch", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function startSingleJob(payload: {
  mode: "manual" | "crawl";
  urls: string[];
  selected_urls: string[] | null;
  start_url: string;
  max_depth: number;
  max_pages: number;
  include_pattern: string;
  exclude_pattern: string;
  throttle_min: number;
  allow_outside: boolean;
  debug: boolean;
  media: MediaSettings;
  verification: VerificationSettings;
}): Promise<JobSnapshot> {
  return requestJson<JobSnapshot>("/api/jobs/single", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function startBatchJob(payload: {
  index_type: IndexType;
  author_slug: string;
  index_url: string;
  selected_book_urls: string[] | null;
  max_index_pages: number;
  max_books: number;
  per_book_cap: number;
  throttle_min: number;
  debug: boolean;
  media: MediaSettings;
  verification: VerificationSettings;
}): Promise<JobSnapshot> {
  return requestJson<JobSnapshot>("/api/jobs/batch", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function cancelJob(jobId: string): Promise<JobSnapshot> {
  return requestJson<JobSnapshot>(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: "POST",
  });
}

export function subscribeJobEvents(
  jobId: string,
  onSnapshot: (snapshot: JobSnapshot) => void,
  onError?: () => void,
): () => void {
  const source = new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/events`);
  const handler = (event: MessageEvent<string>) => {
    try {
      const snapshot = JSON.parse(event.data) as JobSnapshot;
      onSnapshot(snapshot);
      if (
        snapshot.status === "completed" ||
        snapshot.status === "failed" ||
        snapshot.status === "cancelled"
      ) {
        source.close();
      }
    } catch {
      // ignore malformed frame
    }
  };
  source.addEventListener("snapshot", handler as EventListener);
  source.addEventListener("heartbeat", handler as EventListener);
  source.onerror = () => {
    source.close();
    onError?.();
  };
  return () => source.close();
}

export function getDownloadUrl(relativePath: string): string {
  return `/api/library/download?path=${encodeURIComponent(relativePath)}`;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  return `${(kb / 1024).toFixed(2)} MB`;
}

export function formatTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
