"""Helpers for detached background jobs that record their state in a JSON file.

Used by the admin tasks (``core.admin``).
A job is a folder with a JSON status file (status running / finished / failed,
started_at, finished_at, worker_pid, ...) and a log file. The worker process is
started detached, so a job survives restarts of the web server.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

LINE_END = re.compile(rb"[\r\n]")


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def format_duration(seconds: float) -> str:
    """'45 s', '3 min 12 s', '1 h 05 min'."""
    seconds = max(0, round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes:02d} min"
    if minutes:
        return f"{minutes} min {secs:02d} s"
    return f"{secs} s"


def duration_text(meta: dict) -> str | None:
    """Wall-clock time of a finished or failed job (started_at -> finished_at)."""
    if meta.get("status") not in ("finished", "failed"):
        return None
    try:
        started = dt.datetime.fromisoformat(meta["started_at"])
        finished = dt.datetime.fromisoformat(meta["finished_at"])
    except (KeyError, ValueError):
        return None
    return format_duration((finished - started).total_seconds())


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def log_tail(log: Path, lines: int = 4) -> str:
    try:
        with open(log, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 4000))
            text = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    # progress bars rewrite a line with \r; keep what was shown last
    shown = [line.split("\r")[-1].strip() for line in text.splitlines()]
    return "\n".join([line for line in shown if line][-lines:])


def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def spawn_detached(args: list[str], cwd: Path, inherit_output: bool = False) -> int:
    """Start a process that outlives this one; returns its pid.

    `inherit_output`: give the process this process's stdout/stderr (e.g. the server console)
    instead of discarding them.
    """
    stdout = stderr = subprocess.DEVNULL
    if inherit_output:
        try:
            sys.__stdout__.fileno(), sys.__stderr__.fileno()
            stdout, stderr = sys.__stdout__, sys.__stderr__
        except (AttributeError, OSError, ValueError):
            pass  # no usable console (e.g. pythonw): discard as before
    kwargs: dict = {}
    if os.name == "nt":
        kwargs["creationflags"] = (
            subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        )
    else:
        kwargs["start_new_session"] = True
    process = subprocess.Popen(
        args,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=stdout,
        stderr=stderr,
        close_fds=True,
        **kwargs,
    )
    return process.pid


def read_job_meta(job_dir: Path, meta_file: str, log_file: str) -> dict | None:
    """Read a job's status file. A 'running' job whose worker process died is marked failed."""
    path = job_dir / meta_file
    meta = read_json(path)
    if meta is None:
        return None
    if meta.get("status") == "running" and not pid_alive(meta.get("worker_pid")):
        meta = read_json(path) or meta  # the worker may have just finished
        if meta.get("status") == "running":
            meta.update(
                status="failed",
                finished_at=now(),
                error="worker process ended unexpectedly. " + log_tail(job_dir / log_file),
            )
            write_json(path, meta)
    return meta
