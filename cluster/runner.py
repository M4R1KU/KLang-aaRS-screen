#!/usr/bin/env python3
"""Runner for the Boltz screen on the Euler cluster (Slurm). Standard library only.

Many runners (Slurm jobs) work through the same list of jobs at the same time.
They never talk to each other; they coordinate through one file in the working folder:

    $HOME/aaRS_screen/            working folder (HOME_DIR)
        <job>/                    one folder per job with its configuration: READ ONLY
        manifest.json             the jobs, in the order they are taken (written when the jobs are created)
        claims.json               who has claimed / finished which job (written by the runners)
        claims.lock               held while one runner reads or writes claims.json

    $SCRATCH/aaRS_screen/<job>/   seed-<seed>/ per prediction (Boltz output and boltz.log), plus result.json

The unit of work is one prediction: one seed of one job (a job is a synthetase / substrate pair; its
seeds are in the job's run.json and the manifest; every prediction is independent and has one diffusion
sample). The predictions are taken in rounds: round 1 is the first seed of every job, round 2 the second
seed of every job, and so on. So every pair has one structure before any pair gets a second one.

A runner takes the next prediction like this: it locks claims.json, picks the first prediction in that order
that is not done, not claimed by someone else and has not failed too often, records its claim ("<job>#<seed>"),
and unlocks. Only then it runs Boltz. A claim is therefore exclusive: while it exists, no other runner
takes that prediction. A prediction whose output already exists is marked done and skipped. A claim that
has not been renewed for the claim TTL (the runner died) counts as abandoned and as one failed attempt.
Several runners can work on different seeds of the same job; the job's result.json is updated under a lock
of its own (result.lock in the job's scratch folder).

MSA: the jobs use the cached MSAs in <HOME_DIR>/msa/. The runner never falls back to the MSA server:
a job whose MSA file is not there is skipped before one of its predictions is claimed and marked failed
(all its seeds at once; the reason is in claims.json and in --status); after copying the missing files,
`--reset-failed` makes those jobs available again. (Jobs that were made for the MSA server, --missing-msa server, ask it once: the other
predictions of the job reuse the MSA the first one fetched.)

A runner keeps taking predictions until MAX_RUNTIME (default 23 h) has passed or none is available.
After the runtime limit it takes no new prediction, finishes the one it is working on, and, if predictions
are left, submits a new copy of itself with sbatch and exits. If none is available it exits without
submitting. As a safety net against Slurm's time limit, HARD_STOP (default 23 h 45 min) keeps it from
starting a prediction after that time (the prediction stays available, which is no failed attempt).
Stopping a runner (scancel) releases its claim and does not submit a follow-up.

The lock is a file created with O_EXCL (atomic on NFS and on local disks, and independent
of lock daemons, unlike flock); a lock older than LOCK_STALE_AFTER is taken over, in case
a runner was killed while holding it. claims.json is rewritten in place under the lock
(readers revalidate on open, which keeps NFS caches consistent) after a copy to claims.json.bak.

Usage:
    python runner.py                 take jobs (this is what submit_runner.sbatch does)
    python runner.py --status        show how far the screen is, per round (and why predictions failed)
    python runner.py --list-failed   list the failed predictions / jobs: reason, Slurm job, node, runner log
    python runner.py --reset-failed  make failed predictions / jobs available again
    python runner.py --reset-failed --clean  ... and delete what they left in scratch (seed folder, run record, failure entry)
See README.txt for the whole workflow.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shlex
import shutil
import signal
import socket
import subprocess
import re
import sys
import threading
import time
import uuid
from importlib.util import find_spec
from pathlib import Path

STATE_NAME = "claims.json"
LOCK_NAME = "claims.lock"
MANIFEST_NAME = "manifest.json"
JOB_META = "run.json"
HOST = socket.gethostname()
LINE_END = re.compile(rb"[\r\n]")


SLURM_KEYS = (
    "SLURM_JOB_ID", "SLURM_JOB_NAME", "SLURM_JOB_PARTITION", "SLURM_JOB_NODELIST", "SLURMD_NODENAME",
    "SLURM_CLUSTER_NAME", "SLURM_JOB_ACCOUNT", "SLURM_JOB_GPUS", "SLURM_GPUS_ON_NODE", "SLURM_CPUS_PER_TASK",
    "SLURM_MEM_PER_CPU", "SLURM_SUBMIT_HOST", "SLURM_ARRAY_JOB_ID", "SLURM_ARRAY_TASK_ID",
)


def slurm_info() -> dict:
    """Where this runner runs: the Slurm job, its node and partition, and its log file (kept with failures)."""
    info = {key: os.environ[key] for key in SLURM_KEYS if key in os.environ}
    info.setdefault("SLURM_JOB_ID", "local")  # not running under Slurm
    info["host"] = HOST
    info["pid"] = str(os.getpid())
    if os.environ.get("AARS_RUNNER_LOG"):  # set by submit_runner.sbatch
        info["log_file"] = os.environ["AARS_RUNNER_LOG"]
    return info


def log(message: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}", flush=True)


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def copy_with_timestamps(stream, log_file, progress_interval: float = 10.0) -> None:
    """Copy the output of a subprocess (a binary pipe; same function as core.background.copy_with_timestamps, the runner cannot import the project) into `log_file`, every line prefixed with the time it arrived.

    Progress bars (tqdm) redraw one line with carriage returns. Those redraws are written at most every
    `progress_interval` seconds; the latest one is written when the line ends or the output stops, so a bar
    does not fill the log with thousands of lines."""
    buffer = b""
    pending = None  # (time received, text) of the latest redraw that has not been written yet
    last_progress = 0.0

    def write(stamp: float, text: bytes) -> None:
        log_file.write(time.strftime("[%Y-%m-%d %H:%M:%S] ", time.localtime(stamp)).encode("ascii") + text + b"\n")
        log_file.flush()

    while True:
        chunk = stream.read1(65536)
        if not chunk:
            break
        buffer += chunk
        while True:
            match = LINE_END.search(buffer)
            if match is None:
                break
            text, ender = buffer[: match.start()], match.group()
            buffer = buffer[match.end():]
            received = time.time()
            if ender == b"\r":  # a redraw, or the first half of a Windows line ending
                if text:
                    pending = (received, text)
                    if time.monotonic() - last_progress >= progress_interval:
                        write(*pending)
                        pending, last_progress = None, time.monotonic()
            else:
                if pending is not None:
                    write(*pending)
                    pending, last_progress = None, time.monotonic()
                if text:
                    write(received, text)
    if pending is not None:
        write(*pending)
    if buffer.strip():
        write(time.time(), buffer)


# ---------------------------------------------------------------------------
# Locking and the shared state file
# ---------------------------------------------------------------------------


class LockTimeout(Exception):
    pass


class StateCorrupt(Exception):
    pass


class StateLock:
    """Exclusive lock: a lock file that exists exactly while somebody holds the lock."""

    def __init__(self, path: Path, timeout: float = 600.0, stale_after: float = 300.0):
        self.path = path
        self.timeout = timeout
        self.stale_after = stale_after
        self.token = f"{HOST}:{os.getpid()}:{uuid.uuid4().hex}"

    def __enter__(self) -> "StateLock":
        deadline = time.time() + self.timeout
        while True:
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                self._take_over_if_stale()
                if time.time() > deadline:
                    raise LockTimeout(f"could not get {self.path} within {self.timeout:.0f} s")
                time.sleep(random.uniform(0.05, 0.25))
                continue
            with os.fdopen(fd, "w") as handle:
                handle.write(self.token)
            return self

    def __exit__(self, *exc) -> None:
        try:
            if self.path.read_text() == self.token:  # not taken over in the meantime
                self.path.unlink()
        except OSError:
            pass

    def _take_over_if_stale(self) -> None:
        try:
            age = time.time() - os.stat(str(self.path)).st_mtime
        except FileNotFoundError:
            return
        if age > self.stale_after:
            aside = self.path.with_name(f"{self.path.name}.stale.{uuid.uuid4().hex}")
            try:
                os.rename(str(self.path), str(aside))
                os.unlink(str(aside))
                log(f"removed a lock that was {age:.0f} s old (its holder probably died)")
            except OSError:
                pass


def empty_state() -> dict:
    return {"version": 1, "claims": {}, "done": {}, "attempts": {}}


def load_state(path: Path):
    """(state, main file usable). Only call while holding the lock."""
    backup = path.with_name(path.name + ".bak")
    main_exists = path.exists()
    for candidate in (path, backup):
        try:
            text = candidate.read_text()
        except FileNotFoundError:
            continue
        try:
            state = json.loads(text)
        except ValueError:
            log(f"WARNING: {candidate.name} is not valid JSON")
            continue
        if candidate is backup:
            log("WARNING: using claims.json.bak because claims.json could not be read")
        return state, candidate is path
    if main_exists:
        raise StateCorrupt(f"{path} and its backup are unreadable; fix or remove them (all claims are lost)")
    return empty_state(), True


def save_state(path: Path, state: dict, main_usable: bool) -> None:
    if main_usable and path.exists():  # keep the last good version
        try:
            shutil.copyfile(str(path), str(path.with_name(path.name + ".bak")))
        except OSError:
            pass
    with open(str(path), "w") as handle:
        json.dump(state, handle, separators=(",", ":"))
        handle.flush()
        os.fsync(handle.fileno())


def owner_of(record: dict) -> str:
    """'<Slurm job>@<host>:<pid>' of the runner a claim or failure belongs to."""
    slurm = record.get("slurm") or {}
    return f"{slurm.get('SLURM_JOB_ID', '?')}@{slurm.get('host', '?')}:{slurm.get('pid', '?')}"


TASK_SEP = "#"


def task_id(job_id: str, seed) -> str:
    """The unit of work and of claiming: one prediction (one seed) of one job."""
    return f"{job_id}{TASK_SEP}{seed}"


def job_of(key: str) -> str:
    """The job of a task id (a job id itself is returned unchanged)."""
    return key.rsplit(TASK_SEP, 1)[0]


class Coordinator:
    """All reads and writes of the shared state, each under the lock.

    The state is keyed by task id ("<job>#<seed>"). Only a job that is blocked before it starts (its MSA is
    missing: none of its seeds can run) is keyed by the job id."""

    def __init__(self, home: Path, claim_ttl: float, max_attempts: int, lock_stale_after: float = 300.0):
        self.home = home
        self.state_path = home / STATE_NAME
        self.lock_path = home / LOCK_NAME
        self.claim_ttl = claim_ttl
        self.max_attempts = max_attempts
        self.lock_stale_after = lock_stale_after
        self.token = uuid.uuid4().hex  # identifies our claims
        self.slurm = slurm_info()  # stored with every claim and every failure
        self.blocked = []  # (job, reason) of jobs marked failed before they started, since the last check
        self._dirty = False  # a scan released an abandoned claim, so the state must be saved

    def _locked(self) -> StateLock:
        return StateLock(self.lock_path, stale_after=self.lock_stale_after)

    def _job_failed(self, state: dict, job_id: str) -> bool:
        """The whole job is given up: it was blocked before it started."""
        return state["attempts"].get(job_id, {"count": 0})["count"] >= self.max_attempts

    def _expire(self, state: dict, key: str, claim: dict) -> None:
        """An abandoned claim (its runner stopped without finishing) counts as one failed attempt."""
        entry = state["attempts"].get(key, {"count": 0})
        state["attempts"][key] = {
            "count": entry["count"] + 1,
            "last_error": f"claim by {owner_of(claim)} expired (the runner stopped)",
            "last_at": now_iso(),
            "slurm": claim.get("slurm"),  # the failure is the dead runner's: its Slurm job
        }
        del state["claims"][key]
        self._dirty = True

    def _eligible(self, state: dict, task: str, now: float) -> bool:
        job_id = job_of(task)
        if task in state["done"] or self._job_failed(state, job_id):
            return False
        claim = state["claims"].get(task)
        if claim is not None:
            if now - claim["heartbeat"] <= self.claim_ttl:
                return False  # somebody is working on it
            self._expire(state, task, claim)
        return (
            not self._job_failed(state, job_id)
            and state["attempts"].get(task, {"count": 0})["count"] < self.max_attempts
        )

    def claim_next(self, tasks, inspect):
        """Claim the next free task (a prediction; `tasks` are in the order they are taken).

        `inspect(task)` returns ("done", None) if its output is already there, ("blocked", message) if its
        job cannot be run at all (the job is marked failed right away, without being claimed or retried), or
        ("ok", None). Returns (task, attempt number) or None when no task is available."""
        with self._locked():
            state, usable = load_state(self.state_path)
            now = time.time()
            self._dirty = False
            changed = False
            chosen = None
            for task in tasks:
                if not self._eligible(state, task, now):
                    continue
                kind, message = inspect(task)
                if kind == "done":
                    state["done"][task] = now_iso()  # output complete, nobody recorded it
                    changed = True
                    continue
                if kind == "blocked":
                    job_id = job_of(task)
                    state["attempts"][job_id] = {  # keyed by the job: none of its seeds can run
                        "count": self.max_attempts,  # no point in trying again
                        "last_error": message,
                        "last_at": now_iso(),
                        "skipped_before_start": True,
                        "slurm": self.slurm,
                    }
                    self.blocked.append((job_id, message))
                    changed = True
                    log(f"{job_id}: skipped and marked failed: {message}")
                    continue
                attempt = state["attempts"].get(task, {"count": 0})["count"] + 1
                state["claims"][task] = {
                    "token": self.token,
                    "slurm": self.slurm,
                    "claimed_at": now_iso(),
                    "heartbeat": now,
                    "attempt": attempt,
                }
                chosen = (task, attempt)
                changed = True
                break
            if changed or self._dirty or not self.state_path.exists():
                save_state(self.state_path, state, usable)
            return chosen

    def heartbeat(self, task: str) -> None:
        with self._locked():
            state, usable = load_state(self.state_path)
            claim = state["claims"].get(task)
            if claim is not None and claim["token"] == self.token:
                claim["heartbeat"] = time.time()
                save_state(self.state_path, state, usable)

    def finish(self, task: str, outcome: str, error: str = "") -> None:
        """outcome: 'done', 'failed' (counts as an attempt) or 'released' (interrupted, does not count)."""
        with self._locked():
            state, usable = load_state(self.state_path)
            claim = state["claims"].get(task)
            if claim is None or claim["token"] != self.token:
                log(f"note: the claim on {task} was no longer ours when it finished")
                if outcome == "done":
                    state["done"].setdefault(task, now_iso())
            else:
                del state["claims"][task]
                if outcome == "done":
                    state["done"][task] = now_iso()
                elif outcome == "failed":
                    entry = state["attempts"].get(task, {"count": 0})
                    state["attempts"][task] = {
                        "count": entry["count"] + 1,
                        "last_error": error[-500:],
                        "last_at": now_iso(),
                        "slurm": self.slurm,
                    }
            save_state(self.state_path, state, usable)

    def available(self, tasks) -> int:
        """Tasks that could be taken right now (not done, not claimed, not failed too often)."""
        with self._locked():
            state, usable = load_state(self.state_path)
            now = time.time()
            count = sum(1 for task in tasks if self._eligible(state, task, now))
            save_state(self.state_path, state, usable)  # _eligible may have released abandoned claims
            return count

    @staticmethod
    def _keys(tasks) -> set:
        tasks = list(tasks)
        return set(tasks) | {job_of(task) for task in tasks}

    def reset_failed(self, tasks, clean=None) -> int:
        """Make the failed tasks and blocked jobs available again (e.g. after the missing files were copied).

        `clean(key)`, if given, is called for each of them first (while the lock is held, so no runner can take the task
        in between) to remove its output; it gets the task key ("<job>#<seed>", or a job name for a blocked job)."""
        with self._locked():
            state, usable = load_state(self.state_path)
            known = self._keys(tasks)
            failed = [
                key for key, entry in state["attempts"].items()
                if entry["count"] >= self.max_attempts and key not in state["done"] and key in known
            ]
            for key in failed:
                if clean is not None:
                    clean(key)
                del state["attempts"][key]
            if failed:
                save_state(self.state_path, state, usable)
            return len(failed)

    def failed_jobs(self, tasks) -> list:
        """(task or job, attempts entry) of what failed, with the Slurm information stored with the failure.

        A key without '#' is a job that was blocked before it started (all its seeds)."""
        with self._locked():
            state, _ = load_state(self.state_path)
        known = self._keys(tasks)
        return [
            (key, entry)
            for key, entry in sorted(state["attempts"].items())
            if entry["count"] >= self.max_attempts and key not in state["done"] and key in known
        ]

    def status(self, tasks, round_of=None) -> dict:
        """Counts of the tasks (predictions) by state; `round_of` maps a task to its round (0 = first)."""
        with self._locked():
            state, _ = load_state(self.state_path)
        now = time.time()
        tasks = list(tasks)

        def state_of(task: str):
            job_id = job_of(task)
            if task in state["done"]:
                return "done", None
            failed_key = next((k for k in (job_id, task) if state["attempts"].get(k, {"count": 0})["count"] >= self.max_attempts), None)
            if failed_key:
                return "failed", failed_key
            claim = state["claims"].get(task)
            if claim is not None:
                return ("running" if now - claim["heartbeat"] <= self.claim_ttl else "abandoned"), task
            return "waiting", None

        states = {task: state_of(task) for task in tasks}
        counts = {kind: sum(1 for s, _ in states.values() if s == kind) for kind in ("done", "running", "abandoned", "failed", "waiting")}
        fresh = {key for task, (s, key) in states.items() if s == "running"}
        reasons = {}
        for s, key in states.values():
            if s == "failed":
                text = state["attempts"][key]["last_error"][:100]
                reasons[text] = reasons.get(text, 0) + 1
        rounds = {}
        for task in tasks:
            index = (round_of or {}).get(task)
            if index is not None:
                done, total = rounds.get(index, (0, 0))
                rounds[index] = (done + (states[task][0] == "done"), total + 1)
        return {
            "jobs": len({job_of(task) for task in tasks}),
            "predictions (tasks)": len(tasks),
            "done": counts["done"],
            "running (fresh claims)": counts["running"],
            "abandoned claims": counts["abandoned"],
            "failed (max attempts)": counts["failed"],
            "waiting": counts["waiting"],
            "runners": sorted({owner_of(state["claims"][key]) for key in fresh}),
            "_rounds": [rounds[index] for index in sorted(rounds)],
            "_reasons": dict(sorted(reasons.items())),
        }


# ---------------------------------------------------------------------------
# Running one prediction
# ---------------------------------------------------------------------------

STOP = False
CURRENT_PROCESS = None


def _on_signal(signum, _frame) -> None:
    global STOP
    STOP = True
    log(f"received signal {signum}: stopping after cleaning up")
    if CURRENT_PROCESS is not None and CURRENT_PROCESS.poll() is None:
        CURRENT_PROCESS.terminate()


def count_predictions(job_scratch: Path) -> int:
    if not job_scratch.is_dir():
        return 0
    return sum(1 for pattern in ("*_model_*.cif", "*_model_*.pdb") for _ in job_scratch.rglob(pattern))


UNTRUSTED_STATUSES = ("failed", "interrupted")  # run records whose output is not to be taken as the prediction


def run_record(job_scratch: Path, seed: int):
    """The entry of this seed in the job's result.json ("runs"), or None (no file, or no entry)."""
    try:
        result = json.loads((job_scratch / "result.json").read_text())
    except (OSError, ValueError):
        return None
    return (result.get("runs") or {}).get(str(seed))


def prediction_is_there(job_scratch: Path, seed: int) -> bool:
    """True when the seed has a prediction that the runner can count as done without running Boltz again.

    A structure without a run record counts (copied by hand, or the record is lost). A structure that the runner itself
    recorded as failed or interrupted does not: Boltz can write the structure and then exit with an error (e.g. in the
    affinity step), and the rule for a finished run is exit code 0 and a structure, so such a seed is run again
    (its folder has boltz_results*, so Boltz gets --override and replaces the output)."""
    if count_predictions(job_scratch / f"seed-{seed}") < 1:
        return False
    record = run_record(job_scratch, seed)
    return record is None or record.get("status") not in UNTRUSTED_STATUSES


def clean_failed_output(scratch: Path, key: str, info: dict) -> str:
    """Remove the output of one failed prediction (a task key "<job>#<seed>") or of a job that was blocked before it
    started (a key without '#'): the seed-<seed> folder in scratch (Boltz output and boltz.log) and the seed's run record and failure
    entry in the job's result.json (a blocked job: its failure entry). Returns a line that says what was done."""
    if key not in info:  # a blocked job: nothing ran, so there is no folder; only the entry in result.json
        job_id, seed = key, None
    else:
        job_id, seed = info[key]
    job_scratch = scratch / job_id
    label = key if seed is not None else f"{job_id} (all seeds)"
    if not (job_scratch / "result.json").is_file() and not job_scratch.is_dir():
        return f"{label}: nothing in scratch to clean"
    removed = ""
    if seed is not None:
        seed_dir = job_scratch / f"seed-{seed}"
        try:
            seed_dir.resolve().relative_to(scratch.resolve())  # never delete outside the scratch folder
        except ValueError:
            return f"{label}: NOT cleaned, {seed_dir} is outside the scratch folder"
        if seed_dir.is_dir():
            files = [p for p in seed_dir.rglob("*") if p.is_file()]
            size = sum(p.stat().st_size for p in files)
            had_structure = count_predictions(seed_dir) >= 1
            shutil.rmtree(seed_dir)
            removed = f"removed {seed_dir.name} ({len(files)} file(s), {size / 1e6:.1f} MB" + (", with a structure of the failed run" if had_structure else "") + ")"
        else:
            removed = f"no {seed_dir.name} folder"

    def apply(result):
        if seed is not None:
            result.get("runs", {}).pop(str(seed), None)
        result["claims"] = [c for c in result.get("claims", []) if c.get("seed") != seed or seed is None]
        result["failures"] = [f for f in result.get("failures", []) if f.get("seed") != seed]

    if (job_scratch / "result.json").is_file():
        update_result(job_scratch, job_id, apply)
        removed += ("; " if removed else "") + "removed its entries from result.json"
    return f"{label}: {removed or 'nothing to remove'}"


def read_config(home: Path, job_id: str) -> dict:
    return json.loads((home / job_id / JOB_META).read_text())


def boltz_command(boltz: str, yaml_path: Path, seed_dir: Path, boltz_args, seed: int, override: bool):
    command = [boltz, "predict", str(yaml_path), "--out_dir", str(seed_dir), *boltz_args, "--seed", str(seed)]
    if override:  # partial output of an earlier attempt would otherwise be kept as it is
        command.append("--override")
    if find_spec("cuequivariance_torch") is None:
        command.append("--no_kernels")
    command += shlex.split(os.environ.get("AARS_BOLTZ_ARGS", ""))
    return command


def yaml_with_msa(text: str, msa_ref):
    """The job's input with its MSA line replaced by `msa_ref`, removed (None), or added after the protein sequence."""
    out = []
    seen = False
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("msa:") and not seen:
            seen = True
            if msa_ref is not None:
                out.append(f'{line[:len(line) - len(stripped)]}msa: {json.dumps(msa_ref)}')
            continue
        out.append(line)
    if msa_ref is not None and not seen:
        for index, line in enumerate(out):
            if line.lstrip().startswith("sequence:"):  # the first one is the protein's
                out.insert(index + 1, f'{line[:len(line) - len(line.lstrip())]}msa: {json.dumps(msa_ref)}')
                break
    return "\n".join(out) + "\n"


FETCHED_MSA = "msa/fetched.csv"  # the MSA the server gave for the first prediction of a job, reused for the others


def find_fetched_msa(seed_dir: Path):
    files = sorted(seed_dir.glob("boltz_results_*/msa/*.csv"))
    return files[0] if files else None


def update_result(job_scratch: Path, job_id: str, apply, expected=None, failed_now: bool = False, seeds=None) -> None:
    """Change the job's result.json. Several runners work on different seeds of one job, so the file is
    read, changed and written under a lock of its own (result.lock in the job's scratch folder).

    "claims" holds the failed attempts of seeds that will be tried again; "failures" the seeds that were given
    up (all their attempts). Once every seed in `seeds` has a prediction or is given up, "claims" is emptied."""
    try:
        job_scratch.mkdir(parents=True, exist_ok=True)
        with StateLock(job_scratch / "result.lock", timeout=120.0, stale_after=120.0):
            try:
                result = json.loads((job_scratch / "result.json").read_text())
            except (OSError, ValueError):
                result = {"id": job_id, "runs": {}, "claims": []}
            result.setdefault("runs", {})
            if expected is not None:
                result["predictions"] = expected
            apply(result)
            failed_seeds = {f.get("seed") for f in result.get("failures", [])}
            if seeds is not None and all(
                seed in failed_seeds or count_predictions(job_scratch / f"seed-{seed}") >= 1 for seed in seeds
            ):
                result["claims"] = []  # every seed has been tried: nothing is pending
            # a structure that its own run record calls failed or interrupted is not a prediction (see prediction_is_there)
            done = count_predictions(job_scratch) - sum(
                count_predictions(job_scratch / f"seed-{seed}")
                for seed, run in result["runs"].items() if run.get("status") in UNTRUSTED_STATUSES
            )
            result["predictions_done"] = done
            wanted = result.get("predictions")
            failed_seed = any(run.get("status") == "failed" for run in result["runs"].values())
            result["status"] = (
                "finished" if wanted is not None and done >= wanted
                else "failed" if failed_seed or failed_now
                else "partial"
            )
            tmp = job_scratch / f"result.json.{uuid.uuid4().hex}.tmp"
            tmp.write_text(json.dumps(result, indent=2))
            os.replace(str(tmp), str(job_scratch / "result.json"))
    except (OSError, LockTimeout) as exc:
        log(f"WARNING: could not write result.json for {job_id}: {exc}")


def write_blocked_results(coordinator: Coordinator, scratch: Path) -> None:
    """A result.json (with the Slurm information) for each job that was marked failed before it started."""
    for job_id, message in coordinator.blocked:
        def apply(result, message=message):
            failures = [f for f in result.get("failures", []) if f.get("seed") is not None]
            failures.append({  # none of the job's seeds can run (e.g. its MSA file is missing)
                "seed": None, "scope": "job (all seeds)", "attempts": 0, "skipped_before_start": True,
                "error": message, "failed_at": now_iso(), "slurm": coordinator.slurm, "history": [],
            })
            result["failures"] = failures
        update_result(scratch / job_id, job_id, apply, failed_now=True)
    coordinator.blocked.clear()


def run_task(args, coordinator: Coordinator, home: Path, scratch: Path, boltz: str, job_id: str, seed: int, attempt: int, hard_deadline=None):
    """Run one prediction (one seed of a claimed job) with `boltz predict`.

    Returns (outcome, number of Boltz runs started). Outcome: 'done' (the prediction is there),
    'failed' (the run failed; counts as an attempt) or 'released' (stopped, or the hard stop time
    (`hard_deadline`, epoch seconds) came before the run started: it stays available for another runner).

    MSA: the cached MSA of the job (home/msa/...) is used. A job made for the MSA server asks it once,
    and the other predictions of the job reuse that MSA."""
    global CURRENT_PROCESS
    task = task_id(job_id, seed)
    started = time.time()
    job_scratch = scratch / job_id
    seed_dir = job_scratch / f"seed-{seed}"
    ran = 0
    error = ""
    outcome = "failed"
    expected = None
    config_seeds = None
    record = None  # the entry of this seed in result.json["runs"]
    claim_record = {"seed": seed, "slurm": coordinator.slurm, "attempt": attempt, "started_at": now_iso()}
    try:
        config = read_config(home, job_id)
        expected = config["predictions"]
        config_seeds = config["seeds"]
        original_yaml = (home / job_id / config["input_yaml"]).read_text()
        server_mode = False  # the job was made for the MSA server (--missing-msa server)
        cached_msa = None  # the cached MSA is used where it is, in the working folder: it is not copied
        msa_ref = config.get("msa_file")
        if msa_ref:
            source = home / msa_ref
            if not source.is_file():  # normally found before the task is claimed (see check_task)
                raise FileNotFoundError(f"cached MSA {msa_ref} not found in {home}")
            cached_msa = source.resolve().as_posix()
        elif "--use_msa_server" in config["boltz_args"]:
            server_mode = True
        log(f"{task}: attempt {attempt}")
        if prediction_is_there(job_scratch, seed):
            outcome = "done"  # it exists already
        elif STOP:
            outcome, error = "released", "interrupted"
        elif hard_deadline is not None and time.time() >= hard_deadline:
            outcome, error = "released", "hard stop time reached"
        else:
            if count_predictions(seed_dir) >= 1:  # not counted as done above: the earlier run was recorded as failed / interrupted
                log(f"{task}: the earlier run was recorded as '{(run_record(job_scratch, seed) or {}).get('status')}' but left a structure; running it again")
            override = seed_dir.is_dir() and any(p.name.startswith("boltz_results") for p in seed_dir.iterdir())
            seed_dir.mkdir(parents=True, exist_ok=True)
            boltz_args = list(config["boltz_args"])
            yaml_path = home / job_id / config["input_yaml"]  # the configuration is only read
            msa_used = config["msa"]
            fetch_msa = False
            # the input copy of a prediction lives in its own folder: other runners work on other seeds of the job
            if cached_msa:  # a copy of the input (in scratch) that names the MSA in the working folder
                yaml_path = seed_dir / config["input_yaml"]
                yaml_path.write_text(yaml_with_msa(original_yaml, cached_msa))
            if server_mode:
                reuse = (job_scratch / FETCHED_MSA).is_file()
                yaml_path = seed_dir / config["input_yaml"]
                yaml_path.write_text(yaml_with_msa(original_yaml, (job_scratch / FETCHED_MSA).as_posix() if reuse else None))
                boltz_args = [a for a in boltz_args if a != "--use_msa_server"]
                if reuse:
                    msa_used = "server (reused from this job's first prediction)"
                else:
                    boltz_args.append("--use_msa_server")
                    msa_used = "server"
                    fetch_msa = True
            command = boltz_command(boltz, yaml_path, seed_dir, boltz_args, seed, override)
            record = {"seed": seed, "attempt": attempt, "slurm": coordinator.slurm, "msa": msa_used, "started_at": now_iso(), "command": command}
            if cached_msa:
                record["msa_path"] = cached_msa
            with open(str(seed_dir / "boltz.log"), "ab") as log_file:
                CURRENT_PROCESS = subprocess.Popen(command, cwd=str(job_scratch), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                # Boltz's output goes through a thread that puts the time in front of every line
                pump = threading.Thread(target=copy_with_timestamps, args=(CURRENT_PROCESS.stdout, log_file), daemon=True)
                pump.start()
                ran += 1
                last_beat = time.time()
                while True:
                    try:
                        CURRENT_PROCESS.wait(timeout=1)  # returns at once when Boltz ends; the timeout is the heartbeat check
                        break
                    except subprocess.TimeoutExpired:
                        pass
                    if time.time() - last_beat >= args.heartbeat_seconds:
                        coordinator.heartbeat(task)
                        last_beat = time.time()
                exit_code = CURRENT_PROCESS.returncode
                pump.join(timeout=60)  # the rest of the output (could hang if Boltz left a child process holding the pipe)
            CURRENT_PROCESS = None
            predictions = count_predictions(seed_dir)
            record.update(exit_code=exit_code, predictions=predictions, finished_at=now_iso(),
                          duration_s=round(time.time() - started, 1))
            if STOP:
                record["status"] = "interrupted"
                outcome, error = "released", "interrupted"
            elif exit_code == 0 and predictions >= 1:
                record["status"] = "finished"
                outcome = "done"
                fetched = find_fetched_msa(seed_dir) if fetch_msa else None
                if fetched is not None:  # the server is asked once per job
                    (job_scratch / "msa").mkdir(parents=True, exist_ok=True)
                    tmp = job_scratch / "msa" / f"fetched.{uuid.uuid4().hex}.tmp"
                    shutil.copyfile(str(fetched), str(tmp))
                    os.replace(str(tmp), str(job_scratch / FETCHED_MSA))
            else:
                record["status"] = "failed"
                outcome = "failed"
                error = f"seed {seed}: Boltz exited with code {exit_code} and wrote {predictions} predictions"
            log(f"{task}: {record['status']} in {record['duration_s']} s (MSA: {msa_used})")
    except Exception as exc:  # anything unexpected for this task must not break the runner's bookkeeping
        outcome, error = "failed", f"{type(exc).__name__}: {exc}"
    finally:
        CURRENT_PROCESS = None
    claim_record.update(outcome=outcome, error=error or None, boltz_runs=ran, finished_at=now_iso(),
                        duration_s=round(time.time() - started, 1))

    def apply(result):
        if record is not None:
            result["runs"][str(seed)] = record
        claims = result.get("claims", [])
        failures = result.get("failures", [])
        if outcome == "done":
            # the prediction exists: its earlier failed attempts are history (the run record keeps the details)
            result["claims"] = [c for c in claims if c.get("seed") != seed]
            result["failures"] = [f for f in failures if f.get("seed") not in (seed, None)]
        elif outcome == "failed":
            history = [c for f in failures if f.get("seed") == seed for c in f.get("history", [])]
            history += [c for c in claims if c.get("seed") == seed] + [claim_record]
            claims = [c for c in claims if c.get("seed") != seed]
            failures = [f for f in failures if f.get("seed") != seed]
            if attempt >= args.max_attempts:  # given up: listed under failures, no longer a pending claim
                failures.append({
                    "seed": seed, "attempts": len(history), "error": error, "failed_at": claim_record["finished_at"],
                    "slurm": coordinator.slurm, "history": history,
                })
            else:  # will be tried again
                claims += history
            result["claims"], result["failures"] = claims, failures
        # 'released' (stopped before it ran): nothing to record, the seed is simply still open

    update_result(job_scratch, job_id, apply, expected=expected, failed_now=outcome == "failed", seeds=config_seeds)
    coordinator.finish(task, outcome, error)
    log(f"{task}: {outcome} ({ran} Boltz run(s))" + (f" - {error}" if error else ""))
    return outcome, ran


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


def resubmit(args, scratch: Path) -> bool:
    sbatch = os.environ.get("AARS_SBATCH_CMD") or shutil.which("sbatch")
    if not sbatch:
        log("ERROR: sbatch not found, cannot submit the next runner")
        return False
    # no --output: the script writes its own log into $SCRATCH/aaRS_screen/logs (see submit_runner.sbatch)
    command = [sbatch, "--parsable", *shlex.split(args.sbatch_args), args.sbatch_script]
    process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    if process.returncode != 0:
        log(f"ERROR: sbatch failed: {process.stderr.strip()}")
        return False
    log(f"submitted the next runner as Slurm job {process.stdout.strip()}")
    return True


def parse_args(argv=None):
    home_default = os.environ.get("AARS_HOME_DIR") or str(Path.home() / "aaRS_screen")
    scratch_env = os.environ.get("SCRATCH")
    scratch_default = os.environ.get("AARS_SCRATCH_DIR") or (str(Path(scratch_env) / "aaRS_screen") if scratch_env else None)
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--home-dir", default=home_default, help="working folder with the job configurations (default $HOME/aaRS_screen)")
    p.add_argument("--scratch-dir", default=scratch_default, help="where Boltz writes (default $SCRATCH/aaRS_screen)")
    p.add_argument("--max-runtime-minutes", type=float, default=1380, help="stop taking new predictions after this long (default 23 h; 0 = no limit); then submit the next runner if any are left")
    p.add_argument("--hard-stop-minutes", type=float, default=1425, help="do not start a prediction after this long (default 23 h 45 min; 0 = never)")
    p.add_argument("--claim-ttl-minutes", type=float, default=180, help="a claim not renewed for this long is abandoned")
    p.add_argument("--max-attempts", type=int, default=3, help="a prediction that failed this often is given up")
    p.add_argument("--heartbeat-seconds", type=float, default=300)
    p.add_argument("--lock-stale-seconds", type=float, default=300)
    p.add_argument("--no-resubmit", action="store_true", help="do not submit a follow-up runner")
    p.add_argument("--sbatch-script", help="script submitted for the next runner (default <home-dir>/submit_runner.sbatch)")
    p.add_argument("--sbatch-args", default="", help="extra arguments for sbatch when resubmitting")
    p.add_argument("--boltz-cmd", default=os.environ.get("AARS_BOLTZ_CMD"), help="the boltz executable (default: on PATH)")
    p.add_argument("--status", action="store_true", help="show the progress of the screen and exit")
    p.add_argument("--list-failed", action="store_true", help="list the failed predictions / jobs with their reason and Slurm job, node and log, and exit")
    p.add_argument("--reset-failed", action="store_true", help="make failed predictions / jobs available again and exit (e.g. after copying missing MSAs)")
    p.add_argument("--clean", action="store_true", help="with --reset-failed: also delete the output of the failed predictions (their seed-<seed> folder in scratch, with boltz.log, and their run record and failure entry in result.json) so they start from nothing")
    args = p.parse_args(argv)
    if args.clean and not args.reset_failed:
        p.error("--clean only works together with --reset-failed")
    if not args.scratch_dir:
        p.error("SCRATCH is not set; give --scratch-dir")
    if not args.sbatch_script:
        args.sbatch_script = str(Path(args.home_dir) / "submit_runner.sbatch")
    return args


def build_tasks(home: Path, manifest: dict):
    """The predictions to make, in the order they are taken.

    One task is one prediction: one seed of one job. Round 1 holds the first seed of every job, round 2 the
    second seed of every job, and so on, so every pair has one structure before any pair gets a second.
    Returns (task ids in order, {task: (job, seed)}, {task: round index})."""
    seeds_by_job = {}
    for entry in manifest["jobs"]:
        seeds_by_job[entry["id"]] = list(entry["seeds"])
    order, info, round_of = [], {}, {}
    for index in range(max((len(seeds) for seeds in seeds_by_job.values()), default=0)):
        for job_id, seeds in seeds_by_job.items():
            if index < len(seeds):
                task = task_id(job_id, seeds[index])
                order.append(task)
                info[task] = (job_id, seeds[index])
                round_of[task] = index
    return order, info, round_of


def main(argv=None) -> int:
    args = parse_args(argv)
    home, scratch = Path(args.home_dir), Path(args.scratch_dir)
    manifest = json.loads((home / MANIFEST_NAME).read_text())
    tasks, info, round_of = build_tasks(home, manifest)
    coordinator = Coordinator(home, args.claim_ttl_minutes * 60, args.max_attempts, args.lock_stale_seconds)

    if args.status:
        status = coordinator.status(tasks, round_of)
        rounds, reasons = status.pop("_rounds"), status.pop("_reasons")
        for key, value in status.items():
            print(f"{key:24} {value}")
        for index, (done, total) in enumerate(rounds):
            print(f"  round {index + 1}: {done} of {total} predictions done")
        for reason, count in reasons.items():
            print(f"  {count:6} failed: {reason}")
        return 0
    if args.list_failed:
        failed = coordinator.failed_jobs(tasks)
        for key, entry in failed:
            slurm = entry.get("slurm") or {}
            what = key if TASK_SEP in key else f"{key} (all seeds)"
            print(f"{what}\n    {entry.get('last_at', '?')}  attempts: {entry['count']}  Slurm job: {slurm.get('SLURM_JOB_ID', '?')}"
                  f"  node: {slurm.get('SLURMD_NODENAME') or slurm.get('host', '?')}  partition: {slurm.get('SLURM_JOB_PARTITION', '?')}"
                  f"\n    log: {slurm.get('log_file', '?')}\n    reason: {entry.get('last_error', '?')}")
        print(f"{len(failed)} failed prediction(s) or job(s)")
        return 0
    if args.reset_failed:
        cleaned: list[str] = []
        n_reset = coordinator.reset_failed(tasks, clean=(lambda key: cleaned.append(clean_failed_output(scratch, key, info))) if args.clean else None)
        print(f"{n_reset} failed prediction(s) or job(s) are available again")
        for line in cleaned:
            print(f"  {line}")
        return 0

    boltz = args.boltz_cmd or shutil.which("boltz")
    if not boltz:
        log("ERROR: the boltz executable was not found (activate the conda environment, see environment.sh)")
        return 2
    scratch.mkdir(parents=True, exist_ok=True)
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, _on_signal)

    configs = {}

    def check_task(task: str):
        """Before a prediction is claimed: there already, impossible to run (its job), or fine."""
        job_id, seed = info[task]
        try:
            if prediction_is_there(scratch / job_id, seed):
                return "done", None
            if job_id not in configs:
                configs[job_id] = read_config(home, job_id)
            msa_ref = configs[job_id].get("msa_file")
            if msa_ref and not (home / msa_ref).is_file():
                return "blocked", f"cached MSA {msa_ref} not found in {home / 'msa'}"
        except (OSError, ValueError, KeyError) as exc:
            return "blocked", f"cannot read the job configuration: {exc}"
        return "ok", None

    started = time.time()
    performed = 0
    reason = "no job available"
    soft_deadline = started + args.max_runtime_minutes * 60 if args.max_runtime_minutes else None
    hard_deadline = started + args.hard_stop_minutes * 60 if args.hard_stop_minutes else None
    limit_text = f"{args.max_runtime_minutes / 60:.2f} h" if soft_deadline else "no time limit"
    log(f"runner {owner_of({'slurm': coordinator.slurm})}: {len(set(job for job, _ in info.values()))} jobs, {len(tasks)} predictions "
        f"in the manifest; takes predictions round by round until {limit_text} have passed or none are left")
    while True:
        if STOP:
            reason = "stopped"
            break
        now_ = time.time()
        if (soft_deadline and now_ >= soft_deadline) or (hard_deadline and now_ >= hard_deadline):
            reason = "runtime limit"
            break
        claim = coordinator.claim_next(tasks, check_task)
        write_blocked_results(coordinator, scratch)
        if claim is None:
            reason = "no job available"
            break
        job_id, seed = info[claim[0]]
        log(f"{claim[0]}: claimed (round {round_of[claim[0]] + 1})")
        _, ran = run_task(args, coordinator, home, scratch, boltz, job_id, seed, claim[1], hard_deadline)
        performed += ran

    log(f"{performed} Boltz run(s) done by this runner ({reason})")
    if reason == "runtime limit" and not args.no_resubmit:
        if coordinator.available(tasks) > 0:
            return 0 if resubmit(args, scratch) else 3
        log("no prediction left to take: not submitting another runner")
    return 0


if __name__ == "__main__":
    sys.exit(main())
