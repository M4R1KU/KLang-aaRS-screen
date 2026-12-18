"""Importing with ``replace_existing``: a stored prediction of a current job is replaced by a later finished run of the same seed
(the old prediction with its structure, affinity and metrics goes, the new one takes its place and its structure file); outdated
jobs, seeds that did not finish and runs that are not later are left alone; without the flag nothing is replaced; a second run
changes nothing; a dry run writes nothing.
AARS_DB_PATH = scratch copy of the test fixture (campaign euler). Usage: test_replace_import.py <work dir>"""
import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
os.chdir(ROOT)

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from core.db import engine  # noqa: E402
from core.importers.boltz_results import import_boltz_results  # noqa: E402
from core.boltz.pair_keys import metric_keys  # noqa: E402
from core.models import BoltzJob, BoltzPairMetric, BoltzPrediction, BoltzStructure, BoltzStructureMetric  # noqa: E402

shutil.rmtree(WORK, ignore_errors=True)
scratch, structs, msa = (WORK / n for n in ("scratch", "structs", "msa"))
for d in (scratch, structs, msa):
    d.mkdir(parents=True)


def importer(session, **kw):
    return import_boltz_results(session, scratch_dir=scratch, campaign="euler", msa_dir=msa, structure_dir=structs, log=lambda m: None, **kw)


def write_prediction(job, seed, score):
    pred = scratch / job / f"seed-{seed}" / f"boltz_results_{job}" / "predictions" / job
    pred.mkdir(parents=True, exist_ok=True)
    (pred / f"{job}_model_0.cif").write_text(f"data_new\nseed {seed}\nscore {score}\n")
    (pred / f"confidence_{job}_model_0.json").write_text(json.dumps({"confidence_score": score, "iptm": 0.7, "ligand_iptm": score, "complex_plddt": 0.75}))


def write_result(job, status_by_seed, finished="2026-11-10T10:05:00"):
    runs = {str(s): {"seed": s, "attempt": 1, "slurm": {}, "msa": "cached", "started_at": "2026-11-10T10:00:00", "finished_at": finished,
                     "duration_s": 300.0, "command": ["boltz", "predict", "--no_kernels"], "status": st} for s, st in status_by_seed.items()}
    (scratch / job / "result.json").write_text(json.dumps({"id": job, "runs": runs, "claims": []}))


def state(session, job_id):
    """(seed -> (prediction id, finished_at, confidence_score)) of a job."""
    rows = session.execute(
        select(BoltzPrediction.seed, BoltzPrediction.id, BoltzPrediction.finished_at, BoltzStructure.confidence_score)
        .join(BoltzStructure, BoltzStructure.prediction_id == BoltzPrediction.id).where(BoltzPrediction.job_id == job_id)).all()
    return {seed: (pid, finished, score) for seed, pid, finished, score in rows}


with Session(engine) as s:
    metric_structures = select(BoltzStructureMetric.structure_id).distinct()
    current = s.scalars(
        select(BoltzJob).where(BoltzJob.outdated_reason.is_(None), BoltzJob.campaign.has(name="euler")).order_by(BoltzJob.id)
        .where(BoltzJob.id.in_(select(BoltzPrediction.job_id).join(BoltzStructure).where(BoltzStructure.id.in_(metric_structures))))
    ).all()[:2]
    outdated = s.scalars(select(BoltzJob).where(BoltzJob.outdated_reason.isnot(None), BoltzJob.campaign.has(name="euler")).order_by(BoltzJob.id)).first()
    J1, J2, J3 = current[0], current[1], outdated
    names = {j.id: j.job_name for j in (J1, J2, J3)}
    # the starting state: stored runs from October (the source may hold later ones by now), so the fake runs below are later
    for pred in s.scalars(select(BoltzPrediction).where(BoltzPrediction.job_id.in_([J1.id, J2.id, J3.id]))):
        pred.finished_at = dt.datetime(2026, 10, 20, 12, 0, 0)
    s.commit()
    seeds = {j.id: list(j.seeds) for j in (J1, J2, J3)}
    old = {j.id: state(s, j.id) for j in (J1, J2, J3)}
    check("start: three jobs with five stored predictions each, the two current ones have metrics",
          all(len(v) == 5 for v in old.values()) and J1.outdated_reason is None and J3.outdated_reason is not None)
    n_metrics_before = s.scalar(select(func.count()).select_from(BoltzStructureMetric))
    j1_structure_ids = [sid for (sid,) in s.execute(select(BoltzStructure.id).join(BoltzPrediction).where(BoltzPrediction.job_id == J1.id))]
    j1_metrics = s.scalar(select(func.count()).select_from(BoltzStructureMetric).where(BoltzStructureMetric.structure_id.in_(j1_structure_ids)))
    check("start: the first job's structures have metric values to lose", j1_metrics > 0, j1_metrics)

    # scratch: J1 all five seeds finished later; J2 one seed failed, one finished earlier than stored, three later; J3 (outdated) all later
    for j in (J1, J2, J3):
        for seed in seeds[j.id]:
            write_prediction(names[j.id], seed, 0.9)
    write_result(names[J1.id], {sd: "finished" for sd in seeds[J1.id]})
    s2 = seeds[J2.id]
    write_result(names[J2.id], {s2[0]: "failed", s2[1]: "finished", s2[2]: "finished", s2[3]: "finished", s2[4]: "finished"})
    runs = json.loads((scratch / names[J2.id] / "result.json").read_text())
    runs["runs"][str(s2[1])]["finished_at"] = "2000-01-01T00:00:00"  # earlier than what is stored
    (scratch / names[J2.id] / "result.json").write_text(json.dumps(runs))
    write_result(names[J3.id], {sd: "finished" for sd in seeds[J3.id]})

    def pair_rows(job):
        keys = metric_keys()  # the pair of a pair-metric row is read through the structures it is linked to
        return s.scalar(select(func.count()).select_from(keys).where(
            keys.c.campaign_id == job.campaign_id, keys.c.synthetase_id == job.synthetase_id, keys.c.substrate_id == job.substrate_id,
            keys.c.substrate_form == job.substrate_form, keys.c.oligomeric_state == job.oligomeric_state))

    pair_before = {j.id: pair_rows(j) for j in (J1, J2, J3)}
    check("start: the pairs have metric rows (the seeds' RMSD, the means)", all(pair_before[j.id] > 0 for j in (J1, J2, J3)), pair_before)

    plain = importer(s)
    check("without the flag nothing is replaced", plain.predictions_replaced == 0 and plain.predictions_new == 0 and {j.id: state(s, j.id) for j in (J1, J2, J3)} == old)

    dry = importer(s, replace_existing=True, dry_run=True)
    check("dry run: says what would be replaced (5 + 3), writes nothing",
          dry.predictions_replaced == 8 and dry.replace_not_newer == 2 and {j.id: state(s, j.id) for j in (J1, J2, J3)} == old and not any(structs.rglob("*.gz")), vars(dry))

    real = importer(s, replace_existing=True)
    s.expire_all()
    check("replace: 8 predictions replaced, none counted as new, the other two left", real.predictions_replaced == 8 and real.predictions_new == 0
          and real.structures_new == 0 and real.replace_not_newer == 2 and real.problems == 0, vars(real))
    new1 = state(s, J1.id)
    check("... the first job: every seed has a new prediction (new id, later finish time, new scores)",
          set(new1) == set(old[J1.id]) and all(new1[sd][0] != old[J1.id][sd][0] and new1[sd][1] > old[J1.id][sd][1] and abs(new1[sd][2] - 0.9) < 1e-9 for sd in new1), new1)
    new2 = state(s, J2.id)
    check("... the second job: three seeds replaced, the failed one and the not-later one kept",
          sum(new2[sd][0] != old[J2.id][sd][0] for sd in new2) == 3 and new2[s2[0]] == old[J2.id][s2[0]] and new2[s2[1]] == old[J2.id][s2[1]], new2)
    check("... the outdated job is untouched", state(s, J3.id) == old[J3.id])
    check("... the old structures' metric values are gone with them",
          s.scalar(select(func.count()).select_from(BoltzStructureMetric).where(BoltzStructureMetric.structure_id.in_(j1_structure_ids))) == 0
          and s.scalar(select(func.count()).select_from(BoltzStructureMetric)) < n_metrics_before)
    files = sorted((structs / "euler" / names[J1.id]).glob("*.cif.gz"))
    check("... the structure files are written under the same names", [f.name for f in files] == sorted(f"seed-{sd}.cif.gz" for sd in seeds[J1.id]), [f.name for f in files])
    check("... the pair rows of the replaced pairs are gone (they described the old structures), those of the outdated job stay",
          pair_rows(J1) == 0 and pair_rows(J2) == 0 and pair_rows(J3) == pair_before[J3.id], (pair_rows(J1), pair_rows(J2), pair_rows(J3)))
    check("one structure per replaced prediction, no orphans", s.scalar(select(func.count()).select_from(BoltzStructure).join(BoltzPrediction).where(BoltzPrediction.job_id == J1.id)) == 5)

    again = importer(s, replace_existing=True)
    s.expire_all()
    check("a second run replaces nothing (the stored runs are the later ones now)", again.predictions_replaced == 0 and state(s, J1.id) == new1 and state(s, J2.id) == new2, vars(again))

finish()
