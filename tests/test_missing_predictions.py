"""The job creator's missing_predictions selector: jobs that exist in the database but have seeds without a prediction get their
registered configuration written again. AARS_DB_PATH = scratch copy of the test fixture. Usage: test_missing_predictions.py <work dir>"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)

DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)
CACHE = WORK / "msa_cache"
CACHE.mkdir()
os.environ["AARS_MSA_DIR"] = str(CACHE)  # an empty local MSA cache: a job still refers to its MSA file

from sqlalchemy import func, select  # noqa: E402

from core.cluster import PAIR_SELECTORS, Settings, create_jobs  # noqa: E402
from core.cluster.selection import jobs_with_missing_predictions, select_pairs  # noqa: E402
from core.db import SessionLocal  # noqa: E402
from core.models import BoltzCampaign, BoltzJob, BoltzPrediction  # noqa: E402

check("missing_predictions is one of the selectors", "missing_predictions" in PAIR_SELECTORS)

with SessionLocal() as s:
    euler = s.scalar(select(BoltzCampaign).where(BoltzCampaign.name == "euler"))
    complete = [
        j for j in s.scalars(select(BoltzJob).where(BoltzJob.campaign_id == euler.id, BoltzJob.outdated_reason.is_(None), BoltzJob.seeds.isnot(None)).order_by(BoltzJob.id))
        if {p.seed for p in j.predictions} >= set(j.seeds) and len(j.seeds) == 5
    ]
    check("the live data has complete euler jobs to work with", len(complete) > 10, len(complete))
    A = complete[0]
    B = next(j for j in complete if j.conditions["msa_file"] != A.conditions["msa_file"])  # another synthetase: another MSA file
    C, D, E = [j for j in complete if j.id not in (A.id, B.id) and j.conditions["msa_file"] not in (A.conditions["msa_file"], B.conditions["msa_file"])][:3]
    a_missing = sorted(A.seeds)[:2]
    for p in list(A.predictions):
        if p.seed in a_missing:
            s.delete(p)  # two of five predictions missing
    for p in list(B.predictions):
        s.delete(p)  # all five missing
    for p in list(D.predictions)[:1]:
        s.delete(p)
    for p in list(E.predictions)[:1]:
        s.delete(p)  # one of five
    D.outdated_reason = "test: outdated"  # an outdated job is regenerated, not written again
    s.commit()
    names = {x.id: x.job_name for x in (A, B, C, D, E)}

    def expected_missing():
        """Independent of the selector: the current euler jobs with seeds that have no prediction row."""
        found = {}
        for job in s.scalars(select(BoltzJob).where(BoltzJob.campaign_id == euler.id, BoltzJob.outdated_reason.is_(None), BoltzJob.seeds.isnot(None))):
            have = {p.seed for p in job.predictions}
            if set(job.seeds) - have:
                found[job.id] = tuple(seed for seed in job.seeds if seed not in have)
        return found

    s.expire_all()  # the relationships were loaded before the predictions were deleted
    expected = expected_missing()
    pairs = jobs_with_missing_predictions(s)
    got = {p.job_id: p.missing_seeds for p in pairs}
    check("the selector finds exactly the current euler jobs that have seeds without a prediction", got == expected and len(got) >= 2, (len(got), len(expected)))
    check("... A (two missing seeds) and B (all five) are among them, C (complete) and D (outdated) are not",
          set(got[A.id]) == set(a_missing) and set(got[B.id]) == set(B.seeds) and C.id not in got and D.id not in got)
    check("... one Pair per job, sorted by job name, with the reason in words", [s.get(BoltzJob, p.job_id).job_name for p in pairs] == sorted(s.get(BoltzJob, p.job_id).job_name for p in pairs)
          and next(p for p in pairs if p.job_id == A.id).reason.startswith("2 of 5 predictions missing (seeds "), pairs[0].reason)
    check("... no job of the old local campaign (it has no configuration to write again)", all(s.get(BoltzJob, p.job_id).campaign_id == euler.id for p in pairs))
    check("select_pairs passes the campaign; an unknown campaign has none", {p.job_id for p in select_pairs(s, "missing_predictions", "euler")} == set(got)
          and {p.job_id for p in select_pairs(s, "missing_predictions", None)} == set(got) and select_pairs(s, "missing_predictions", "no such campaign") == [])
    check("the other selectors are called as before (no campaign)", len(select_pairs(s, "tested")) == len(PAIR_SELECTORS["tested"](s)))

    # --- an MSA in the local cache: a file that is not the one the job was made with stops that job; the right one is copied
    msa_ref_a = A.conditions["msa_file"]
    msa_ref_b = B.conditions["msa_file"]
    (CACHE / Path(msa_ref_a).name).write_text("key,sequence\n-1,WRONG\n")
    right = "key,sequence\n-1,RIGHT\n"  # B: the cache has the file with CRLF line endings (Windows), the registered hash is of the LF text
    (CACHE / Path(msa_ref_b).name).write_bytes(right.replace("\n", "\r\n").encode())
    msa_ref_e = E.conditions["msa_file"]
    raw_e = b"key,sequence\n-1,RAW\n"  # E: the cache has exactly the registered file
    (CACHE / Path(msa_ref_e).name).write_bytes(raw_e)
    for job, content in ((B, right.encode()), (E, raw_e)):
        conditions = dict(job.conditions)
        conditions["msa_sha256"] = hashlib.sha256(content).hexdigest()
        job.conditions = conditions  # the registered job knows the file (scratch database only)
    s.commit()
    check("(the two test jobs refer to different MSA files)", msa_ref_a != msa_ref_b and A.conditions["msa_sha256"] is not None)

    # --- a dry run writes nothing
    out = WORK / "euler"
    dry = create_jobs(s, out, Settings(selector="missing_predictions"), dry_run=True)
    check("dry run: nothing written; A and B would be written again, A's MSA (another file than the registered one) would not be copied",
          not out.exists() and {names[A.id], names[B.id]} <= set(dry.recreated) and names[A.id] in dry.changed_msa_jobs and msa_ref_a in dry.changed_msa_files
          and names[B.id] not in dry.changed_msa_jobs and not dry.skipped, (dry.recreated[:3], dry.skipped))

    # --- the real thing
    jobs_before = s.scalar(select(func.count()).select_from(BoltzJob))
    preds_before = s.scalar(select(func.count()).select_from(BoltzPrediction))
    rep = create_jobs(s, out, Settings(selector="missing_predictions"), campaign="euler")
    check("A and B are written again, nothing is made new", {names[A.id], names[B.id]} <= set(rep.recreated) and not rep.created, (rep.recreated[:3], rep.skipped))
    check("A's MSA differs from the registered file: A is written, the file is not copied, and the report says so", names[A.id] in rep.changed_msa_jobs and not (out / msa_ref_a).exists() and msa_ref_a in rep.changed_msa_files)
    check("B's cache file has CRLF line endings but the registered hash is of the LF text: not a difference, the LF text is what is copied",
          (out / msa_ref_b).read_bytes() == right.encode() and names[B.id] not in rep.changed_msa_jobs)
    check("E's cache file is exactly the registered one: copied as it is; E has one missing seed", (out / msa_ref_e).read_bytes() == raw_e and names[E.id] in rep.recreated
          and names[E.id] not in rep.changed_msa_jobs and rep.msa_copied >= 2)
    folder_a, folder_b = out / names[A.id], out / names[B.id]
    meta_a, meta_b = json.loads((folder_a / "run.json").read_text()), json.loads((folder_b / "run.json").read_text())
    check("run.json is the registered one (same seeds, conditions, name) plus seeds_to_run and recreated",
          all(meta_a[k] == v for k, v in A.conditions.items()) and meta_a["seeds"] == A.seeds and meta_a["id"] == names[A.id]
          and meta_a["seeds_to_run"] == [x for x in A.seeds if x in a_missing] and set(meta_a) - set(A.conditions) == {"seeds_to_run", "recreated"}
          and "2 of 5 predictions missing" in meta_a["recreated"]["reason"] and meta_b["seeds_to_run"] == B.seeds, meta_a["seeds_to_run"])
    check("the input YAML is the one stored in the database, with LF line endings",
          (folder_a / meta_a["input_yaml"]).read_bytes() == A.input_yaml.encode() and b"\r" not in (folder_a / "run.json").read_bytes())
    manifest = json.loads((out / "manifest.json").read_text())
    entries = {e["id"]: e for e in manifest["jobs"]}
    check("the manifest lists only the missing seeds of a job", entries[names[A.id]]["seeds"] == meta_a["seeds_to_run"] and entries[names[B.id]]["seeds"] == B.seeds
          and manifest["n_jobs"] == len(rep.recreated) and C.id not in entries and names[C.id] not in entries, entries[names[A.id]])
    spec = importlib.util.spec_from_file_location("aars_runner", ROOT / "cluster" / "runner.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    tasks, info, _ = runner.build_tasks(out, manifest)
    check("... build_tasks of the runner gives one task per missing seed (and none for the seeds that exist)", len(tasks) == sum(len(e["seeds"]) for e in entries.values())
          and {info[t][1] for t in tasks if info[t][0] == names[A.id]} == set(a_missing) and not any(info[t][1] in set(A.seeds) - set(a_missing) for t in tasks if info[t][0] == names[A.id]))
    s.expire_all()
    check("nothing was registered again and no job or prediction changed in the database",
          rep.registration is not None and rep.registration.jobs_created == 0 and not rep.registration.conflicts and not rep.registration.skipped
          and s.scalar(select(func.count()).select_from(BoltzJob)) == jobs_before and s.scalar(select(func.count()).select_from(BoltzPrediction)) == preds_before
          and s.get(BoltzJob, A.id).seeds == meta_a["seeds"], vars(rep.registration))

    # --- a second run: the folders are there, nothing is overwritten
    before = {p: p.read_bytes() for p in out.rglob("*") if p.is_file() and p.name != "manifest.json"}
    rep2 = create_jobs(s, out, Settings(selector="missing_predictions"), campaign="euler")
    after = {p: p.read_bytes() for p in out.rglob("*") if p.is_file() and p.name != "manifest.json"}
    check("a second run recreates nothing, reports the folders as there already and changes no file", rep2.recreated == [] and {names[A.id], names[B.id]} <= set(rep2.existing) and before == after, (rep2.recreated, rep2.skipped))

    # --- a folder that differs from the registered job is never overwritten
    meta_a["seeds"] = [1, 2, 3, 4, 5]
    (folder_a / "run.json").write_text(json.dumps(meta_a))
    changed = (folder_a / "run.json").read_bytes()
    rep3 = create_jobs(s, out, Settings(selector="missing_predictions"))
    why = [v for k, v in rep3.skipped.items() if names[A.id] in k]
    check("a folder that differs (other seeds) is left untouched and the reason says what differs and what to do",
          (folder_a / "run.json").read_bytes() == changed and why and "differs from the registered job (seeds)" in why[0] and "delete the folder" in why[0] and names[A.id] not in rep3.recreated, why)
    shutil.rmtree(folder_a)
    (CACHE / Path(msa_ref_a).name).unlink()  # now A's MSA is not in the local cache at all
    rep4 = create_jobs(s, out, Settings(selector="missing_predictions"))
    check("after the folder is deleted it is written again from the database; an MSA that is not in the cache is reported, not a reason to skip",
          names[A.id] in rep4.recreated and json.loads((folder_a / "run.json").read_text())["seeds"] == A.seeds and msa_ref_a in rep4.missing_msa_files and names[A.id] in rep4.missing_msa_jobs)
    (folder_b / "run.json").unlink()
    rep5 = create_jobs(s, out, Settings(selector="missing_predictions"))
    check("a folder without run.json is not touched either", [v for k, v in rep5.skipped.items() if names[B.id] in k and "not a job folder" in v] and not (folder_b / "run.json").exists())

    # --- limit, and the creator's other output
    out2 = WORK / "euler_limit"
    rep6 = create_jobs(s, out2, Settings(selector="missing_predictions"), limit=1, campaign="euler")
    check("--limit takes the first job only", rep6.pairs == 1 and len(rep6.recreated) + len(rep6.skipped) == 1)

    # once the predictions are imported (a row per seed) the job is no longer selected
    for seed in a_missing:
        s.add(BoltzPrediction(job_id=A.id, seed=seed))
    s.commit()
    check("a job whose seeds all have a prediction is no longer selected", A.id not in {p.job_id for p in jobs_with_missing_predictions(s)})

# --- the script
env = dict(os.environ, AARS_DB_PATH=str(DB), AARS_MSA_DIR=str(CACHE))
p = subprocess.run([sys.executable, str(ROOT / "scripts" / "create_euler_jobs.py"), "--pairs", "missing_predictions", "--dry-run", "--out", str(WORK / "cli")],
                   env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
check("the script takes --pairs missing_predictions and says what it does", p.returncode == 0 and "'missing_predictions'" in p.stdout and "recreated" in p.stdout and "registered configuration is written again" in p.stdout
      and not (WORK / "cli").exists(), p.stdout[-600:])

shutil.rmtree(WORK, ignore_errors=True)
finish()
