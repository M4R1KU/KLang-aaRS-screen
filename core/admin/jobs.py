"""Admin task runs ("jobs"): one folder per run in ``admin/`` of the data folder.

    job.json   status (running / finished / failed), times, pid, command
    job.log    stdout and stderr of the script

The base folder is ``core.paths.admin_dir()`` (``AARS_ADMIN_DIR``).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from core.admin.errors import AdminError
from core.appsettings import get
from core.admin.tasks import get_task
from core.background import (
    duration_text,
    now,
    read_job_meta,
    spawn_detached,
    write_json,
)
from core.commands import script_command, worker_command
from core.paths import admin_dir, safe_name, work_dir

JOB_META = "job.json"
LOG_NAME = "job.log"


def _decorate(meta: dict) -> dict:
    meta["duration"] = duration_text(meta)
    return meta


def list_jobs(task_id: str | None = None, limit: int | None = None) -> list[dict]:
    """Job metadata, newest first. A 'running' job whose worker died is marked failed."""
    base = admin_dir()
    jobs = []
    for job_dir in base.iterdir() if base.exists() else []:
        meta = read_job_meta(job_dir, JOB_META, LOG_NAME)
        if meta is None or (task_id is not None and meta.get("task_id") != task_id):
            continue
        jobs.append(_decorate(meta))
    jobs.sort(key=lambda m: m.get("created_at", ""), reverse=True)
    return jobs[:limit] if limit else jobs


def get_job(job_id: str) -> dict | None:
    """Look the id up among the existing folders (never builds a path from the input)."""
    base = admin_dir()
    for job_dir in base.iterdir() if base.exists() else []:
        if job_dir.name == job_id:
            meta = read_job_meta(job_dir, JOB_META, LOG_NAME)
            return _decorate(meta) if meta else None
    return None


def log_text(job_id: str) -> str:
    job = get_job(job_id)
    if job is None:
        return ""
    try:
        text = (admin_dir() / job["id"] / LOG_NAME).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    # progress bars rewrite a line with \r; keep what was shown last
    text = "\n".join(line.split("\r")[-1] for line in text.splitlines())
    return text[-get("admin.log_view_chars"):]


def start_task(task_id: str, dry_run: bool = False, params: dict[str, str] | None = None) -> Path:
    """Create a job folder for the task and start its worker in the background.

    `dry_run`: run the script with the task's dry-run arguments (only for tasks that offer one).
    `params`: values of the task's parameters (form field name -> text); checked against the
    task's definition, unknown names are ignored, empty values leave the option out.
    """
    task = get_task(task_id)
    if task is None:
        raise AdminError("unknown task")
    if dry_run and not task.has_dry_run:
        raise AdminError("this task has no dry run")
    if not task.available:
        raise AdminError(f"the script {task.script} does not exist yet")
    if any(j.get("status") == "running" for j in list_jobs(task_id)):
        raise AdminError("this task is already running")
    param_args, clean_params = task.build_args(params or {})

    base = admin_dir()
    stem = safe_name(f"{task.id}{'-dry-run' if dry_run else ''}__{dt.datetime.now():%Y%m%d-%H%M%S}", "job name")
    job_dir = base / stem
    counter = 2
    while job_dir.exists():
        job_dir = base / f"{stem}-{counter}"
        counter += 1
    job_dir.mkdir(parents=True)

    meta = {
        "id": job_dir.name,
        "task_id": task.id,
        "title": f"{task.title} (dry run)" if dry_run else task.title,
        "dry_run": dry_run,
        "params": clean_params,
        "status": "running",
        "created_at": now(),
        "started_at": now(),
        "command": [*script_command(task.script), *task.args, *param_args, *(task.dry_run_args if dry_run else ())],
    }
    write_json(job_dir / JOB_META, meta)
    meta["worker_pid"] = spawn_detached(
        worker_command(job_dir), work_dir(), inherit_output=True
    )
    write_json(job_dir / JOB_META, meta)
    return job_dir
