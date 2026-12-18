"""Local simulation of the round-by-round runner with a fake boltz/sbatch. Usage: test_runner.py <short work dir>"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from _helpers import ROOT as PROJECT, check, finish  # noqa: E402 (also puts the project root on sys.path)

SP = Path(__file__).parent
WORK = Path(sys.argv[1]).resolve()
RUNNER = PROJECT / "cluster" / "runner.py"


def make_env(sleep="0.05", fail=""):
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    boltz = WORK / "boltz.cmd"
    boltz.write_text(f'@"{sys.executable}" "{SP / "fake_boltz.py"}" %*\r\n')
    sbatch = WORK / "sbatch.cmd"
    sbatch.write_text(f'@echo called %* >> "{WORK / "sbatch.log"}"\r\n@echo 4242\r\n')
    env = dict(os.environ, AARS_BOLTZ_CMD=str(boltz), AARS_SBATCH_CMD=str(sbatch), FAKE_BOLTZ_LOG=str(WORK / "boltz.jsonl"),
               FAKE_BOLTZ_SLEEP=sleep, FAKE_BOLTZ_FAIL_SEEDS=fail, SLURM_JOB_ID="900", SLURMD_NODENAME="node1",
               SLURM_JOB_PARTITION="gpu", AARS_RUNNER_LOG=str(WORK / "runner.log"))
    return env


def make_jobs(n_jobs=6, n_seeds=5, msa_for=(), server_jobs=()):
    from core.cluster.folders import write_manifest as _write_manifest
    from core.cluster.settings import Settings
    home = WORK / "h"
    (home / "msa").mkdir(parents=True)
    jobs = []
    for j in range(n_jobs):
        job = f"j{j}"
        seeds = [1000 * (j + 1) + s for s in range(n_seeds)]
        folder = home / job
        folder.mkdir()
        server = job in server_jobs
        msa_ref = f"msa/{job}.csv" if job in msa_for else None
        yaml = "sequences:\n  - protein:\n      id: [A]\n      sequence: AAAA\n" + (f"      msa: {msa_ref}\n" if msa_ref else "")
        (folder / f"{job}.yaml").write_text(yaml)
        (folder / "run.json").write_text(json.dumps({
            "kind": "euler-job", "schema": 2, "id": job, "synthetase_id": j, "substrate_id": j, "predictions": n_seeds, "seeds": seeds,
            "input_yaml": f"{job}.yaml", "msa": "cached" if msa_ref else ("server" if server else "single-sequence"),
            "msa_file": msa_ref, "boltz_args": ["--use_potentials", "--sampling_steps", "250"] + (["--use_msa_server"] if server else [])}))
        jobs.append((job, seeds))
    _write_manifest(home, Settings())
    return home, jobs


def runner(home, extra=(), env=None, wait=True):
    cmd = [sys.executable, str(RUNNER), "--home-dir", str(home), "--scratch-dir", str(WORK / "s"), "--max-runtime-minutes", "0",
           "--hard-stop-minutes", "0", "--no-resubmit", "--heartbeat-seconds", "1", *extra]
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    if not wait:
        return p
    out, _ = p.communicate(timeout=300)
    return p.returncode, out


def invocations():
    path = WORK / "boltz.jsonl"
    return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []


def result_of(job):
    return json.loads((WORK / "s" / job / "result.json").read_text())


def state(home):
    return json.loads((home / "claims.json").read_text())


# ---- 1. manifest has the seeds; one runner works in rounds
env = make_env()
home, jobs = make_jobs()
manifest = json.loads((home / "manifest.json").read_text())
check("manifest lists the seeds of each job", all(e["seeds"] == dict(jobs)[e["id"]] for e in manifest["jobs"]))
code, out = runner(home, env=env)
inv = invocations()
order = [(i["stem"], i["seed"]) for i in inv]
expected = [(job, seeds[r]) for r in range(5) for job, seeds in jobs]
check("single runner: exit 0", code == 0, out[-500:])
check("single runner: 30 predictions in round order (all pairs get one before any gets a second)", order == expected, str(order[:8]))
check("single runner: every job has 5 predictions and status finished",
      all(result_of(j)["predictions_done"] == 5 and result_of(j)["status"] == "finished" and len(result_of(j)["runs"]) == 5 for j, _ in jobs))
check("successful predictions leave no claims or failures in result.json",
      all(result_of(j)["claims"] == [] and result_of(j).get("failures", []) == [] for j, _ in jobs))
check("run records carry the seed and Slurm info",
      all(r["seed"] in dict(jobs)[j] and r["slurm"]["SLURM_JOB_ID"] == "900" for j, _ in jobs for r in result_of(j)["runs"].values()))
st = state(home)
check("state: 30 predictions done, no claims left", len(st["done"]) == 30 and not st["claims"], str(st)[:300])
code, out = runner(home, env=env)
check("rerun does nothing", code == 0 and len(invocations()) == 30 and "0 Boltz run(s)" in out, out[-300:])
code, out = runner(home, ["--status"], env=env)
check("--status shows rounds", "round 1: 6 of 6" in out and "round 5: 6 of 6" in out and "30" in out, out)

# ---- 2. several runners at once
env = make_env(sleep="0.3")
home, jobs = make_jobs(n_jobs=8)
procs = [runner(home, env=env, wait=False) for _ in range(5)]
outs = [p.communicate(timeout=300)[0] for p in procs]
inv = invocations()
keys = [(i["stem"], i["seed"]) for i in inv]
check("5 runners: every prediction ran exactly once", len(keys) == 40 and len(set(keys)) == 40, f"{len(keys)} runs, {len(set(keys))} distinct")
check("5 runners: all exit 0", all(p.returncode == 0 for p in procs), outs[0][-300:])
check("5 runners: result.json complete for every job (no lost updates)",
      all(result_of(j)["predictions_done"] == 5 and len(result_of(j)["runs"]) == 5 and result_of(j)["claims"] == [] and result_of(j)["status"] == "finished" for j, _ in jobs),
      str([(j, len(result_of(j)["runs"]), result_of(j)["claims"]) for j, _ in jobs]))
check("5 runners: the work was shared between several processes", len({i["pid"] for i in inv}) >= 3, str(len({i["pid"] for i in inv})))
first_round = {(i["stem"]) for i in inv[:8]}
check("5 runners: first 8 predictions belong to 8 different jobs", len(first_round) == 8, str(first_round))
check("no lock or temp files left", not list((WORK / "h").glob("claims.lock*")) and not list((WORK / "s").rglob("*.tmp")) and not list((WORK / "s").rglob("result.lock")))

# ---- 3. existing output is skipped
env = make_env()
home, jobs = make_jobs(n_jobs=3)
for job, seeds in jobs[:2]:
    for seed in seeds[:2]:
        d = WORK / "s" / job / f"seed-{seed}" / "boltz_results_x" / "predictions" / "x"
        d.mkdir(parents=True)
        (d / "x_model_0.cif").write_text("data_")
code, out = runner(home, env=env)
inv = invocations()
check("existing predictions are not run again", len(inv) == 15 - 4 and not any(i["seed"] in (jobs[0][1][0], jobs[0][1][1]) for i in inv), str(len(inv)))
check("those predictions count as done", len(state(home)["done"]) == 15)

# ---- 5. failures: one seed fails 3 times, others go on, Slurm info is kept
env = make_env(fail="2002")
home, jobs = make_jobs(n_jobs=3)
code, out = runner(home, env=env)
inv = invocations()
check("failing seed is tried 3 times, the rest completes", sum(1 for i in inv if i["seed"] == 2002) == 3 and len(inv) == 17, f"{len(inv)} runs")
r = result_of("j1")
f = r.get("failures", [])
check("given up after 3 failures: job status failed, 4 predictions, listed under failures",
      r["status"] == "failed" and r["predictions_done"] == 4 and len(f) == 1 and f[0]["seed"] == 2002 and f[0]["attempts"] == 3
      and f[0]["slurm"].get("SLURMD_NODENAME") == "node1" and "exited with code 1" in f[0]["error"]
      and [h["attempt"] for h in f[0]["history"]] == [1, 2, 3] and all(h["slurm"]["SLURM_JOB_ID"] == "900" for h in f[0]["history"]), json.dumps(r)[:700])
check("given up: not left in claims; claims empty once all 5 seeds were tried", r["claims"] == [], str(r["claims"]))
code, out = runner(home, ["--list-failed"], env=env)
check("--list-failed names the prediction with Slurm job, node and log", "j1#2002" in out and "node1" in out and "900" in out and "runner.log" in out and "1 failed" in out, out)
code, out = runner(home, ["--status"], env=env)
check("--status counts it as failed", "failed (max attempts)" in out and "1" in out and "round 3: 2 of 3" in out, out)
env2 = dict(env, FAKE_BOLTZ_FAIL_SEEDS="")
code, out = runner(home, ["--reset-failed"], env=env2)
check("--reset-failed reopens it", "1 failed" in out, out)
before = len(invocations())
code, out = runner(home, env=env2)
check("after the reset only the failed prediction runs, and succeeds", len(invocations()) - before == 1 and result_of("j1")["status"] == "finished" and result_of("j1")["predictions_done"] == 5, out[-300:])

# ---- 6. missing MSA: the job is blocked once, none of its seeds runs, one entry
env = make_env()
home, jobs = make_jobs(n_jobs=3, msa_for=("j1", "j2"))
(home / "msa" / "j2.csv").write_text("key,sequence\n-1,AAAA\n")
code, out = runner(home, env=env)
inv = invocations()
check("missing MSA: no prediction of that job ran, the others did", not any(i["stem"] == "j1" for i in inv) and sum(1 for i in inv if i["stem"] == "j2") == 5 and sum(1 for i in inv if i["stem"] == "j0") == 5)
check("missing MSA: cached MSA path is absolute in the input copy", all(i["msa"].startswith("msa:") and "j2.csv" in i["msa"] and Path(i["msa"].split(":", 1)[1].strip().strip('"')).is_absolute() for i in inv if i["stem"] == "j2"), str([i["msa"] for i in inv if i["stem"] == "j2"][:1]))
att = state(home)["attempts"]
check("missing MSA: one job-level entry (not one per seed)", list(att) == ["j1"] and att["j1"]["skipped_before_start"] and att["j1"]["slurm"]["SLURM_JOB_ID"] == "900", str(att))
r = result_of("j1")
check("missing MSA: result.json lists it under failures with the Slurm info, not in claims",
      r["status"] == "failed" and r["claims"] == [] and r["failures"][0]["skipped_before_start"] and r["failures"][0]["slurm"]["host"] and r["failures"][0]["seed"] is None, json.dumps(r)[:400])
code, out = runner(home, ["--list-failed"], env=env)
check("--list-failed shows the blocked job once, for all seeds", out.count("j1 (all seeds)") == 1 and "1 failed" in out, out)
(home / "msa" / "j1.csv").write_text("key,sequence\n-1,AAAA\n")
code, out = runner(home, ["--reset-failed"], env=env)
code2, out2 = runner(home, env=env)
check("after copying the MSA and --reset-failed the job runs", sum(1 for i in invocations() if i["stem"] == "j1") == 5 and result_of("j1")["status"] == "finished" and result_of("j1")["failures"] == [], out2[-300:])

# ---- 7. dead runner: stale claim on one prediction
env = make_env()
home, jobs = make_jobs(n_jobs=2)
dead = f"{jobs[0][0]}#{jobs[0][1][0]}"
(home / "claims.json").write_text(json.dumps({"version": 1, "done": {}, "attempts": {}, "claims": {dead: {
    "token": "dead", "slurm": {"SLURM_JOB_ID": "555", "host": "deadnode", "pid": "1"}, "claimed_at": "t", "heartbeat": time.time() - 99999, "attempt": 1}}}))
code, out = runner(home, env=env)
check("dead runner's prediction is taken again", any(i["seed"] == jobs[0][1][0] for i in invocations()) and len(state(home)["done"]) == 10)

# ---- 8. runtime limit: stops taking predictions, resubmits only if some are left
env = make_env(sleep="1")
home, jobs = make_jobs(n_jobs=3)
cmd = [sys.executable, str(RUNNER), "--home-dir", str(home), "--scratch-dir", str(WORK / "s"), "--max-runtime-minutes", "0.03",
       "--hard-stop-minutes", "0", "--heartbeat-seconds", "1"]
p = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
n = len(invocations())
check("runtime limit: stopped early, then resubmitted", 0 < n < 15 and (WORK / "sbatch.log").exists() and "submitted the next runner" in p.stdout, p.stdout[-400:])
env = make_env(sleep="0.05")
home, jobs = make_jobs(n_jobs=2)
cmd = [c if c != "0.03" else "0.5" for c in cmd]
p = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
check("everything done before the limit: no resubmit", not (WORK / "sbatch.log").exists() and len(invocations()) == 10, p.stdout[-300:])

# ---- 9. job made for the MSA server: first prediction asks, the others reuse its MSA
env = make_env()
home, jobs = make_jobs(n_jobs=2, server_jobs=("j0",))
code, out = runner(home, env=env)
inv = [i for i in invocations() if i["stem"] == "j0"]
check("server job: only the first prediction uses the server", [i["server"] for i in sorted(inv, key=lambda i: i["t"])] == [True, False, False, False, False], str([(i["seed"], i["server"]) for i in inv]))
check("server job: later predictions get the fetched MSA by absolute path", all("fetched.csv" in i["msa"] and Path(i["msa"].split(":", 1)[1].strip().strip('"')).is_absolute() for i in inv if not i["server"]), str([i["msa"] for i in inv]))


# ---- 10. claims / failures bookkeeping step by step (calls the runner's functions directly)
import importlib.util
import types

spec = importlib.util.spec_from_file_location("aars_runner", RUNNER)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
env = make_env()
home, jobs = make_jobs(n_jobs=2)
os.environ.update(env)
os.environ["SLURM_JOB_ID"] = "901"
coord = mod.Coordinator(home, 10800, 3)
rargs = types.SimpleNamespace(heartbeat_seconds=1, max_attempts=3)
boltz_cmd = env["AARS_BOLTZ_CMD"]
scratch = WORK / "s"


def attempt_once(job, seed):
    task = mod.task_id(job, seed)
    claim = coord.claim_next([task], lambda t: ("ok", None))
    assert claim and claim[0] == task, claim
    mod.run_task(rargs, coord, home, scratch, boltz_cmd, job, seed, claim[1])
    return json.loads((scratch / job / "result.json").read_text())


seed0 = jobs[0][1][0]
os.environ["FAKE_BOLTZ_FAIL_SEEDS"] = str(seed0)
r1 = attempt_once("j0", seed0)
check("1st failure: kept in claims (it will be retried), no failure entry yet",
      [c["attempt"] for c in r1["claims"]] == [1] and r1["claims"][0]["outcome"] == "failed" and r1.get("failures", []) == [], json.dumps(r1)[:400])
r2 = attempt_once("j0", seed0)
check("2nd failure: two claims for the seed", [c["attempt"] for c in r2["claims"]] == [1, 2] and r2.get("failures", []) == [])
os.environ["FAKE_BOLTZ_FAIL_SEEDS"] = ""
r3 = attempt_once("j0", seed0)
check("failed twice, then succeeded: the claims are removed", r3["claims"] == [] and r3.get("failures", []) == [] and r3["runs"][str(seed0)]["status"] == "finished", json.dumps(r3)[:400])

seed1 = jobs[1][1][0]
os.environ["FAKE_BOLTZ_FAIL_SEEDS"] = str(seed1)
for n in (1, 2):
    r = attempt_once("j1", seed1)
r = attempt_once("j1", seed1)
check("3rd failure: moved from claims to failures", r["claims"] == [] and len(r["failures"]) == 1 and r["failures"][0]["attempts"] == 3, json.dumps(r)[:500])
# another seed of the same job fails once: a pending claim next to the failure entry
seed_b = jobs[1][1][1]
os.environ["FAKE_BOLTZ_FAIL_SEEDS"] = str(seed_b)
r = attempt_once("j1", seed_b)
check("pending retry of another seed sits in claims, the given-up seed stays in failures",
      [c["seed"] for c in r["claims"]] == [seed_b] and [f["seed"] for f in r["failures"]] == [seed1], json.dumps(r)[:500])
os.environ["FAKE_BOLTZ_FAIL_SEEDS"] = ""
r = attempt_once("j1", seed_b)
check("then it succeeds: its claim is removed, the other failure stays", r["claims"] == [] and [f["seed"] for f in r["failures"]] == [seed1])
for s in jobs[1][1][2:]:
    r = attempt_once("j1", s)
check("all 5 seeds tried (4 done, 1 given up): claims empty, failure listed, status failed",
      r["claims"] == [] and len(r["failures"]) == 1 and r["predictions_done"] == 4 and r["status"] == "failed", json.dumps(r)[:500])
# the given-up seed is reopened (--reset-failed) and now works: the failure entry disappears
coord.reset_failed([mod.task_id("j1", seed1)])
r = attempt_once("j1", seed1)
check("given-up seed succeeds after a reset: failures empty, job finished", r["failures"] == [] and r["claims"] == [] and r["status"] == "finished" and r["predictions_done"] == 5, json.dumps(r)[:500])

# ---- 11. Boltz exits with an error after it wrote the structure: the seed is not "done", it is tried again (the bug was: a structure
#         that existed was counted as done even though the run was recorded as failed, so it was never retried or recorded as finished)
def seed_dir_of(job, seed):
    return WORK / "s" / job / f"seed-{seed}"


env = make_env(fail="")
env["FAKE_BOLTZ_FAIL_AFTER_OUTPUT"] = "2002"
home, jobs = make_jobs(n_jobs=3)
code, out = runner(home, env=env)
inv = invocations()
r = result_of("j1")
check("structure written, then exit 1: the seed is tried 3 times, not counted as done after the first", sum(1 for i in inv if i["seed"] == 2002) == 3 and len(inv) == 17, f"{len(inv)} runs")
check("... the structure of the failed run is not counted: 4 predictions, job failed, seed listed under failures",
      r["status"] == "failed" and r["predictions_done"] == 4 and [f["seed"] for f in r["failures"]] == [2002] and r["runs"]["2002"]["status"] == "failed"
      and seed_dir_of("j1", 2002).is_dir() and "j1#2002" not in state(home)["done"], json.dumps(r)[:500])
check("... the 2nd and 3rd run replace the output (--override)", [i["override"] for i in inv if i["seed"] == 2002] == [False, True, True], str([i["override"] for i in inv if i["seed"] == 2002]))
code, out = runner(home, ["--list-failed"], env=env)
check("--list-failed names it", "j1#2002" in out and "1 failed" in out, out)
env_ok = dict(env, FAKE_BOLTZ_FAIL_AFTER_OUTPUT="")
code, out = runner(home, ["--reset-failed"], env=env_ok)
check("--reset-failed alone leaves the output where it is (folder and run record)", "1 failed" in out and seed_dir_of("j1", 2002).is_dir() and result_of("j1")["runs"]["2002"]["status"] == "failed" and "removed" not in out, out)
before = len(invocations())
code, out = runner(home, env=env_ok)
r = result_of("j1")
check("the next runner runs it again (it does not take the failed run's structure), records it finished and the job finishes",
      len(invocations()) - before == 1 and invocations()[-1]["override"] is True and r["runs"]["2002"]["status"] == "finished" and r["failures"] == [] and r["status"] == "finished" and r["predictions_done"] == 5
      and "j1#2002" in state(home)["done"] and "recorded as 'failed' but left a structure" in out, out[-400:])
code, out = runner(home, env=env_ok)
check("and now it is done for good: a rerun does nothing", len(invocations()) - before == 1 and "0 Boltz run(s)" in out, out[-200:])

# a structure without any run record (copied by hand) still counts as done; one the runner recorded as finished too (section 3 and 1)

# ---- 12. --reset-failed --clean
code, out = runner(home, ["--clean"], env=env_ok)
check("--clean alone is refused", code == 2 and "--clean only works together with --reset-failed" in out, out)

env = make_env(fail="")
env["FAKE_BOLTZ_FAIL_AFTER_OUTPUT"] = "2002"
env["FAKE_BOLTZ_FAIL_SEEDS"] = "3001"
home, jobs = make_jobs(n_jobs=3)
code, out = runner(home, env=env)
j2_other = seed_dir_of("j2", 3000)
check("start: j1 seed 2002 failed with a structure, j2 seed 3001 failed without one; both are given up",
      sorted(f["seed"] for j in ("j1", "j2") for f in result_of(j)["failures"]) == [2002, 3001] and seed_dir_of("j1", 2002).is_dir() and seed_dir_of("j2", 3001).is_dir() and j2_other.is_dir())
env_ok = dict(env, FAKE_BOLTZ_FAIL_AFTER_OUTPUT="", FAKE_BOLTZ_FAIL_SEEDS="")
files_other = sorted(p.name for p in j2_other.rglob("*"))
code, out = runner(home, ["--reset-failed", "--clean"], env=env_ok)
check("--clean says what it removed: the seed folders (one with the structure of the failed run), the entries in result.json",
      "2 failed" in out and "j1#2002: removed seed-2002" in out and "with a structure of the failed run" in out and "j2#3001: removed seed-3001" in out and "removed its entries from result.json" in out, out)
r1, r2 = result_of("j1"), result_of("j2")
check("the seed folders are gone, their run records and failure entries too; the other seeds are untouched",
      not seed_dir_of("j1", 2002).exists() and not seed_dir_of("j2", 3001).exists() and "2002" not in r1["runs"] and "3001" not in r2["runs"]
      and r1["failures"] == [] and r2["failures"] == [] and sorted(p.name for p in j2_other.rglob("*")) == files_other and len(r1["runs"]) == 4 and len(r2["runs"]) == 4, json.dumps(r1)[:400])
check("the job status no longer says failed (4 of 5 predictions: partial)", r1["status"] == "partial" and r1["predictions_done"] == 4 and r2["status"] == "partial")
before = len(invocations())
code, out = runner(home, env=env_ok)
inv = invocations()[before:]
check("the next runner runs both from nothing (no --override: no output left) and the jobs finish",
      sorted(i["seed"] for i in inv) == [2002, 3001] and not any(i["override"] for i in inv) and result_of("j1")["status"] == "finished" and result_of("j2")["status"] == "finished"
      and result_of("j1")["predictions_done"] == 5, out[-300:])

# a job that was blocked before it started (missing MSA): --clean removes its failure entry; there is no folder to delete
env = make_env()
home, jobs = make_jobs(n_jobs=3, msa_for=("j1",))
code, out = runner(home, env=env)
check("start: j1 is blocked, nothing ran for it", not any(i["stem"] == "j1" for i in invocations()) and result_of("j1")["failures"][0]["skipped_before_start"] and not (WORK / "s" / "j1" / "seed-2000").exists())
(home / "msa" / "j1.csv").write_text("key,sequence\n-1,AAAA\n")
code, out = runner(home, ["--reset-failed", "--clean"], env=env)
check("blocked job: --clean removes its failure entry and says so", "j1 (all seeds): removed its entries from result.json" in out and result_of("j1")["failures"] == [], out)
code, out = runner(home, env=env)
check("then the job runs", sum(1 for i in invocations() if i["stem"] == "j1") == 5 and result_of("j1")["status"] == "finished" and result_of("j1")["failures"] == [], out[-300:])

# --reset-failed --clean never touches a prediction that is fine, and does nothing when nothing failed
env = make_env()
home, jobs = make_jobs(n_jobs=2)
code, out = runner(home, env=env)
files_all = sorted(str(p.relative_to(WORK / "s")) for p in (WORK / "s").rglob("*"))
code, out = runner(home, ["--reset-failed", "--clean"], env=env)
check("nothing failed: nothing is reset and nothing is deleted", "0 failed" in out and sorted(str(p.relative_to(WORK / "s")) for p in (WORK / "s").rglob("*")) == files_all, out)

shutil.rmtree(WORK, ignore_errors=True)
finish()
