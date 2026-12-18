"""Worker that runs one admin task: ``python -m core.admin.worker <job_dir>``.

The script's output (stdout and stderr) is written to job.log and also echoed to this
worker's own stdout, so it shows up in the console the worker was started from
(the server console, when started from the admin page).
"""

from __future__ import annotations

import codecs
import os
import subprocess
import sys
from pathlib import Path
from typing import BinaryIO

from core.admin.jobs import JOB_META, LOG_NAME
from core.background import log_tail, now, read_json, write_json
from core.paths import work_dir


def _tee(process: subprocess.Popen, log_file: BinaryIO) -> None:
    """Copy the process output to the log file and to stdout as it arrives."""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    echo = sys.stdout is not None
    while chunk := process.stdout.read1(8192):
        log_file.write(chunk)
        log_file.flush()
        if echo:
            try:
                sys.stdout.write(decoder.decode(chunk))
                sys.stdout.flush()
            except (OSError, ValueError):
                echo = False  # console gone: keep logging to the file


def run_job(job_dir: Path) -> int:
    """Run the job's command in the foreground and record the outcome in job.json."""
    meta = read_json(job_dir / JOB_META)
    if meta is None:
        print(f"no {JOB_META} in {job_dir}", file=sys.stderr)
        return 2
    meta.update(status="running", worker_pid=os.getpid())
    write_json(job_dir / JOB_META, meta)
    log = job_dir / LOG_NAME
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # e.g. a cp1252 console must not choke on other characters
    try:
        with open(log, "ab") as fh:
            process = subprocess.Popen(
                meta["command"], cwd=work_dir(), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
            )
            _tee(process, fh)
            exit_code = process.wait()
        error = "" if exit_code == 0 else (log_tail(log) or f"exited with code {exit_code}")
    except OSError as exc:
        exit_code, error = -1, f"could not start the script: {exc}"
    meta.update(
        status="failed" if error else "finished",
        finished_at=now(),
        exit_code=exit_code,
        error=error or None,
    )
    write_json(job_dir / JOB_META, meta)
    return 1 if error else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m core.admin.worker <job_dir>")
    sys.exit(run_job(Path(sys.argv[1])))
