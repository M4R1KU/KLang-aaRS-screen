"""Partial imports: a prediction that is still being written, and an interrupted import. AARS_DB_PATH = scratch copy."""
import json
import os
import shutil
import sys
from pathlib import Path

from _helpers import FIXTURE_JOBS, ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)
assert Path(os.environ["AARS_DB_PATH"]).resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
os.chdir(ROOT)

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.db import engine
from core.importers.boltz_results import import_boltz_results
from core.models import BoltzAffinity, BoltzJob, BoltzPrediction, BoltzStructure



with Session(engine) as _s:  # start from empty boltz tables (a previous run of this test leaves rows behind)
    for _table in (BoltzAffinity, BoltzStructure, BoltzPrediction, BoltzJob):
        _s.query(_table).delete()
    _s.commit()
shutil.rmtree(WORK, ignore_errors=True)
jobs_dir, scratch, structs, msa = WORK / "jobs", WORK / "scratch", WORK / "structs", WORK / "msa"
for d in (jobs_dir, scratch, msa):
    d.mkdir(parents=True)
real = sorted(p for p in FIXTURE_JOBS.iterdir() if p.is_dir())[:3]
names = [p.name for p in real]
for p in real:
    shutil.copytree(p, jobs_dir / p.name)
seeds = {n: json.loads((jobs_dir / n / "run.json").read_text())["seeds"] for n in names}
(jobs_dir / "manifest.json").write_text(json.dumps({"schema": 2, "generated_at": "2026-10-21T16:10:11", "jobs": [{"id": n, "seeds": seeds[n]} for n in names]}))


def structure(job, seed, score, affinity):
    pred = scratch / job / f"seed-{seed}" / f"boltz_results_{job}" / "predictions" / job
    pred.mkdir(parents=True, exist_ok=True)
    (pred / f"{job}_model_0.cif").write_text("data_x\n")
    (pred / f"confidence_{job}_model_0.json").write_text(json.dumps({"confidence_score": score, "ligand_iptm": 0.9}))
    if affinity:
        (pred / f"affinity_{job}.json").write_text(json.dumps({"affinity_pred_value": -1.0, "affinity_probability_binary": 0.5}))


def record(job, seed_list, upto=None):
    """result.json with a finished run record for the given seeds (what the runner writes when Boltz has exited)."""
    path = scratch / job / "result.json"
    data = json.loads(path.read_text()) if path.exists() else {"id": job, "runs": {}, "claims": []}
    for s in seed_list:
        data["runs"][str(s)] = {"seed": s, "attempt": 1, "status": "finished", "msa": "cached", "started_at": "2026-10-22T10:00:00", "finished_at": "2026-10-22T10:05:00",
                                "duration_s": 300.0, "command": ["boltz"], "slurm": {"SLURM_JOB_ID": "55", "SLURMD_NODENAME": "n1", "host": "n1"}}
    path.write_text(json.dumps(data))


LOG: list[str] = []


def do_import(**kw):
    LOG.clear()
    with Session(engine) as session:
        return import_boltz_results(session, scratch_dir=scratch, jobs_dir=jobs_dir, msa_dir=msa, structure_dir=structs, log=LOG.append, **kw)


def job_line():
    """The log line of the job j of an import."""
    return next((line for line in LOG if line.startswith("[imported") and f" {j} " in line), "")


j = names[0]
# seed 0 is complete; seed 1 is still being written: structure + confidence are there, but no affinity yet and Boltz has not exited (no run record)
structure(j, seeds[j][0], 0.7, True)
record(j, [seeds[j][0]])
structure(j, seeds[j][1], 0.6, False)
report = do_import()
with Session(engine) as s:
    preds = {p.seed: p for p in s.scalars(select(BoltzPrediction).join(BoltzJob).where(BoltzJob.job_name == j))}
check("a prediction that is still being written is not imported yet", seeds[j][1] not in preds and seeds[j][0] in preds, sorted(preds))
check("... and counted as unfinished", report.unfinished == 1, report.unfinished)
check("log line of a first import: the new predictions, nothing 'already there' (the job was registered, but had no predictions)", job_line().rstrip().endswith(f"{j}  1 prediction(s)"), job_line())

# Boltz finishes: affinity file appears, the runner writes the run record
structure(j, seeds[j][1], 0.6, True)
record(j, [seeds[j][0], seeds[j][1]])
do_import()
check("log line of a later import: the new prediction, and the one stored before as 'already there' (not the ones just added)", job_line().rstrip().endswith(f"{j}  1 prediction(s), 1 already there"), job_line())
with Session(engine) as s:
    p = s.scalar(select(BoltzPrediction).join(BoltzJob).where(BoltzJob.job_name == j, BoltzPrediction.seed == seeds[j][1]))
    check("later import: the finished prediction is complete (Slurm info, scores and affinity)",
          p is not None and p.slurm_job_id == "55" and p.structures[0].confidence_score == 0.6 and p.structures[0].affinity is not None and p.structures[0].affinity.affinity_pred_value == -1.0,
          None if p is None else (p.slurm_job_id, p.structures[0].affinity))

# ---- an import that is interrupted after the first job, then continued, equals one complete import
for n in names:
    for sd in seeds[n][:2]:
        structure(n, sd, 0.5 + names.index(n) / 10, True)
    record(n, seeds[n][:2])


def snapshot():
    with Session(engine) as s:
        rows = s.execute(select(BoltzJob.job_name, BoltzPrediction.seed, BoltzStructure.confidence_score, BoltzAffinity.affinity_pred_value)
                         .join(BoltzPrediction, BoltzPrediction.job_id == BoltzJob.id).join(BoltzStructure, BoltzStructure.prediction_id == BoltzPrediction.id)
                         .outerjoin(BoltzAffinity, BoltzAffinity.structure_id == BoltzStructure.id).order_by(BoltzJob.job_name, BoltzPrediction.seed)).all()
        return [tuple(r) for r in rows]


# reference: a clean complete import of the same files into a second structure folder is the end state of the first import above
calls = {"n": 0}


def interrupt(message):
    if message.startswith("[imported"):
        calls["n"] += 1
        if calls["n"] == 1:
            raise KeyboardInterrupt


with Session(engine) as s:  # remove everything, then import with an interruption
    for table in (BoltzAffinity, BoltzStructure, BoltzPrediction, BoltzJob):
        s.query(table).delete()
    s.commit()
try:
    with Session(engine) as session:
        import_boltz_results(session, scratch_dir=scratch, jobs_dir=jobs_dir, msa_dir=msa, structure_dir=structs, log=interrupt)
    check("the interruption happened", False)
except KeyboardInterrupt:
    check("the interruption happened", True)
partial = snapshot()
check("after the interruption the first job is in (committed), the others are not", len({r[0] for r in partial}) == 1, partial)
do_import()
resumed = snapshot()
with Session(engine) as s:
    for table in (BoltzAffinity, BoltzStructure, BoltzPrediction, BoltzJob):
        s.query(table).delete()
    s.commit()
do_import()
check("continuing after the interruption gives the same result as one uninterrupted import", resumed == snapshot() and len(resumed) == 6, (resumed, snapshot()))
files = sorted(p.name for p in structs.rglob("*.gz"))
check("no half-written or leftover structure files", not list(structs.rglob("*.tmp")) and len(files) == 6, files)

shutil.rmtree(WORK, ignore_errors=True)
finish()
