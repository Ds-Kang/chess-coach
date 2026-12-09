"""Dev experiment jobs: state and event ring buffer (`DevJob`), the store (`JOBS`) and best-effort `jobs` table
records. Only the job surface is here; `experiments` runs them (`_drive`, `submit_experiment`)."""
from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

# Job event ring buffer. 512, same as contract section 3.
EVENT_RING = 512
MAX_JOBS = 40


def _now() -> float:
    return time.time()


@dataclass
class DevJob:
    """State and event buffer of one experiment. Experiment implementations only use `params`, `budget_s`, `emit`,
    `progress`, `log`, `should_stop` and `remaining`."""

    id: str
    kind: str
    params: dict
    budget_s: float
    estimate: dict = field(default_factory=dict)
    state: str = "queued"          # queued | running | done | cancelled | failed
    done: int = 0
    total: int = 0
    label: str = ""
    result: dict | None = None
    error: str | None = None
    created_at: float = field(default_factory=_now)
    started_at: float | None = None
    finished_at: float | None = None
    deadline: float = 0.0          # monotonic
    _seq: int = 0
    _events: deque = field(default_factory=lambda: deque(maxlen=EVENT_RING))
    _subs: list = field(default_factory=list)
    _cancel: asyncio.Event | None = None
    _task: asyncio.Task | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def emit(self, event: str, data: dict) -> int:
        with self._lock:
            self._seq += 1
            seq = self._seq
            item = (seq, event, data)
            self._events.append(item)
            subs = list(self._subs)
        for queue in subs:
            try:
                queue.put_nowait(item)
            except Exception:  # noqa: BLE001 - one stuck subscriber does not stop the experiment
                pass
        return seq

    def progress(self, *, done: int | None = None, total: int | None = None,
                 label: str | None = None, **extra) -> None:
        if done is not None:
            self.done = int(done)
        if total is not None:
            self.total = int(total)
        if label is not None:
            self.label = label
        payload = {
            "done": self.done,
            "total": self.total,
            "seconds": round(self.elapsed_s, 2),
            "label": self.label,
        }
        payload.update(extra)
        self.emit("progress", payload)

    def log(self, line: str, **extra) -> None:
        payload = {"line": line}
        payload.update(extra)
        self.emit("log", payload)

    @property
    def cancel_event(self) -> asyncio.Event:
        if self._cancel is None:
            self._cancel = asyncio.Event()
        return self._cancel

    @property
    def elapsed_s(self) -> float:
        if self.started_at is None:
            return 0.0
        end = self.finished_at if self.finished_at is not None else _now()
        return end - self.started_at

    def remaining(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

    def should_stop(self) -> str | None:
        """The reason to stop ("cancelled"|"budget"), or None."""
        if self._cancel is not None and self._cancel.is_set():
            return "cancelled"
        if self.deadline and time.monotonic() >= self.deadline:
            return "budget"
        return None

    def afford(self, seconds: float) -> bool:
        """Whether a step that takes about `seconds` may start now."""
        return self.should_stop() is None and self.remaining() >= seconds * 0.5

    def snapshot(self) -> dict:
        return {
            "state": self.state,
            "done": self.done,
            "total": self.total,
            "started_at": self.started_at,
            "eta_s": self.eta(),
            "label": self.label,
        }

    def eta(self) -> list[float] | None:
        """[lo, hi] seconds: `eta_s` of the contract section 3 snapshot."""
        if self.state != "running" or not self.total or self.done <= 0:
            est = self.estimate.get("seconds")
            if est:
                return [round(est * 0.7, 1), round(est * 1.6, 1)]
            return None
        per = self.elapsed_s / self.done
        left = per * max(0, self.total - self.done)
        return [round(left * 0.8, 1), round(left * 1.5, 1)]

    def to_dict(self) -> dict:
        return {
            "job_id": self.id,
            "kind": self.kind,
            "params": self.params,
            "budget_s": self.budget_s,
            "estimate": self.estimate,
            "state": self.state,
            "done": self.done,
            "total": self.total,
            "label": self.label,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed_s": round(self.elapsed_s, 2),
            "eta_s": self.eta(),
            "error": self.error,
            "events": self._seq,
            "result": self.result,
        }

    def _ring(self) -> list[tuple[int, str, dict]]:
        with self._lock:
            return list(self._events)

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        with self._lock:
            self._subs.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            if queue in self._subs:
                self._subs.remove(queue)

    def replay(self, last_event_id: int | None) -> tuple[list[tuple[int, str, dict]], bool]:
        """The events after `Last-Event-ID`, and whether events were lost to the buffer limit (a gap)."""
        ring = self._ring()
        if last_event_id is None:
            return ring, False
        if not ring:
            return [], False
        earliest = ring[0][0]
        if last_event_id + 1 < earliest:
            return [item for item in ring if item[0] > last_event_id], True
        return [item for item in ring if item[0] > last_event_id], False

    def finished(self) -> bool:
        return self.state in ("done", "cancelled", "failed")


class DevJobRegistry:
    """Store of experiment jobs. One per process (`JOBS`)."""

    def __init__(self, *, max_jobs: int = MAX_JOBS) -> None:
        self._jobs: dict[str, DevJob] = {}
        self._order: deque[str] = deque()
        self._max = max_jobs
        self._lock = threading.Lock()

    def create(self, kind: str, params: dict, budget_s: float, *, estimate: dict | None = None) -> DevJob:
        job = DevJob(id=uuid.uuid4().hex[:12], kind=kind, params=dict(params or {}),
                     budget_s=float(budget_s), estimate=estimate or {})
        with self._lock:
            self._jobs[job.id] = job
            self._order.append(job.id)
            while len(self._order) > self._max:
                old = self._order.popleft()
                stale = self._jobs.get(old)
                if stale is not None and not stale.finished():
                    # A job that is still running is kept: put it back at the end.
                    self._order.append(old)
                    break
                self._jobs.pop(old, None)
        return job

    def get(self, job_id: str) -> DevJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list(self) -> list[dict]:
        with self._lock:
            jobs = [self._jobs[i] for i in self._order if i in self._jobs]
        return [{k: v for k, v in job.to_dict().items() if k != "result"} for job in reversed(jobs)]

    def active(self) -> list[DevJob]:
        with self._lock:
            return [j for j in self._jobs.values() if not j.finished()]

    async def cancel(self, job_id: str) -> str:
        job = self.get(job_id)
        if job is None:
            raise KeyError(job_id)
        if job.finished():
            return job.state
        job.cancel_event.set()
        job.label = "cancel requested"
        job.emit("progress", {"done": job.done, "total": job.total,
                              "seconds": round(job.elapsed_s, 2), "label": job.label})
        return "cancelling"


JOBS = DevJobRegistry()


# --- jobs table records (best effort) ---

def _db_sync(sql: str, params: tuple) -> None:
    try:
        from .. import db
    except Exception:  # noqa: BLE001 - experiments run even without backend-core
        return
    try:
        with db.write() as conn:
            conn.execute(sql, params)
    except Exception:  # noqa: BLE001
        pass


async def _db_job_insert(job: DevJob) -> None:
    await asyncio.to_thread(
        _db_sync,
        "INSERT OR REPLACE INTO jobs (id, kind, target, params_json, state, done, total, created_at)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (job.id, "dev_experiment", job.kind,
         json.dumps({"params": job.params, "budget_s": job.budget_s}, ensure_ascii=False),
         job.state, job.done, job.total, int(job.created_at)),
    )


async def _db_job_update(job: DevJob) -> None:
    await asyncio.to_thread(
        _db_sync,
        "UPDATE jobs SET state=?, done=?, total=?, started_at=?, finished_at=?, error=? WHERE id=?",
        (job.state, job.done, job.total,
         int(job.started_at) if job.started_at else None,
         int(job.finished_at) if job.finished_at else None,
         job.error, job.id),
    )


__all__ = ["EVENT_RING", "MAX_JOBS", "DevJob", "DevJobRegistry", "JOBS"]
