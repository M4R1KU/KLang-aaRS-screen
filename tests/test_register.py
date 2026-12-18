"""Registering jobs when the configurations are created, and importing against the registered jobs.
AARS_DB_PATH = scratch copy of the test fixture (migrated to head by this test, boltz tables emptied)."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

from _helpers import ROOT, check, finish, upgrade_to_head  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
shutil.rmtree(WORK, ignore_errors=True)
(WORK / "msa").mkdir(parents=True)
os.environ["AARS_MSA_DIR"] = str(WORK / "msa")  # an empty local MSA cache
os.environ["AARS_BOLTZ_STRUCTURE_DIR"] = str(WORK / "store")
os.chdir(ROOT)




upgrade_to_head()
con = sqlite3.connect(DB)
for t in ("boltz_pair_summary", "boltz_affinity", "boltz_structure", "boltz_prediction", "boltz_chain", "boltz_job", "boltz_msa", "boltz_campaign"):
    con.execute(f"delete from {t}")
con.commit()
con.close()


def counts():
    c = sqlite3.connect(DB)
    out = {t: c.execute(f"select count(*) from {t}").fetchone()[0] for t in ("boltz_campaign", "boltz_msa", "boltz_job", "boltz_chain", "boltz_prediction")}
    c.close()
    return out


from sqlalchemy import select
from sqlalchemy.orm import Session

from core.cluster import Settings, create_jobs
from core.db import engine
from core.importers.boltz_results import BoltzImportError, import_boltz_results
from core.models import BoltzCampaign, BoltzJob, BoltzMsa

OUT = WORK / "out"
quiet = lambda m: None  # noqa: E731

# ---------------------------------------------------------------- dry run
with Session(engine) as s:
    report = create_jobs(s, OUT, Settings(), dry_run=True, limit=4, campaign="euler")
check("dry run: nothing written (no folder, no database rows)", not OUT.exists() and sum(counts().values()) == 0, counts())
check("dry run: says how many jobs would be registered", report.registration is not None and len(report.created) == 4 and report.registration.jobs_created == 0)

# ---------------------------------------------------------------- creation registers the jobs
with Session(engine) as s:
    report = create_jobs(s, OUT, Settings(), limit=4, campaign="euler")
reg = report.registration
check("creation: 4 jobs registered in a new campaign", reg.campaign_created and reg.jobs_created == 4 and reg.jobs_existing == 0 and not reg.conflicts and not reg.skipped, vars(reg))
c = counts()
check("rows: campaign, 4 jobs, chains, MSA rows, no predictions", c["boltz_campaign"] == 1 and c["boltz_job"] == 4 and c["boltz_chain"] >= 4 * 5 and c["boltz_msa"] >= 1 and c["boltz_prediction"] == 0, c)
with Session(engine) as s:
    camp = s.scalar(select(BoltzCampaign))
    check("campaign: name, source, the creator settings, Boltz version", camp.name == "euler" and camp.source == "euler" and camp.settings["predictions_per_pair"] == 5 and camp.settings["sampling_steps"] == 250 and camp.boltz_version)
    ok = True
    for job in s.scalars(select(BoltzJob)):
        run = json.loads((OUT / job.job_name / "run.json").read_text())
        ok &= job.seeds == run["seeds"] and len(job.seeds) == 5 and job.synthetase_id == run["synthetase_id"] and job.substrate_id == run["substrate_id"]
        ok &= job.input_yaml == (OUT / job.job_name / run["input_yaml"]).read_text(encoding="utf-8") and job.conditions["id"] == run["id"] and job.sampling_steps == 250
        ok &= job.msa is not None and job.msa.sequence_key == Path(run["msa_file"]).stem and len(job.chains) > 0
    check("jobs: the planned seeds, entities, input YAML and MSA are the ones of the job folders", ok)
    check("MSA rows exist even though the file is not in the local cache (hash empty)", all(m.file_sha256 is None for m in s.scalars(select(BoltzMsa))))

# ---------------------------------------------------------------- idempotent, backfill, conflict
before = counts()
with Session(engine) as s:
    again = create_jobs(s, OUT, Settings(), limit=4, campaign="euler")
check("running the creator again registers nothing new and reports no conflict", counts() == before and again.registration.jobs_created == 0 and again.registration.jobs_existing == 4 and not again.registration.conflicts)

con = sqlite3.connect(DB)
con.execute("pragma foreign_keys=on")
con.execute("delete from boltz_campaign")  # cascades to the jobs and chains
con.commit()
con.close()
check("(the registration was removed)", counts()["boltz_job"] == 0)
with Session(engine) as s:
    back = create_jobs(s, OUT, Settings(), limit=4, campaign="euler")
check("backfill: job folders that already exist are registered by the next run", back.registration.jobs_created == 4 and not back.created and counts()["boltz_job"] == 4, vars(back.registration))

victim = sorted(p.name for p in OUT.iterdir() if p.is_dir() and (p / "run.json").is_file())[0]
old_seeds = json.loads((OUT / victim / "run.json").read_text())["seeds"]
shutil.rmtree(OUT / victim)  # the folder is deleted and created again by the next run: new random seeds
with Session(engine) as s:
    redo = create_jobs(s, OUT, Settings(), limit=4, campaign="euler")
new_seeds = json.loads((OUT / victim / "run.json").read_text())["seeds"]
with Session(engine) as s:
    row_seeds = s.scalar(select(BoltzJob).where(BoltzJob.job_name == victim)).seeds
check("regenerated folder: reported as a conflict, the registered seeds are kept", new_seeds != old_seeds and row_seeds == old_seeds and "seeds" in redo.registration.conflicts.get(victim, ""), (redo.registration.conflicts, row_seeds, old_seeds))
p = subprocess.run([sys.executable, str(ROOT / "scripts" / "create_euler_jobs.py"), "--out", str(OUT), "--limit", "4"], env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
check("the script prints the registration and the conflict", p.returncode == 0 and "1 conflict(s)" in p.stdout and "CONFLICT" in p.stdout and "already registered" in p.stdout, p.stdout[-700:])

# ---------------------------------------------------------------- the importer works against registered jobs, without a jobs folder
scratch = WORK / "scratch"
with Session(engine) as s:
    jobs = {j.job_name: j for j in s.scalars(select(BoltzJob))}
names = sorted(jobs)
other = [n for n in names if n != victim]


def write_prediction(job, seed, score):
    pred = scratch / job / f"seed-{seed}" / f"boltz_results_{job}" / "predictions" / job
    pred.mkdir(parents=True, exist_ok=True)
    (pred / f"{job}_model_0.cif").write_text("data_x\n")
    (pred / f"confidence_{job}_model_0.json").write_text(json.dumps({"confidence_score": score, "ligand_iptm": 0.9}))
    (pred / f"affinity_{job}.json").write_text(json.dumps({"affinity_pred_value": -1.0, "affinity_probability_binary": 0.5}))


def write_result(job, seeds):
    (scratch / job / "result.json").write_text(json.dumps({"id": job, "runs": {str(s): {"seed": s, "status": "finished", "msa": "cached", "started_at": "2026-10-22T10:00:00", "finished_at": "2026-10-22T10:05:00", "duration_s": 300.0,
                                                                           "command": ["boltz"], "slurm": {"SLURM_JOB_ID": "9", "SLURMD_NODENAME": "n1", "host": "n1"}} for s in seeds}, "claims": []}))


seeds_of = {n: jobs[n].seeds for n in names}
for n in other[:2]:
    write_prediction(n, seeds_of[n][0], 0.7)
    write_prediction(n, seeds_of[n][1], 0.8)
    write_result(n, seeds_of[n][:2])
write_prediction(victim, new_seeds[0], 0.6)  # a seed of the regenerated folder: not a planned seed of the registered job
write_result(victim, new_seeds[:1])
(scratch / "someone_elses_job").mkdir()  # not registered anywhere

with Session(engine) as s:
    r = import_boltz_results(s, scratch_dir=scratch, campaign="euler", structure_dir=WORK / "store", msa_dir=WORK / "msa", log=quiet)
check("import without --jobs-dir: the 4 predictions of the registered jobs are imported", r.predictions_new == 4 and r.jobs_created == 0 and r.jobs_existing == 3 and counts()["boltz_prediction"] == 4 and counts()["boltz_job"] == 4, (vars(r), counts()))
check("... a seed that is not among the registered seeds is skipped and counted", r.foreign_seeds == 1)
check("... a scratch folder of an unknown job is counted, not guessed", r.unregistered == 1, r.unregistered)
check("... jobs that have no results yet count as not started", r.not_started == 1, r.not_started)
with Session(engine) as s:
    pred = s.scalar(select(BoltzJob).where(BoltzJob.job_name == other[0])).predictions[0]
    check("the prediction is linked to the registered job (affinity binder chain from the job's chains)", pred.structures[0].affinity.binder_chain_id in jobs[other[0]].conditions["chains"]["substrate"] and pred.slurm_job_id == "9")

with Session(engine) as s:
    try:
        import_boltz_results(s, scratch_dir=scratch, campaign="no-such-campaign", structure_dir=WORK / "store", msa_dir=WORK / "msa", log=quiet)
        check("unknown campaign and no jobs folder: clear error", False)
    except BoltzImportError as exc:
        check("unknown campaign and no jobs folder: clear error", "not in the database" in str(exc) and "create_euler_jobs" in str(exc), exc)

# ---------------------------------------------------------------- a job that was never registered: the configuration folder is the fallback
(OUT / "manifest.json").write_text(json.dumps({"schema": 2, "generated_at": "2026-10-21T16:10:11", "jobs": [{"id": n} for n in names]}))
con = sqlite3.connect(DB)
con.execute("pragma foreign_keys=on")
con.execute("delete from boltz_campaign where name='euler'")
con.commit()
con.close()
with Session(engine) as s:
    r = import_boltz_results(s, scratch_dir=scratch, jobs_dir=OUT, campaign="euler", structure_dir=WORK / "store", msa_dir=WORK / "msa", log=quiet)
check("fallback: unregistered jobs are registered from their configuration while importing", r.jobs_created == 3 and r.predictions_new == 5 and counts()["boltz_job"] == 3 and counts()["boltz_prediction"] == 5, (vars(r), counts()))
# the regenerated folder's seeds are the planned ones now: its prediction is imported

# ---------------------------------------------------------------- the MSA file arrives later
with Session(engine) as s:
    msa_row = s.scalars(select(BoltzMsa)).first()
    key = msa_row.sequence_key
(WORK / "msa" / f"{key}.csv").write_text("key,sequence\n-1,AAAA\n0,AAAB\n")
with Session(engine) as s:
    r = import_boltz_results(s, scratch_dir=scratch, campaign="euler", structure_dir=WORK / "store", msa_dir=WORK / "msa", log=quiet)
    row = s.scalar(select(BoltzMsa).where(BoltzMsa.sequence_key == key))
check("an MSA row registered without its file gets hash and size when the file is there", r.msas_filled >= 1 and row.file_sha256 and row.n_alignments == 2, (r.msas_filled, row.file_sha256, row.n_alignments))

# ---------------------------------------------------------------- database without the boltz tables
engine.dispose()
import sqlite3 as _sqlite3
_con = _sqlite3.connect(engine.url.database)
_con.execute("PRAGMA foreign_keys=OFF")
for (_t,) in _con.execute("select name from sqlite_master where type='table' and (name like 'boltz\\_%' escape '\\' or name like 'dashboard\\_%' escape '\\')").fetchall():
    _con.execute(f"drop table {_t}")
_con.commit()
_con.close()
shutil.rmtree(WORK / "out2", ignore_errors=True)
with Session(engine) as s:
    rep = create_jobs(s, WORK / "out2", Settings(), limit=2, campaign="euler")
check("no boltz tables: the job folders are still written, the registration problem is reported (not a crash)",
      len(rep.created) == 2 and (WORK / "out2" / "manifest.json").is_file() and rep.registration is None and rep.registration_error and "no such table" in rep.registration_error, rep.registration_error)
engine.dispose()

shutil.rmtree(WORK, ignore_errors=True)
finish()
