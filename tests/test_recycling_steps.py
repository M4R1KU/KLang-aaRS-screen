"""The job creator's recycling steps (--recycling_steps of boltz predict): the setting, the flag, the job name and identity, jobs with different recycling steps in one folder and campaign, the script and the Admin task.
AARS_DB_PATH = scratch copy of the test fixture (migrated to head by this test, boltz tables emptied). Usage: test_recycling_steps.py <work dir>"""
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
os.environ["AARS_MSA_DIR"] = str(WORK / "msa")  # an empty local MSA cache: the jobs still refer to their MSA file
os.chdir(ROOT)

upgrade_to_head()
con = sqlite3.connect(DB)
for t in ("boltz_pair_summary", "boltz_affinity", "boltz_structure", "boltz_prediction", "boltz_chain", "boltz_job", "boltz_msa", "boltz_campaign"):
    con.execute(f"delete from {t}")
con.commit()
con.close()

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from core.admin.errors import AdminError  # noqa: E402
from core.admin.tasks import TASKS  # noqa: E402
from core.cluster import Settings, create_jobs  # noqa: E402
from core.cluster.folders import job_identity  # noqa: E402
from core.cluster.settings import check_settings  # noqa: E402
from core.db import engine  # noqa: E402
from core.models import BoltzCampaign, BoltzJob  # noqa: E402
from core.prediction.errors import BoltzError  # noqa: E402

OUT = WORK / "out"
N = 3


def runs(folder):
    return {p.parent.name: json.loads(p.read_text()) for p in sorted(folder.glob("*/run.json"))}


# ---------------------------------------------------------------- the setting
check("recycling_steps is None by default (the Boltz default: the flag is left out)", Settings().recycling_steps is None)
for bad in (0, -1):
    try:
        check_settings(Settings(recycling_steps=bad))
        check(f"recycling steps {bad} are refused", False)
    except BoltzError as exc:
        check(f"recycling steps {bad} are refused", "recycling steps must be at least 1" in str(exc))
check_settings(Settings(recycling_steps=1))

# ---------------------------------------------------------------- without the option: the jobs are what they were
with Session(engine) as s:
    base = create_jobs(s, OUT, Settings(), limit=N, campaign="euler")
default_runs = runs(OUT)
check("default: jobs are made as before (no suffix, the same flags, no recycling_steps in run.json)",
      len(base.created) == N and all("__rec" not in name for name in default_runs)
      and all(r["boltz_args"] == ["--use_potentials", "--sampling_steps", "250"] and "recycling_steps" not in r and "--recycling_steps" not in r["command_template"] for r in default_runs.values()), list(default_runs.values())[0]["boltz_args"])
check("default: the identity of a job has no recycling steps (None)", all(job_identity(r)[-1] is None for r in default_runs.values()))

# ---------------------------------------------------------------- with the option: new jobs for the same pairs, in the same folder
with Session(engine) as s:
    rec = create_jobs(s, OUT, Settings(recycling_steps=10), limit=N, campaign="euler")
all_runs = runs(OUT)
rec_runs = {name: r for name, r in all_runs.items() if name not in default_runs}
check("recycling: N new jobs for the same pairs (not 'existing' or 'outdated'), the first ones untouched", len(rec.created) == N and not rec.outdated and not rec.existing and len(rec_runs) == N
      and all(all_runs[name] == r for name, r in default_runs.items()), (rec.created, rec.outdated, rec.existing))
check("... named like the pair with the suffix __rec10", all(name.endswith("__rec10") and name.removesuffix("__rec10") in default_runs for name in rec_runs), list(rec_runs))
check("... with --recycling_steps 10 after the other flags, in run.json and in the command",
      all(r["boltz_args"] == ["--use_potentials", "--sampling_steps", "250", "--recycling_steps", "10"] and r["recycling_steps"] == 10 and "--recycling_steps 10" in r["command_template"] and r["id"] == name for name, r in rec_runs.items()))
check("... for the same pairs but with seeds of their own", all(rec_runs[f"{n}__rec10"]["seeds"] != default_runs[n]["seeds"] and len(rec_runs[f"{n}__rec10"]["seeds"]) == 5 for n in default_runs)
      and all(job_identity(rec_runs[f"{n}__rec10"])[:-1] == job_identity(default_runs[n])[:-1] and job_identity(rec_runs[f"{n}__rec10"])[-1] == 10 for n in default_runs))
manifest = json.loads((OUT / "manifest.json").read_text())
check("the manifest lists the jobs of both", len(json.dumps(manifest)) > 0 and all(name in json.dumps(manifest) for name in all_runs), list(manifest)[:3])

with Session(engine) as s:
    again = create_jobs(s, OUT, Settings(recycling_steps=10), limit=N, campaign="euler")
check("a second run: the jobs exist, nothing new, nothing outdated", not again.created and len(again.existing) == N and not again.outdated, (again.created, again.existing, again.outdated))
with Session(engine) as s:
    other = create_jobs(s, OUT, Settings(recycling_steps=12), limit=N, campaign="euler")
check("other recycling steps: yet other jobs (__rec12)", len(other.created) == N and all(name.endswith("__rec12") for name in other.created), other.created)

# ---------------------------------------------------------------- the database: one campaign holds jobs with different recycling steps
with Session(engine) as s:
    campaigns = {c.name: c for c in s.scalars(select(BoltzCampaign))}
    check("one campaign holds the jobs of all three settings (the option does not change the campaign)", set(campaigns) == {"euler"} and len(campaigns["euler"].jobs) == 3 * N, {k: len(v.jobs) for k, v in campaigns.items()})
    jobs = {j.job_name: j for j in campaigns["euler"].jobs}
    rec_jobs = [j for name, j in jobs.items() if name.endswith("__rec10")]
    check("the registered jobs have the flag in boltz_args and the recycling steps in the conditions",
          len(rec_jobs) == N and all(j.boltz_args[-2:] == ["--recycling_steps", "10"] and j.conditions["recycling_steps"] == 10 and j.sampling_steps == 250 for j in rec_jobs))
    check("... the ones with 12 too", len([j for name, j in jobs.items() if name.endswith("__rec12") and j.conditions["recycling_steps"] == 12 and j.boltz_args[-2:] == ["--recycling_steps", "12"]]) == N)
    plain = [j for name, j in jobs.items() if "__rec" not in name]
    check("the jobs without the option are as before", len(plain) == N and all("--recycling_steps" not in j.boltz_args and "recycling_steps" not in j.conditions for j in plain))
    check("a pair has a job of each setting, with seeds of their own", all(len({tuple(j.seeds) for j in jobs.values() if (j.synthetase_id, j.substrate_id) == pair}) == 3
                                                                          for pair in {(j.synthetase_id, j.substrate_id) for j in plain}))
with Session(engine) as s:
    files_only = create_jobs(s, WORK / "files-only", Settings(recycling_steps=10), limit=1)  # no campaign: files only
check("without a campaign nothing is registered", len(files_only.created) == 1 and files_only.registration is None)

# ---------------------------------------------------------------- the script: derived folder and campaign
env = {**os.environ, "PYTHONIOENCODING": "utf-8"}


def script(*args):
    return subprocess.run([sys.executable, "scripts/create_euler_jobs.py", *args], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")


dry = script("--dry-run", "--limit", "2", "--recycling-steps", "6")
check("script: --recycling-steps does not change the folder or the campaign", dry.returncode == 0 and "6 recycling steps" in dry.stdout and "outputs\euler," in dry.stdout.replace("/", "\\") and "campaign 'euler'" in dry.stdout and "rec6" not in dry.stdout.replace("recycling", ""), dry.stdout[:400] + dry.stderr[-300:])
explicit = script("--dry-run", "--limit", "2", "--recycling-steps", "6", "--campaign", "mine", "--out", str(WORK / "elsewhere"))
check("... --out and --campaign still choose them", explicit.returncode == 0 and "campaign 'mine'" in explicit.stdout and "elsewhere" in explicit.stdout, explicit.stdout[:400])
plain_dry = script("--dry-run", "--limit", "2")
check("without the option: the folder and campaign of before, no recycling in the report", plain_dry.returncode == 0 and "campaign 'euler'" in plain_dry.stdout and "recycling steps" not in plain_dry.stdout, plain_dry.stdout[:400])
bad = script("--dry-run", "--limit", "2", "--recycling-steps", "0")
check("script: 0 recycling steps is an error", bad.returncode != 0 and "recycling steps must be at least 1" in bad.stderr + bad.stdout, bad.stderr[-200:])

# ---------------------------------------------------------------- the Admin task
task = next(t for t in TASKS if t.id == "euler-jobs")
check("Admin task: recycling steps is an (advanced) option of the job creator", any(p.flag == "--recycling-steps" and p.kind == "int" and p.minimum == 1 and p.advanced and p.default == "" for p in task.params))
args, clean = task.build_args({"pairs": "tested", "predictions": "5", "recycling_steps": "10", "substrate_form": "free", "missing_msa": "require"})
check("Admin task: the value becomes --recycling-steps=10", "--recycling-steps=10" in args and clean["recycling_steps"] == "10", args)
args, _ = task.build_args({"pairs": "tested", "predictions": "5", "substrate_form": "free", "missing_msa": "require"})
check("Admin task: empty leaves the flag out; the output folder and the campaign are left to the script's defaults", not any(a.startswith("--recycling-steps") or a.startswith("--out") or a.startswith("--campaign") for a in args), args)
for value in ("0", "x"):
    try:
        task.build_args({"recycling_steps": value})
        check(f"Admin task: '{value}' is refused", False)
    except AdminError:
        check(f"Admin task: '{value}' is refused", True)
finish()
