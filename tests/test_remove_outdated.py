"""Removing the outdated Boltz jobs (core/boltz/outdated_jobs.py, scripts/remove_outdated_jobs.py, the admin task): the jobs, everything that hangs
on them (chains, predictions, structures, affinities, structure metrics, pair metrics, dashboard rows), their structure files and the folders left
empty go; a job whose pair has no current job with predictions stays unless asked; a file a remaining structure also points to stays; a dry run changes
nothing; the filters (campaign, reason) work. AARS_DB_PATH = scratch copy of the test fixture. Usage: test_remove_outdated.py <work dir>"""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

from _helpers import FIXTURE_STRUCTURES, ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
os.chdir(ROOT)

from sqlalchemy import func, select, text, update  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from core.admin.tasks import TASKS  # noqa: E402
from core.boltz.outdated_jobs import OutdatedJobsError, remove_outdated_jobs  # noqa: E402
from core.db import engine  # noqa: E402
from core.models import (  # noqa: E402
    BoltzCampaign, BoltzChain, BoltzJob, BoltzPairMetricStructure, BoltzPairSummary, BoltzPairSummaryPrediction, BoltzPrediction, BoltzStructure, BoltzStructureMetric,
)
from core.dashboard.data import read_jobs  # noqa: E402

shutil.rmtree(WORK, ignore_errors=True)
store = WORK / "structs"
shutil.copytree(FIXTURE_STRUCTURES, store)


def files_of(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


def count(s: Session, model, *where) -> int:
    return s.scalar(select(func.count()).select_from(model).where(*where)) or 0


REPLACED, UNREPLACED_A, UNREPLACED_B = 410, 399, 402  # a job made for 410's pair (below) replaces it; the other two pairs have no other job
REASON_D, REASON_SEQ = "the ligand structure was the D enantiomer (test)", "protein sequence differs from the master data (test)"

with Session(engine) as s:
    s.execute(update(BoltzJob).values(outdated_reason=None))
    s.get(BoltzJob, REPLACED).outdated_reason = REASON_D
    s.get(BoltzJob, UNREPLACED_A).outdated_reason = REASON_SEQ
    s.get(BoltzJob, UNREPLACED_B).outdated_reason = REASON_D
    # the replacement of REPLACED: a current job of the same pair with one finished prediction
    original = s.get(BoltzJob, REPLACED)
    clone = BoltzJob(**{c.name: getattr(original, c.name) for c in BoltzJob.__table__.columns if c.name not in ("id", "job_name", "outdated_reason", "imported_at")},
                     job_name=original.job_name + "__again")
    clone.predictions.append(BoltzPrediction(seed=1))
    s.add(clone)
    s.flush()
    clone_id = clone.id
    # a file a remaining structure also points to: an extra model of the replacement that uses the path of one of the removed job's structures
    doomed_structures = s.scalars(select(BoltzStructure).join(BoltzPrediction).where(BoltzPrediction.job_id == REPLACED).order_by(BoltzStructure.id)).all()
    shared_path = doomed_structures[0].structure_path
    s.add(BoltzStructure(prediction_id=clone.predictions[0].id, model_index=99, structure_path=shared_path, structure_sha256="x" * 64))
    s.commit()
    doomed_paths = {st.structure_path for st in doomed_structures}
    doomed_prediction_ids = list(s.scalars(select(BoltzPrediction.id).where(BoltzPrediction.job_id == REPLACED)))
    doomed_structure_ids = [st.id for st in doomed_structures]
    n_jobs = count(s, BoltzJob)
    n_predictions_doomed = len(doomed_prediction_ids)
    linked_pair_metrics = count(s, BoltzPairMetricStructure, BoltzPairMetricStructure.structure_id.in_(doomed_structure_ids))
    check("setup: the doomed job has predictions, structures, structure metrics, pair-metric links and a row on the dashboard",
          n_predictions_doomed == 5 and len(doomed_structures) >= 5 and count(s, BoltzStructureMetric, BoltzStructureMetric.structure_id.in_(doomed_structure_ids)) > 0
          and linked_pair_metrics > 0 and any(j.id == REPLACED for j in read_jobs(s)) and count(s, BoltzChain, BoltzChain.job_id == REPLACED) > 0,
          (n_predictions_doomed, len(doomed_structures), linked_pair_metrics))
    expected_files = {p for p in doomed_paths if p != shared_path}
    before_files = files_of(store)
    check("setup: the doomed files exist", doomed_paths <= before_files)
    db_hash = hashlib.sha256(DB.read_bytes()).hexdigest()

    # --- dry run: reports, changes nothing
    dry = remove_outdated_jobs(s, store, dry_run=True)
    check("dry run: three outdated jobs match, only the one with a current job (with predictions) is selected, the two others are listed as kept",
          dry.outdated_jobs == 3 and dry.jobs == 1 and sorted(j for _c, j, _r in dry.kept_unreplaced) == sorted(s.scalars(select(BoltzJob.job_name).where(BoltzJob.id.in_([UNREPLACED_A, UNREPLACED_B])))),
          (dry.outdated_jobs, dry.jobs, dry.kept_unreplaced))
    check("dry run: counts the predictions, structures, structure metrics, pair metrics and files; the file two structures share is kept",
          dry.predictions == n_predictions_doomed and dry.structures == len(doomed_structures) and dry.structure_metrics > 0 and dry.pair_metrics > 0
          and dry.files == len(expected_files) and dry.files_shared == 1 and dry.files_missing == 0 and dry.file_bytes > 0, vars(dry))
    check("dry run: groups by reason", dict(dry.reasons) == {REASON_D: 1}, dict(dry.reasons))
    check("dry run changes nothing", files_of(store) == before_files and count(s, BoltzJob) == n_jobs and not dry.files_removed)
    s.rollback()
    check("... the database file is byte-identical", hashlib.sha256(DB.read_bytes()).hexdigest() == db_hash)

    # --- filters
    check("--reason: a text that no reason contains selects nothing", remove_outdated_jobs(s, store, dry_run=True, reason="no such reason").outdated_jobs == 0)
    by_reason = remove_outdated_jobs(s, store, dry_run=True, reason="D ENANTIOMER", unreplaced="delete")
    check("--reason (case ignored) + unreplaced=delete: the two jobs with that reason", by_reason.jobs == 2 and by_reason.outdated_jobs == 2 and not by_reason.kept_unreplaced, vars(by_reason))
    try:
        remove_outdated_jobs(s, store, dry_run=True, campaign="no-such-campaign")
        check("an unknown campaign is refused", False)
    except OutdatedJobsError as exc:
        check("an unknown campaign is refused", "no-such-campaign" in str(exc))
    try:
        remove_outdated_jobs(s, store, dry_run=True, unreplaced="maybe")
        check("an unknown unreplaced choice is refused", False)
    except OutdatedJobsError:
        check("an unknown unreplaced choice is refused", True)

    # --- the real run
    messages: list[str] = []
    real = remove_outdated_jobs(s, store, log=messages.append)
    check("run: the one job is deleted, the two without a current job stay", real.jobs == 1 and count(s, BoltzJob, BoltzJob.id == REPLACED) == 0
          and count(s, BoltzJob, BoltzJob.id.in_([UNREPLACED_A, UNREPLACED_B])) == 2 and count(s, BoltzJob) == n_jobs - 1, (real.jobs, count(s, BoltzJob)))
    check("... its chains, predictions, structures, structure metrics are gone with it (cascade), and the dashboard no longer reads it",
          count(s, BoltzChain, BoltzChain.job_id == REPLACED) == 0 and count(s, BoltzPrediction, BoltzPrediction.job_id == REPLACED) == 0
          and count(s, BoltzStructure, BoltzStructure.id.in_(doomed_structure_ids)) == 0
          and count(s, BoltzStructureMetric, BoltzStructureMetric.structure_id.in_(doomed_structure_ids)) == 0
          and not any(j.id == REPLACED for j in read_jobs(s)))
    check("... no pair metric row is linked to a removed structure, no summary row to a removed prediction",
          count(s, BoltzPairMetricStructure, BoltzPairMetricStructure.structure_id.in_(doomed_structure_ids)) == 0
          and count(s, BoltzPairSummaryPrediction, BoltzPairSummaryPrediction.prediction_id.in_(doomed_prediction_ids)) == 0)
    check("... the kept job's predictions are untouched", count(s, BoltzPrediction, BoltzPrediction.job_id == clone_id) == 1 and count(s, BoltzPrediction, BoltzPrediction.job_id == UNREPLACED_A) == 5)
    check("... the per-pair summary was rebuilt", real.summary_rows == count(s, BoltzPairSummary) and real.summary_rows > 0, real.summary_rows)
    after_files = files_of(store)
    check("the files of the removed structures are deleted, the file a remaining structure also uses stays, every other file stays",
          after_files == before_files - expected_files and shared_path in after_files and real.files_removed == len(expected_files) and not real.not_removed
          and real.bytes_freed == real.file_bytes > 0, (len(before_files - after_files), real.files_removed))
    check("... messages were logged", any("Deleting" in m for m in messages) and any("Removing" in m for m in messages), messages)
    check("the foreign keys are enforced: the database passes the foreign key check", not s.execute(text("PRAGMA foreign_key_check")).all())

    again = remove_outdated_jobs(s, store, dry_run=True)
    check("a second run finds the same two jobs to keep and nothing to remove", again.jobs == 0 and again.outdated_jobs == 2 and len(again.kept_unreplaced) == 2)

    # --- the others, when asked; a file that is not in the store is counted, not an error
    missing_path = s.scalars(select(BoltzStructure.structure_path).join(BoltzPrediction).where(BoltzPrediction.job_id == UNREPLACED_A)).first()
    (store / missing_path).unlink()
    both = remove_outdated_jobs(s, store, unreplaced="delete", campaign=s.get(BoltzCampaign, s.get(BoltzJob, UNREPLACED_A).campaign_id).name)
    check("unreplaced=delete (with the job's campaign): the two other jobs go too", both.jobs == 2 and count(s, BoltzJob, BoltzJob.outdated_reason.is_not(None)) == 0
          and count(s, BoltzPrediction, BoltzPrediction.job_id.in_([UNREPLACED_A, UNREPLACED_B])) == 0, vars(both))
    check("... a file that was not in the store is counted as missing", both.files_missing == 1 and both.files_removed == both.files and not both.not_removed, (both.files_missing, both.files_removed, both.files))
    check("... the folders left empty are gone", not any(p.is_dir() and not any(p.iterdir()) for p in store.rglob("*")), [p for p in store.rglob("*") if p.is_dir() and not any(p.iterdir())])
    check("... nothing is left to remove", remove_outdated_jobs(s, store, dry_run=True).outdated_jobs == 0)
    check("... the remaining jobs are the others", count(s, BoltzJob) == n_jobs - 3)

# --- the script, as the admin page starts it (on a fresh state: another outdated job)
script_store = WORK / "script_structs"
shutil.copytree(FIXTURE_STRUCTURES, script_store)
with Session(engine) as s:
    s.get(BoltzJob, 3181).outdated_reason = "ligand changed (test)"
    s.commit()
    victim_paths = set(s.scalars(select(BoltzStructure.structure_path).join(BoltzPrediction).where(BoltzPrediction.job_id == 3181)))
db_hash = hashlib.sha256(DB.read_bytes()).hexdigest()
command = [sys.executable, "scripts/remove_outdated_jobs.py", f"--structure-dir={script_store}"]
dry = subprocess.run([*command, "--dry-run"], capture_output=True, text=True, encoding="utf-8")
check("script --dry-run: says what it would remove (the job's pair has another current job), removes nothing",
      dry.returncode == 0 and "1 outdated job(s) match; 1 would be removed" in dry.stdout and "Dry run: nothing was changed" in dry.stdout
      and hashlib.sha256(DB.read_bytes()).hexdigest() == db_hash and all((script_store / p).is_file() for p in victim_paths), dry.stdout[-700:] + dry.stderr[-300:])
bad = subprocess.run([*command, "--campaign=nowhere"], capture_output=True, text=True, encoding="utf-8")
check("script: an unknown campaign is an error", bad.returncode == 1 and "nowhere" in bad.stdout, bad.stdout[-300:])
real = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
check("script: deletes the job and its files",
      real.returncode == 0 and "1 job(s) deleted" in real.stdout and "dashboard" not in real.stdout.lower()
      and not any((script_store / p).exists() for p in victim_paths), real.stdout[-700:] + real.stderr[-300:])
with Session(engine) as s:
    check("... the job is gone from the database", count(s, BoltzJob, BoltzJob.id == 3181) == 0)

task = next((t for t in TASKS if t.id == "remove-outdated-jobs"), None)
check("admin task: registered with a dry run and a confirmation, its script exists", task is not None and task.has_dry_run and bool(task.confirm) and task.available)
args, _ = task.build_args({"campaign": "euler", "reason": "D enantiomer", "unreplaced": "delete", "list_limit": "5"})
check("... its options are passed as flags", args == ["--campaign=euler", "--reason=D enantiomer", "--unreplaced=delete", "--list-limit=5"], args)
from core.admin.errors import AdminError  # noqa: E402
try:
    task.build_args({"unreplaced": "everything"})
    check("... an unknown choice is refused", False)
except AdminError:
    check("... an unknown choice is refused", True)

finish()
