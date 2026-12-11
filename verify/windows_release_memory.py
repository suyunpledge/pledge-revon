"""Windows release QA accounting. Private commit peaks are kernel job counters."""

import ctypes
import json
import msvcrt
import os
import subprocess
import sys
import time
import uuid
from collections import deque
from contextlib import contextmanager
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path

import psutil
import win32api
import win32con
import win32event
import win32job
import win32process

MIB = 1024**2
MODEL_WORKERS = {
    "llama-server.exe",
    "ollama.exe",
    "ollama_llama_server.exe",
    "ollama-runner.exe",
}
LOCK = r"Local\Revon.Release.CompressionOrModel"
POLL = 0.25


class PerformanceInfo(ctypes.Structure):
    _fields_ = (
        [("cb", wintypes.DWORD)]
        + [
            (key, ctypes.c_size_t)
            for key in (
                "CommitTotal",
                "CommitLimit",
                "CommitPeak",
                "PhysicalTotal",
                "PhysicalAvailable",
                "SystemCache",
                "KernelTotal",
                "KernelPaged",
                "KernelNonpaged",
                "PageSize",
            )
        ]
        + [
            (key, wintypes.DWORD)
            for key in ("HandleCount", "ProcessCount", "ThreadCount")
        ]
    )


def headroom():
    info = PerformanceInfo()
    info.cb = ctypes.sizeof(info)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(info), info.cb):
        raise ctypes.WinError()
    return (info.CommitLimit - info.CommitTotal) * info.PageSize


def model_memory():
    workers = {}
    for proc in psutil.process_iter(["name"]):
        if (proc.info["name"] or "").lower() in MODEL_WORKERS:
            try:
                workers[(proc.pid, proc.create_time())] = proc.memory_info().private
            except psutil.NoSuchProcess:
                pass
    return workers


def loading(current, baseline):
    return any(
        pid not in baseline or size - baseline[pid] >= 64 * MIB
        for pid, size in current.items()
    )


class PackagingInterrupted(RuntimeError):
    pass


@contextmanager
def exclusive(name=LOCK):
    handle = win32event.CreateMutex(None, False, name)
    try:
        while True:
            status = win32event.WaitForSingleObject(handle, 500)
            if status in (win32event.WAIT_OBJECT_0, win32event.WAIT_ABANDONED):
                break
        try:
            yield
        finally:
            win32event.ReleaseMutex(handle)
    finally:
        handle.Close()


def wait_for_capacity(minimum, timeout, *, watch_models):
    deadline = time.monotonic() + timeout
    since = time.monotonic()
    baseline = model_memory() if watch_models else {}
    while True:
        free = headroom()
        current = model_memory() if watch_models else {}
        now = time.monotonic()
        if free < minimum or loading(current, baseline):
            since, baseline = now, current
        elif not watch_models or now - since >= 5:
            return current
        if now >= deadline:
            raise TimeoutError(
                "Release QA timed out waiting for stable models and commit headroom"
            )
        time.sleep(0.5)


def measure(name, command, run_dir, env, *, baseline=None, attempt=1):
    """Start suspended so even the first child is accounted for. Persist every sample."""
    job_name = "Local\\Revon.Release." + uuid.uuid4().hex
    job = win32job.CreateJobObject(None, job_name)
    limit_class = win32job.JobObjectExtendedLimitInformation
    limits = win32job.QueryInformationJobObject(job, limit_class)
    limits["BasicLimitInformation"]["LimitFlags"] |= (
        win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    )
    win32job.SetInformationJobObject(job, limit_class, limits)
    env = dict(env, REVON_QA_JOB=job_name)
    prefix = f"{name}-{attempt}"
    first = headroom()
    row = {
        "stage": name,
        "attempt": attempt,
        "status": "running",
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "start_headroom_bytes": first,
        "min_headroom_bytes": first,
        "peak_tree_private_bytes": 0,
        "samples": 0,
    }
    clock = time.monotonic()
    history = deque([(clock, baseline or {})])
    last_models = clock
    root = thread = None
    try:
        with (
            (run_dir / (prefix + ".log")).open("wb") as log,
            open(os.devnull, "rb") as stdin,
            (run_dir / (prefix + ".jsonl")).open(
                "x", encoding="utf-8", buffering=1
            ) as trace,
        ):
            si = win32process.STARTUPINFO()
            si.dwFlags = win32process.STARTF_USESTDHANDLES
            si.hStdInput = msvcrt.get_osfhandle(stdin.fileno())
            si.hStdError = si.hStdOutput = msvcrt.get_osfhandle(log.fileno())
            for h in (si.hStdInput, si.hStdOutput):
                os.set_handle_inheritable(h, True)
            root, thread, _, _ = win32process.CreateProcess(
                None,
                subprocess.list2cmdline([str(a) for a in command]),
                None,
                None,
                True,
                subprocess.CREATE_NO_WINDOW | win32con.CREATE_SUSPENDED,
                env,
                None,
                si,
            )
            try:
                win32job.AssignProcessToJobObject(job, root)
            except BaseException:
                win32api.TerminateProcess(root, 1)
                raise
            win32process.ResumeThread(thread)
            root_exited = None
            while True:
                elapsed = time.monotonic() - clock
                free = headroom()
                private = win32job.QueryInformationJobObject(job, limit_class)[
                    "PeakJobMemoryUsed"
                ]
                row["min_headroom_bytes"] = min(row["min_headroom_bytes"], free)
                row["peak_tree_private_bytes"] = max(
                    row["peak_tree_private_bytes"], private
                )
                row["samples"] += 1
                sample = {
                    "elapsed_s": round(elapsed, 3),
                    "headroom_bytes": free,
                    "peak_tree_private_bytes": private,
                }
                now = time.monotonic()
                if baseline is not None and now - last_models >= 0.5:
                    current = model_memory()
                    sample["model_private_bytes"] = {
                        str(pid): mem for (pid, _), mem in current.items()
                    }
                    # Keep the low watermark within the window, including new process identities.
                    busy = any(loading(current, old) for _, old in history)
                    history.append((now, current))
                    while len(history) > 1 and history[1][0] < now - 5:
                        history.popleft()
                    last_models = now
                else:
                    busy = False
                trace.write(json.dumps(sample) + "\n")
                if busy:
                    raise PackagingInterrupted(
                        "Local inference worker started or grew during packaging"
                    )
                if baseline is not None and free < 512 * MIB:
                    raise PackagingInterrupted(
                        "System commit headroom below 512 MiB during packaging"
                    )
                if win32event.WaitForSingleObject(root, 0) == win32event.WAIT_OBJECT_0:
                    code = win32process.GetExitCodeProcess(root)
                    if code:
                        raise RuntimeError(
                            f"{name} exited with {code}; see {prefix}.log"
                        )
                    active = win32job.QueryInformationJobObject(
                        job, win32job.JobObjectBasicAccountingInformation
                    )["ActiveProcesses"]
                    if active == 0:
                        break
                    if root_exited is None:
                        root_exited = now
                    elif now - root_exited > 10:
                        raise RuntimeError(
                            f"{name} left {active} child processes running"
                        )
                time.sleep(POLL)
            row["status"] = "passed"
    except BaseException as error:
        row.update(status="failed", error=str(error))
        raise
    finally:
        job.Close()
        for handle in (thread, root):
            if handle is not None:
                handle.Close()
        row.update(
            seconds=round(time.monotonic() - clock, 3), end_headroom_bytes=headroom()
        )
        (run_dir / (prefix + ".json")).write_text(
            json.dumps(row, indent=2), encoding="utf-8"
        )
    return row


if __name__ == "__main__":
    # The release runner owns the compression/model mutex. Nest a job for ISCC so
    # a competing external load can cancel compression without repeating selftests.
    out = Path(os.environ["REVON_QA_OUTPUT"])
    floor = int(os.environ["REVON_QA_MIN_COMMIT_MIB"]) * MIB
    deadline = time.monotonic() + int(os.environ["REVON_QA_WAIT_SECONDS"])
    attempt = 1
    while True:
        baseline = wait_for_capacity(
            floor, max(0, deadline - time.monotonic()), watch_models=True
        )
        try:
            measure(
                "compression",
                sys.argv[1:],
                out,
                os.environ,
                baseline=baseline,
                attempt=attempt,
            )
            break
        except PackagingInterrupted:
            if time.monotonic() >= deadline:
                raise
            attempt += 1
