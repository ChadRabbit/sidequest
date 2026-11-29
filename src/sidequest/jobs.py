"""Persistent single-worker background job queue with pause/resume and SSE notifications."""

from __future__ import annotations

import asyncio
import queue
import threading
import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

from . import service
from .db import Store, now
from .models import Job
from .providers.base import LLM, ProviderError, QuotaError
from .service import JobCancelled

LLMFactory = Callable[[Store], LLM]
_STOP = "__SIDEQUEST_JOB_STOP__"


class JobConflictError(Exception):
    """Raised when a job action (cancel/retry) is invalid for the job's current status."""


# Extra job kinds registered by feature modules: kind -> fn(store, llm, payload, progress, submit) -> dict.
EXTRA_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {}


def register_handler(kind: str, fn: Callable[..., dict[str, Any]]) -> None:
    EXTRA_HANDLERS[kind] = fn


def _default_llm_factory(store: Store) -> LLM:
    from .providers.registry import get_llm

    return get_llm(store)


_QUICK_KINDS = frozenset({"grade", "hint", "skill_test_step"})


class JobQueue:
    """Single background worker thread executing persisted jobs in FIFO order."""

    def __init__(
        self,
        store: Store,
        llm_factory: LLMFactory | None = None,
        *,
        run_inline: bool = False,
    ) -> None:
        self.store = store
        self.llm_factory: LLMFactory = llm_factory or _default_llm_factory
        self.run_inline = run_inline

        self._q: queue.Queue[str] = queue.Queue()
        self._fq: queue.Queue[str] = queue.Queue()  # quick lane: answers and hints never wait behind plan building
        self._fworker: threading.Thread | None = None
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._recovered = False
        self._cancelled: set[str] = set()
        self._subscribers: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = {}

    def start(self) -> None:
        """Recover unfinished jobs from SQLite and start the single worker thread."""
        if self.run_inline:
            return
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            if not self._recovered:
                self._recovered = True
                self._recover_pending_locked()
            self._worker = threading.Thread(target=self._run_loop, name="sidequest-jobs", daemon=True)
            self._worker.start()
            self._fworker = threading.Thread(target=self._run_loop, args=(self._fq,), name="sidequest-jobs-fast", daemon=True)
            self._fworker.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Signal the worker thread to exit and wait briefly."""
        with self._lock:
            worker = self._worker
            if worker is None:
                return
        self._q.put(_STOP)
        self._fq.put(_STOP)
        worker.join(timeout=timeout)
        with self._lock:
            if not worker.is_alive():
                self._worker = None

    def _recover_pending_locked(self) -> None:
        """Re-enqueue queued, interrupted running, and paused jobs persisted at startup."""
        for job in service.store_all(self.store, "job", Job):
            if job.status in ("queued", "running", "paused"):
                updated = job.model_copy(
                    update={
                        "status": "queued",
                        "step": "Queued for resume" if job.status != "queued" else job.step,
                        "error": "",
                        "updated_at": now(),
                    }
                )
                self.store.put("job", updated.id, updated)
                self._enqueue(updated)

    def recover_pending(self) -> list[Job]:
        """Public helper to recover and enqueue (or run inline) queued/paused/running jobs."""
        pending_ids: list[str] = []
        with self._lock:
            for job in service.store_all(self.store, "job", Job):
                if job.status in ("queued", "running", "paused"):
                    updated = job.model_copy(
                        update={
                            "status": "queued",
                            "step": "Queued for resume" if job.status != "queued" else job.step,
                            "error": "",
                            "updated_at": now(),
                        }
                    )
                    self.store.put("job", updated.id, updated)
                    pending_ids.append(updated.id)
                    if not self.run_inline:
                        self._enqueue(updated)
        if self.run_inline:
            for jid in pending_ids:
                self._execute_job(jid)
        return [j for jid in pending_ids if (j := service.store_get(self.store, "job", jid, Job)) is not None]

    def subscribe(self, job_id: str, loop: asyncio.AbstractEventLoop, event: asyncio.Event) -> None:
        with self._lock:
            self._subscribers.setdefault(job_id, []).append((loop, event))

    def unsubscribe(self, job_id: str, loop: asyncio.AbstractEventLoop, event: asyncio.Event) -> None:
        with self._lock:
            subs = self._subscribers.get(job_id)
            if not subs:
                return
            self._subscribers[job_id] = [(lp, ev) for (lp, ev) in subs if not (lp is loop and ev is event)]
            if not self._subscribers[job_id]:
                del self._subscribers[job_id]

    def _notify(self, job_id: str) -> None:
        with self._lock:
            subs = list(self._subscribers.get(job_id, []))
        for loop, event in subs:
            try:
                if not loop.is_closed():
                    loop.call_soon_threadsafe(event.set)
            except RuntimeError:
                pass

    def _save_job(self, job: Job) -> Job:
        self.store.put("job", job.id, job)
        self._notify(job.id)
        return job

    def submit(self, kind: str, payload: dict[str, Any] | None = None) -> Job:
        """Persist a new job and either run it inline (tests) or enqueue it for the worker."""
        if not self.run_inline:
            self.start()

        ts = now()
        job = Job(
            id=f"job_{uuid.uuid4().hex[:12]}",
            kind=kind,  # type: ignore[arg-type]
            status="queued",
            step="Queued",
            progress=0.0,
            payload=dict(payload or {}),
            result={},
            created_at=ts,
            updated_at=ts,
        )
        self._save_job(job)

        if self.run_inline:
            self._execute_job(job.id)
            return service.store_get(self.store, "job", job.id, Job) or job

        self._enqueue(job)
        return job

    def resume(self, job_id: str) -> Job:
        """Re-queue a paused (or failed) job so it continues with the active provider."""
        job = service.store_get(self.store, "job", job_id, Job)
        if job is None:
            raise KeyError(job_id)
        if job.status in ("done", "running"):
            return job

        if not self.run_inline:
            self.start()

        resumed = job.model_copy(
            update={
                "status": "queued",
                "step": "Resuming",
                "error": "",
                "updated_at": now(),
            }
        )
        self._save_job(resumed)

        if self.run_inline:
            self._execute_job(resumed.id)
            return service.store_get(self.store, "job", resumed.id, Job) or resumed

        self._enqueue(resumed)
        return resumed

    def _is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._cancelled

    def _clear_cancelled(self, job_id: str) -> None:
        with self._lock:
            self._cancelled.discard(job_id)

    def cancel(self, job_id: str) -> Job:
        """Cancel a queued, paused, or running job. Raises KeyError or JobConflictError."""
        job = service.store_get(self.store, "job", job_id, Job)
        if job is None:
            raise KeyError(job_id)
        if job.status in ("done", "failed", "cancelled"):
            raise JobConflictError(f"Cannot cancel job '{job_id}' with status '{job.status}'")

        with self._lock:
            self._cancelled.add(job_id)

        if job.status in ("queued", "paused"):
            cancelled = job.model_copy(
                update={
                    "status": "cancelled",
                    "step": "Cancelled",
                    "error": "",
                    "updated_at": now(),
                }
            )
            return self._save_job(cancelled)

        # Running job: flag is set; progress callback will raise JobCancelled.
        cancelling = job.model_copy(
            update={
                "step": "Cancelling",
                "updated_at": now(),
            }
        )
        return self._save_job(cancelling)

    def retry(self, job_id: str) -> Job:
        """Submit a new job with the same kind and payload as a failed or cancelled job."""
        job = service.store_get(self.store, "job", job_id, Job)
        if job is None:
            raise KeyError(job_id)
        if job.status not in ("failed", "cancelled"):
            raise JobConflictError(f"Cannot retry job '{job_id}' with status '{job.status}'")
        return self.submit(job.kind, dict(job.payload or {}))

    def _enqueue(self, job: Job) -> None:
        (self._fq if job.kind in _QUICK_KINDS else self._q).put(job.id)

    def _run_loop(self, q: queue.Queue[str] | None = None) -> None:
        q = q or self._q
        while True:
            item = q.get()
            try:
                if item == _STOP:
                    return
                self._execute_job(item)
            finally:
                q.task_done()

    def _execute_job(self, job_id: str) -> None:
        job = service.store_get(self.store, "job", job_id, Job)
        if job is None or job.status in ("done", "running", "cancelled"):
            self._clear_cancelled(job_id)
            return
        if self._is_cancelled(job_id):
            self._clear_cancelled(job_id)
            self._save_job(
                job.model_copy(
                    update={
                        "status": "cancelled",
                        "step": "Cancelled",
                        "error": "",
                        "updated_at": now(),
                    }
                )
            )
            return

        job = self._save_job(
            job.model_copy(
                update={
                    "status": "running",
                    "error": "",
                    "step": job.step if job.step and job.step != "Queued" else "Starting",
                    "updated_at": now(),
                }
            )
        )

        def _progress(step: str, pct: float) -> None:
            if self._is_cancelled(job_id):
                raise JobCancelled("Job cancelled")
            current = service.store_get(self.store, "job", job_id, Job)
            if current is None:
                return
            clamped = max(0.0, min(1.0, float(pct)))
            self._save_job(
                current.model_copy(
                    update={
                        "step": step,
                        "progress": clamped,
                        "updated_at": now(),
                    }
                )
            )

        try:
            if self._is_cancelled(job_id):
                raise JobCancelled("Job cancelled")
            llm = self.llm_factory(self.store)
            result = self._dispatch(job, llm, _progress)
        except JobCancelled:
            self._clear_cancelled(job_id)
            latest = service.store_get(self.store, "job", job_id, Job) or job
            self._save_job(
                latest.model_copy(
                    update={
                        "status": "cancelled",
                        "step": "Cancelled",
                        "error": "",
                        "updated_at": now(),
                    }
                )
            )
            return
        except QuotaError as exc:
            self._clear_cancelled(job_id)
            hint = f" (resets {exc.resets_hint})" if exc.resets_hint else ""
            err_msg = f"{exc}{hint}".strip() or "Provider quota exceeded"
            latest = service.store_get(self.store, "job", job_id, Job) or job
            self._save_job(
                latest.model_copy(
                    update={
                        "status": "paused",
                        "step": "Paused (quota limit)",
                        "error": err_msg,
                        "updated_at": now(),
                    }
                )
            )
            return
        except ProviderError as exc:
            self._clear_cancelled(job_id)
            latest = service.store_get(self.store, "job", job_id, Job) or job
            self._save_job(
                latest.model_copy(
                    update={
                        "status": "failed",
                        "step": "Failed",
                        "error": str(exc) or "Provider error",
                        "updated_at": now(),
                    }
                )
            )
            return
        except Exception as exc:
            self._clear_cancelled(job_id)
            latest = service.store_get(self.store, "job", job_id, Job) or job
            self._save_job(
                latest.model_copy(
                    update={
                        "status": "failed",
                        "step": "Failed",
                        "error": str(exc) or exc.__class__.__name__,
                        "updated_at": now(),
                    }
                )
            )
            return

        self._clear_cancelled(job_id)
        latest = service.store_get(self.store, "job", job_id, Job) or job
        self._save_job(
            latest.model_copy(
                update={
                    "status": "done",
                    "progress": 1.0,
                    "step": latest.step or "Done",
                    "error": "",
                    "result": dict(result or {}),
                    "updated_at": now(),
                }
            )
        )

    def _dispatch(
        self,
        job: Job,
        llm: LLM,
        progress: Callable[[str, float], None],
    ) -> dict[str, Any]:
        payload = job.payload or {}
        if job.kind == "onboard":
            return service.onboard(self.store, llm, payload, progress)
        if job.kind == "plan":
            add_skill_id = str(payload.get("add_skill_id") or "").strip()
            if add_skill_id:
                watch_apply = service._import("sidequest.watch.apply")
                raw_today = payload.get("today")
                today_d = (
                    date.fromisoformat(raw_today)
                    if isinstance(raw_today, str) and raw_today.strip()
                    else None
                )
                return watch_apply.add_gap_module_to_plan(
                    self.store,
                    llm,
                    add_skill_id,
                    proposal_id=str(payload.get("proposal_id") or ""),
                    today_date=today_d,
                    progress=progress,
                )
            adjust = payload.get("adjust")
            if isinstance(adjust, dict) and adjust.get("choice"):
                return service.adjust_plan(
                    self.store,
                    llm,
                    adjust["choice"],
                    adjust.get("value"),
                    progress,
                    submit_fn=self.submit,
                )
            return service.build_plan(self.store, llm, progress, submit_fn=self.submit)
        if job.kind == "plan_rest":
            return service.complete_plan(self.store, llm, progress, submit_fn=self.submit)
        if job.kind == "generate_module":
            module_id = str(payload.get("module_id") or "")
            return service.generate_module(self.store, llm, module_id, progress)
        if job.kind == "grade":
            block_id = str(payload.get("block_id") or "")
            answer = str(payload.get("answer") or "")
            return service.grade_block(self.store, llm, block_id, answer, progress)
        if job.kind == "hint":
            block_id = str(payload.get("block_id") or "")
            return service.generate_hint(self.store, llm, block_id, progress)
        if job.kind == "explore":
            return service.explore(self.store, llm, payload, progress)
        handler = EXTRA_HANDLERS.get(job.kind)
        if handler is not None:
            return handler(self.store, llm, payload, progress, self.submit)
        raise ValueError(f"Unsupported job kind: {job.kind}")
