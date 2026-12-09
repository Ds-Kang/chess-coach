"""Windows process lifetime for engine processes: force-kill by pid, and a kill-on-close job object so engines die
with the server even when it is force-killed. No engine or UCI logic."""
from __future__ import annotations

import logging
import subprocess
import sys
import threading

log = logging.getLogger(__name__)


def kill_pids(pids: list[int]) -> None:
    """Force-kill remaining engine processes, so no orphans are left on Windows."""
    for pid in pids:
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"],
                               capture_output=True, timeout=10)
            else:
                import os
                import signal
                os.kill(pid, signal.SIGKILL)
        except Exception:  # noqa: BLE001
            pass


_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_PROCESS_SET_QUOTA_AND_TERMINATE = 0x0100 | 0x0001
_engine_job: int | None = None          # job handle. 0 means creating it failed (not retried).
_engine_job_lock = threading.Lock()


def _kernel32():
    import ctypes
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    return k


def _make_kill_on_close_job() -> int:
    """Create a `KILL_ON_JOB_CLOSE` job. When the handle closes (= this process dies), every process in it dies."""
    import ctypes
    from ctypes import wintypes

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class BasicLimit(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class ExtendedLimit(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimit), ("IoInfo", IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k = _kernel32()
    job = k.CreateJobObjectW(None, None)     # no security attributes = the handle is not inherited by children
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    info = ExtendedLimit()
    info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k.SetInformationJobObject(job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                                     ctypes.byref(info), ctypes.sizeof(info)):
        err = ctypes.get_last_error()
        k.CloseHandle(job)
        raise ctypes.WinError(err)
    return job


def _assign_to_job(job: int, pid: int) -> None:
    import ctypes

    k = _kernel32()
    process = k.OpenProcess(_PROCESS_SET_QUOTA_AND_TERMINATE, False, pid)
    if not process:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not k.AssignProcessToJobObject(job, process):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        k.CloseHandle(process)


def bind_to_server_lifetime(pid: int | None) -> bool:
    """Tie the engine process to this server process's lifetime (Windows job object).

    When the server is killed with `taskkill /F` or `Stop-Process -Force`, the lifespan's finally does not run and the
    engines are orphaned. Only this process holds the job handle, so however it dies the OS closes the handle and then
    kills every engine in the job. Off Windows this does nothing, so a forced kill on macOS/Linux can still orphan
    engine processes (there is no stale-PID cleanup at startup). On failure it only logs a warning; engines must run
    without the job.
    """
    global _engine_job
    if sys.platform != "win32" or not pid:
        return False
    try:
        with _engine_job_lock:
            if _engine_job is None:
                _engine_job = 0
                _engine_job = _make_kill_on_close_job()
        if not _engine_job:
            return False
        _assign_to_job(_engine_job, pid)
        return True
    except Exception as exc:  # noqa: BLE001 - insurance only; the engine is used even on failure.
        log.warning("Could not put engine pid=%s into the job object (a forced kill may leave orphans): %s", pid, exc)
        return False


__all__ = ["kill_pids", "bind_to_server_lifetime"]
