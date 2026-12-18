"""The files of the output folder: job folders, manifest and runner files.

Everything written here goes to a Linux machine, so text files always get LF line endings. A job folder is written
under a temporary name and renamed, so it is never half written.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict
from pathlib import Path

from core.background import now, read_json
from core.cluster.settings import Settings
from core.paths import PROJECT_ROOT, safe_name

RUNNER_SOURCES = PROJECT_ROOT / "cluster"
JOB_KIND = "euler-job"
SCHEMA = 2
JOB_META = "run.json"
MANIFEST = "manifest.json"


def _write_lf(path: Path, text: str) -> None:
    """Text files go to a Linux machine: always LF line endings, whatever the OS here uses."""
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _write_json_lf(path: Path, data: dict) -> None:
    _write_lf(path, json.dumps(data, indent=2) + "\n")


def job_folders(out_dir: Path) -> list[tuple[Path, dict]]:
    """Existing job folders with their run.json."""
    found = []
    for folder in sorted(out_dir.iterdir()) if out_dir.exists() else []:
        meta = read_json(folder / JOB_META) if folder.is_dir() else None
        if meta and meta.get("kind") == JOB_KIND and meta.get("schema") == SCHEMA:
            found.append((folder, meta))
    return found


def job_identity(meta: dict) -> tuple:
    """What makes a job the same job: synthetase, substrate, oligomeric state, substrate form and the recycling steps (None = the
    Boltz default; older run.json files have none). The synthetase is its
    name: the ids in an older folder's run.json can point at
    other synthetases (the database was renumbered once)."""
    return (meta["synthetase_name"], meta["substrate_id"], meta["oligomeric_state"], meta["substrate_form"], meta.get("recycling_steps"))


def remove_interrupted_writes(out_dir: Path) -> None:
    """Delete the temporary folders of an interrupted earlier run."""
    for leftover in out_dir.glob(".tmp-*"):
        shutil.rmtree(leftover, ignore_errors=True)


def write_job(out_dir: Path, job_id: str, yaml_text: str, meta: dict) -> None:
    job_id = safe_name(job_id, "job name")
    tmp = out_dir / f".tmp-{job_id}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    _write_lf(tmp / meta["input_yaml"], yaml_text)
    _write_json_lf(tmp / JOB_META, meta)
    tmp.rename(out_dir / job_id)


def write_manifest(out_dir: Path, settings: Settings) -> int:
    """List all job folders (with their seeds) in manifest.json. Returns the number of jobs."""
    jobs = [
        {
            "id": meta["id"],
            "synthetase_id": meta["synthetase_id"],
            "substrate_id": meta["substrate_id"],
            "predictions": meta["predictions"],
            # the runners take one seed of every job per round, so they need them at hand; a job that was written again
            # because predictions were missing lists only those seeds (its run.json keeps all the registered ones)
            "seeds": meta.get("seeds_to_run") or meta["seeds"],
        }
        for _, meta in job_folders(out_dir)
    ]
    jobs.sort(key=lambda j: j["id"])
    _write_json_lf(
        out_dir / MANIFEST,
        {"schema": SCHEMA, "generated_at": now(), "settings": asdict(settings), "n_jobs": len(jobs), "jobs": jobs},
    )
    return len(jobs)


def copy_runner_files(out_dir: Path) -> None:
    for name in ("runner.py", "submit_runner.sbatch", "README.txt"):
        _copy_runner_file(out_dir, name)
    if not (out_dir / "environment.sh").exists():  # the user edits this one: never overwrite
        _copy_runner_file(out_dir, "environment.sh")


def _copy_runner_file(out_dir: Path, name: str) -> None:
    source = (RUNNER_SOURCES / name).read_bytes().replace(b"\r\n", b"\n")  # scripts must have LF
    (out_dir / name).write_bytes(source)
