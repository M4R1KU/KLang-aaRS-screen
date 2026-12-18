"""Importing the predictions of a pair whose job is outdated (its protein sequence or tRNA no longer matches the synthetase's):
a regenerated job folder of the same name replaces the outdated job (which keeps its predictions as '<name>~<id of the new job>'), whether the
creator registers it or the importer does, and the pair's statistics come from the current job.
AARS_DB_PATH = scratch copy of a database of the current schema. Usage: test_outdated_import.py <work dir>"""
import json
import os
import shutil
import sys
from pathlib import Path

from _helpers import FIXTURE_JOBS, ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
os.chdir(ROOT)

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from core.boltz.jobs import register_jobs, replaces_outdated_job  # noqa: E402
from core.boltz.metrics.pair_groups import group_structures  # noqa: E402
from core.boltz.summary import pair_summaries, rebuild_pair_summary  # noqa: E402
from core.cluster.folders import job_folders  # noqa: E402
from core.db import engine  # noqa: E402
from core.importers.boltz_results import import_boltz_results  # noqa: E402
from core.models import BoltzCampaign, BoltzJob, BoltzPairSummary  # noqa: E402

CAMPAIGN = "t-outdated"
shutil.rmtree(WORK, ignore_errors=True)
old_dir, new_dir, scratch, structs, msa = (WORK / n for n in ("old", "new", "scratch", "structs", "msa"))
for d in (old_dir, new_dir, scratch, structs, msa):
    d.mkdir(parents=True)

# three real job configurations: A is regenerated and registered by the creator, B only by the importer, C is outdated and not regenerated
real = sorted(p for p in FIXTURE_JOBS.iterdir() if p.is_dir() and (p / "run.json").is_file())[:3]
A, B, C = (p.name for p in real)
for p in real:
    shutil.copytree(p, old_dir / p.name)
    shutil.copytree(p, new_dir / p.name)


def config(folder):
    return json.loads((folder / "run.json").read_text())


def seeds(folder, name):
    return config(folder / name)["seeds"]


old_seeds = {n: seeds(old_dir, n) for n in (A, B, C)}
new_seeds = {n: [s + 1 for s in old_seeds[n]] for n in (A, B)}  # a regenerated folder has other seeds
for n in (A, B):
    c = config(new_dir / n)
    c["seeds"] = new_seeds[n]
    (new_dir / n / "run.json").write_text(json.dumps(c))
(new_dir / "manifest.json").write_text(json.dumps({"schema": 2, "generated_at": "2026-11-10T10:00:00", "settings": {}, "n_jobs": 2,
                                                    "jobs": [{"id": n, "seeds": new_seeds[n]} for n in (A, B)]}))
for n in (A, B, C):  # the MSA files the jobs refer to are not needed (the rows are made without them)
    pass


def write_prediction(job, seed, score):
    pred = scratch / job / f"seed-{seed}" / f"boltz_results_{job}" / "predictions" / job
    pred.mkdir(parents=True, exist_ok=True)
    (pred / f"{job}_model_0.cif").write_text(f"data_x\nseed {seed}\n")
    (pred / f"confidence_{job}_model_0.json").write_text(json.dumps({"confidence_score": score, "iptm": 0.7, "ligand_iptm": score, "complex_plddt": 0.75}))


def write_result(job, all_seeds):
    runs = {str(s): {"seed": s, "attempt": 1, "slurm": {}, "msa": "cached", "started_at": "2026-11-10T10:00:00",
                     "finished_at": "2026-11-10T10:05:00", "duration_s": 300.0, "command": ["boltz", "predict"], "status": "finished"} for s in all_seeds}
    (scratch / job / "result.json").write_text(json.dumps({"id": job, "runs": runs, "claims": []}))


def importer(session, **kw):
    return import_boltz_results(session, scratch_dir=scratch, campaign=CAMPAIGN, msa_dir=msa, structure_dir=structs, log=lambda m: None, **kw)


def by_name(session):
    camp = session.scalar(select(BoltzCampaign).where(BoltzCampaign.name == CAMPAIGN))
    return {j.job_name: j for j in session.scalars(select(BoltzJob).where(BoltzJob.campaign_id == camp.id))}


# ---------------------------------------------------------------- the first run: the three jobs, one prediction each, imported
with Session(engine) as s:
    reg = register_jobs(s, CAMPAIGN, job_folders(old_dir), msa)
    check("start: the three jobs are registered", reg.jobs_created == 3 and not reg.skipped and not reg.superseded, vars(reg))
    for n in (A, B, C):
        write_prediction(n, old_seeds[n][0], 0.5)
        write_result(n, old_seeds[n][:1])
    first = importer(s)
    check("start: one prediction per job imported", first.predictions_new == 3 and first.problems == 0, vars(first))
    jobs = by_name(s)
    for n in (A, B, C):  # the sequences changed in the master data since: all three are outdated
        jobs[n].outdated_reason = "tRNA differs from the synthetase's: run with Mb, 72 nt, now Mb, 71 nt"
    s.commit()
    ids = {n: jobs[n].id for n in (A, B, C)}
    check("an outdated job and a folder with its own seeds: not a replacement", not replaces_outdated_job(jobs[A], config(old_dir / A)))
    check("... another set of seeds is one", replaces_outdated_job(jobs[A], config(new_dir / A)))
    check("... a current job is never replaced", not replaces_outdated_job(BoltzJob(seeds=[1], outdated_reason=None), {"seeds": [2]}))

# ---------------------------------------------------------------- A: the creator registers the regenerated folder
with Session(engine) as s:
    dry = register_jobs(s, CAMPAIGN, job_folders(new_dir), msa, dry_run=True)
    check("registration dry run: says A and B would replace their outdated jobs, renames nothing", sorted(dry.superseded) == sorted([A, B]) and set(by_name(s)) == {A, B, C})
    reg = register_jobs(s, CAMPAIGN, [(new_dir / A, config(new_dir / A))], msa)
    jobs = by_name(s)
    check("registration: A is replaced (no conflict), the outdated job keeps its row under a new name",
          reg.superseded == [A] and not reg.conflicts and reg.jobs_created == 1 and f"{A}~{jobs[A].id}" in jobs and jobs[f"{A}~{jobs[A].id}"].id == ids[A] != jobs[A].id, (vars(reg), sorted(jobs)))
    check("... the new job has the new seeds, the old one its seeds, outdated reason and prediction", jobs[A].id != ids[A] and jobs[A].seeds == new_seeds[A] and jobs[A].outdated_reason is None
          and jobs[f"{A}~{jobs[A].id}"].seeds == old_seeds[A] and jobs[f"{A}~{jobs[A].id}"].outdated_reason is not None and len(jobs[f"{A}~{jobs[A].id}"].predictions) == 1)
    again = register_jobs(s, CAMPAIGN, [(new_dir / A, config(new_dir / A))], msa)
    check("registering again changes nothing", not again.superseded and again.jobs_created == 0 and again.jobs_existing == 1 and not again.conflicts)

# the cluster wrote the new predictions next to the old ones (the same scratch folder)
for s_ in new_seeds[A][:2]:
    write_prediction(A, s_, 0.8)
write_result(A, old_seeds[A][:1] + new_seeds[A][:2])
for s_ in new_seeds[B][:2]:
    write_prediction(B, s_, 0.9)
write_result(B, old_seeds[B][:1] + new_seeds[B][:2])
write_prediction(C, old_seeds[C][1], 0.4)  # C was never regenerated: its other planned seed finishes
write_result(C, old_seeds[C][:2])
(scratch / C / "seed-424242").mkdir()  # not one of C's seeds

with Session(engine) as s:
    r = importer(s)
    jobs = by_name(s)
    check("import: A's new predictions go into the job that replaced the outdated one, its old seed folder is not a problem",
          len(jobs[A].predictions) == 2 and {p.seed for p in jobs[A].predictions} == set(new_seeds[A][:2]) and r.older_seeds >= 1, (vars(r), [p.seed for p in jobs[A].predictions]))
    check("... the outdated job still has only its own prediction", len(jobs[f"{A}~{jobs[A].id}"].predictions) == 1)
    check("import: C (outdated, not regenerated) still takes its own planned seeds", len(jobs[C].predictions) == 2, vars(r))
    # B: regenerated, never registered by the creator, and no jobs folder given: its new seeds are foreign, with the reason
    check("import without the configuration: B's two new seeds and C's stray folder are reported as foreign, with the outdated hint",
          len(jobs[B].predictions) == 1 and r.foreign_seeds == 3 and r.outdated_foreign == 3 and jobs[B].id == ids[B], vars(r))

    # dry run with the configuration: counts, changes nothing
    dry = importer(s, jobs_dir=new_dir, dry_run=True)
    check("import dry run with the job folders: B would be replaced and its predictions imported, nothing is written",
          dry.predictions_new == 2 and by_name(s)[B].id == ids[B] and B in by_name(s) and not any(n.startswith(B + "~") for n in by_name(s)), vars(dry))
    done = importer(s, jobs_dir=new_dir)
    jobs = by_name(s)
    check("import with the job folders: B is replaced by the regenerated job and its predictions imported",
          done.superseded_jobs == 1 and done.predictions_new == 2 and jobs[B].id != ids[B] and {p.seed for p in jobs[B].predictions} == set(new_seeds[B][:2])
          and f"{B}~{jobs[B].id}" in jobs and len(jobs[f"{B}~{jobs[B].id}"].predictions) == 1, (vars(done), sorted(jobs)))
    after = importer(s, jobs_dir=new_dir)
    check("importing again: nothing new, nothing replaced twice", after.predictions_new == 0 and after.superseded_jobs == 0 and after.jobs_created == 0 and sorted(by_name(s)) == sorted(jobs), vars(after))

    # ---------------------------------------------------------------- statistics come from the current job of a pair
    rebuild_pair_summary(s)
    groups = group_structures(s)
    rows = {(r_.synthetase_id, r_.substrate_id): r_.summary for r_ in pair_summaries(s) if r_.campaign == CAMPAIGN}
    pair = lambda name: (by_name(s)[name].synthetase_id, by_name(s)[name].substrate_id)
    check("pair summary of A: the two new predictions only, not the outdated one", rows[pair(A)].n_predictions == 2, rows[pair(A)].n_predictions)
    check("pair summary of C (outdated job only): unchanged, both its predictions", rows[pair(C)].n_predictions == 2)
    key_a = next(k for k in groups if (k.synthetase_id, k.substrate_id) == pair(A) and k.campaign_id == by_name(s)[A].campaign_id)
    check("pair metric groups: A's group holds the two new structures", len(groups[key_a]) == 2)
    flags = {(row.synthetase_id, row.substrate_id): row.outdated_reason for row in pair_summaries(s) if row.campaign == CAMPAIGN}
    check("the pages: A's pair is no longer flagged outdated, C's is", flags[pair(A)] is None and flags[pair(C)] is not None, flags)

finish()
