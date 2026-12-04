"""Background job runner with cancellation and SSE-friendly event streaming."""

from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterator, List, Optional
from uuid import uuid4

from services.models import JobLogEntry, JobResult, JobSnapshot, JobStatus, LogLevel, WorkflowMode
from services.pipeline import (
    DEFAULT_OUTPUT_DIR,
    JobCancelledError,
    WorkflowValidationError,
    run_batch_epub_job,
    run_single_epub_job,
)


logger = logging.getLogger(__name__)

MAX_CONCURRENT_JOBS = 4
MAX_STORED_JOBS = 100
MAX_LOGS_PER_JOB = 2000


class JobCapacityError(RuntimeError):
    """Raised when too many jobs are running concurrently."""


def _utc_now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


@dataclass
class _JobRecord:
    job_id: str
    mode: WorkflowMode
    status: JobStatus = "queued"
    stage: str = "queued"
    current: int = 0
    total: int = 0
    status_message: str = "Queued"
    error: Optional[str] = None
    logs: List[JobLogEntry] = field(default_factory=list)
    result: Optional[JobResult] = None
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    lock: threading.RLock = field(default_factory=threading.RLock)
    subscribers: List[queue.Queue[Optional[Dict[str, Any]]]] = field(default_factory=list)
    _next_log_id: int = 1

    def to_snapshot(self) -> JobSnapshot:
        with self.lock:
            progress = (
                round(self.current / self.total, 4)
                if self.total > 0
                else (1.0 if self.status == "completed" else 0.0)
            )
            return JobSnapshot(
                job_id=self.job_id,
                mode=self.mode,
                status=self.status,
                stage=self.stage,
                current=self.current,
                total=self.total,
                progress=progress,
                status_message=self.status_message,
                error=self.error,
                logs=list(self.logs),
                result=self.result,
                created_at=self.created_at,
                updated_at=self.updated_at,
            )


class JobManager:
    """Thread-safe manager for asynchronous EPUB generation jobs."""

    def __init__(
        self,
        output_dir: str = DEFAULT_OUTPUT_DIR,
        max_concurrent_jobs: int = MAX_CONCURRENT_JOBS,
        max_stored_jobs: int = MAX_STORED_JOBS,
    ) -> None:
        self.output_dir = output_dir
        self._max_concurrent_jobs = max_concurrent_jobs
        self._max_stored_jobs = max_stored_jobs
        self._lock = threading.RLock()
        self._jobs: Dict[str, _JobRecord] = {}
        self._job_order: List[str] = []

    def _prune_old_jobs(self) -> None:
        """Evict oldest completed/failed/cancelled jobs beyond max_stored_jobs."""
        if len(self._job_order) < self._max_stored_jobs:
            return
        for jid in list(self._job_order):
            if len(self._job_order) < self._max_stored_jobs:
                break
            rec = self._jobs.get(jid)
            if rec is None:
                self._job_order.remove(jid)
                continue
            with rec.lock:
                is_terminal = rec.status in ("completed", "failed", "cancelled")
            if is_terminal:
                self._job_order.remove(jid)
                del self._jobs[jid]

    @staticmethod
    def _append_log(record: _JobRecord, level: LogLevel, message: str) -> None:
        if len(record.logs) >= MAX_LOGS_PER_JOB:
            record.logs.pop(0)
        record.logs.append(
            JobLogEntry(
                id=record._next_log_id,
                timestamp=_utc_now(),
                level=level,
                message=message,
            )
        )
        record._next_log_id += 1

    def _notify(self, record: _JobRecord, event_type: str) -> None:
        snapshot = record.to_snapshot().model_dump()
        payload = {"type": event_type, "snapshot": snapshot}
        with record.lock:
            for sub in record.subscribers:
                try:
                    sub.put_nowait(payload)
                except queue.Full:
                    try:
                        sub.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        sub.put_nowait(payload)
                    except queue.Full:
                        pass

    def _finish_subscribers(self, record: _JobRecord) -> None:
        with record.lock:
            for sub in list(record.subscribers):
                try:
                    sub.put_nowait(None)
                except queue.Full:
                    pass

    def _start_worker(
        self,
        mode: WorkflowMode,
        runner: Callable[[_JobRecord], JobResult],
    ) -> JobSnapshot:
        job_id = uuid4().hex[:12]
        record = _JobRecord(job_id=job_id, mode=mode)
        with self._lock:
            active_count = sum(
                1
                for rec in self._jobs.values()
                if rec.status in ("queued", "running")
            )
            if active_count >= self._max_concurrent_jobs:
                raise JobCapacityError(
                    f"Too many concurrent jobs ({active_count}/{self._max_concurrent_jobs}). Please wait for an active job to finish."
                )
            self._prune_old_jobs()
            self._jobs[job_id] = record
            self._job_order.append(job_id)

        def target() -> None:
            with record.lock:
                record.status = "running"
                record.stage = "starting"
                record.status_message = "Starting job…"
                record.updated_at = _utc_now()
            self._notify(record, "snapshot")
            try:
                result = runner(record)
                with record.lock:
                    record.result = result
                    record.status = "completed"
                    record.stage = "completed"
                    if record.total == 0:
                        record.current = 1
                        record.total = 1
                    else:
                        record.current = record.total
                    record.status_message = "Completed"
                    record.updated_at = _utc_now()
            except JobCancelledError as exc:
                with record.lock:
                    record.status = "cancelled"
                    record.stage = "cancelled"
                    record.error = str(exc)
                    record.status_message = "Cancelled"
                    self._append_log(record, "warning", "Job cancelled by user.")
                    record.updated_at = _utc_now()
            except WorkflowValidationError as exc:
                with record.lock:
                    record.status = "failed"
                    record.stage = "failed"
                    record.error = str(exc)
                    record.status_message = str(exc)
                    self._append_log(record, "error", str(exc))
                    record.updated_at = _utc_now()
            except Exception:
                logger.exception("Job %s failed with unexpected error", record.job_id)
                with record.lock:
                    record.status = "failed"
                    record.stage = "failed"
                    record.error = "An unexpected internal error occurred while running the job."
                    record.status_message = "Job failed due to an unexpected internal error."
                    self._append_log(
                        record,
                        "error",
                        "Job failed due to an unexpected internal error.",
                    )
                    record.updated_at = _utc_now()
            finally:
                self._notify(record, "snapshot")
                self._finish_subscribers(record)

        thread = threading.Thread(target=target, daemon=True, name=f"epub-job-{job_id}")
        thread.start()
        return record.to_snapshot()

    def _make_callbacks(self, record: _JobRecord):
        def on_progress(stage: str, current: int, total: int, message: str) -> None:
            with record.lock:
                record.stage = stage
                record.current = current
                record.total = total
                record.status_message = message
                record.updated_at = _utc_now()
            self._notify(record, "snapshot")

        def on_log(level: LogLevel, message: str) -> None:
            with record.lock:
                self._append_log(record, level, message)
                record.updated_at = _utc_now()
            self._notify(record, "snapshot")

        return on_progress, on_log

    def start_single_job(self, req) -> JobSnapshot:
        """Start an asynchronous Manual or Crawl single-EPUB job."""
        def runner(record: _JobRecord) -> JobResult:
            on_progress, on_log = self._make_callbacks(record)
            return run_single_epub_job(
                req,
                output_dir=self.output_dir,
                on_progress=on_progress,
                on_log=on_log,
                cancel_event=record.cancel_event,
            )

        return self._start_worker(mode=req.mode, runner=runner)

    def start_batch_job(self, req) -> JobSnapshot:
        """Start an asynchronous Batch EPUB job."""
        def runner(record: _JobRecord) -> JobResult:
            on_progress, on_log = self._make_callbacks(record)
            return run_batch_epub_job(
                req,
                output_dir=self.output_dir,
                on_progress=on_progress,
                on_log=on_log,
                cancel_event=record.cancel_event,
            )

        return self._start_worker(mode="batch", runner=runner)

    def get_job(self, job_id: str) -> Optional[JobSnapshot]:
        with self._lock:
            record = self._jobs.get(job_id)
        return record.to_snapshot() if record else None

    def get_latest_job(self) -> Optional[JobSnapshot]:
        with self._lock:
            if not self._job_order:
                return None
            record = self._jobs[self._job_order[-1]]
        return record.to_snapshot()

    def cancel_job(self, job_id: str) -> Optional[JobSnapshot]:
        with self._lock:
            record = self._jobs.get(job_id)
        if not record:
            return None
        record.cancel_event.set()
        with record.lock:
            if record.status in ("queued", "running"):
                record.status_message = "Cancelling…"
                record.updated_at = _utc_now()
        self._notify(record, "snapshot")
        return record.to_snapshot()

    def stream_events(self, job_id: str) -> Optional[Iterator[Dict[str, Any]]]:
        """Yield job snapshots until the job reaches a terminal state."""
        with self._lock:
            record = self._jobs.get(job_id)
        if not record:
            return None

        sub: queue.Queue[Optional[Dict[str, Any]]] = queue.Queue(maxsize=256)
        with record.lock:
            initial = record.to_snapshot()
            terminal = initial.status in ("completed", "failed", "cancelled")
            if not terminal:
                record.subscribers.append(sub)

        def iterator() -> Iterator[Dict[str, Any]]:
            yield {"type": "snapshot", "snapshot": initial.model_dump()}
            if terminal:
                return
            try:
                while True:
                    try:
                        event = sub.get(timeout=15.0)
                    except queue.Empty:
                        yield {"type": "heartbeat", "snapshot": record.to_snapshot().model_dump()}
                        continue
                    if event is None:
                        yield {"type": "snapshot", "snapshot": record.to_snapshot().model_dump()}
                        break
                    yield event
            finally:
                with record.lock:
                    if sub in record.subscribers:
                        record.subscribers.remove(sub)

        return iterator()
