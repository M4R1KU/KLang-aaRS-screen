"""Test the Boltz results importer on a scratch database (AARS_DB_PATH) with a synthetic Euler scratch tree
and the job configurations of the fixture. Usage: AARS_DB_PATH=<scratch copy> test_import.py <work dir>"""
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from _helpers import FIXTURE_JOBS, ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
os.chdir(ROOT)
SCRIPT = ROOT / "scripts" / "import_boltz_results.py"


def run(*args):
    p = subprocess.run([sys.executable, str(SCRIPT), *args], env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
    return p.returncode, p.stdout


def counts():
    import sqlite3
    con = sqlite3.connect(DB)
    out = {t: con.execute(f"select count(*) from {t}").fetchone()[0] for t in ("boltz_campaign", "boltz_msa", "boltz_job", "boltz_chain", "boltz_prediction", "boltz_structure", "boltz_affinity")}
    con.close()
    return out


def tree_files(path):
    return sorted(str(p.relative_to(path)) for p in Path(path).rglob("*") if p.is_file()) if Path(path).exists() else []


# ---------------------------------------------------------------- synthetic Euler tree from 5 real job configs
shutil.rmtree(WORK, ignore_errors=True)
jobs_dir, scratch, structs, msa = WORK / "jobs", WORK / "scratch", WORK / "structs", WORK / "msa"
for d in (jobs_dir, scratch, msa):
    d.mkdir(parents=True)
real = sorted(p for p in FIXTURE_JOBS.iterdir() if p.is_dir())[:6]
names = [p.name for p in real]
for p in real:
    shutil.copytree(p, jobs_dir / p.name)
bad = names[3]
cfg = json.loads((jobs_dir / bad / "run.json").read_text())
cfg["synthetase_name"] = "WrongName"  # the id exists but is another synthetase
(jobs_dir / bad / "run.json").write_text(json.dumps(cfg))
manifest = {"schema": 2, "generated_at": "2026-10-21T16:10:11", "settings": {"selector": "tested"}, "n_jobs": 6, "jobs": [{"id": n, "seeds": json.loads((jobs_dir / n / "run.json").read_text())["seeds"]} for n in names]}
(jobs_dir / "manifest.json").write_text(json.dumps(manifest))


def seeds_of(job):
    return json.loads((jobs_dir / job / "run.json").read_text())["seeds"]


def write_prediction(job, seed, score, affinity=False, cif="data_x\n", models=(0,), finished=True):
    seed_dir = scratch / job / f"seed-{seed}"
    if finished:
        pred = seed_dir / f"boltz_results_{job}" / "predictions" / job
        pred.mkdir(parents=True, exist_ok=True)
        for m in models:
            (pred / f"{job}_model_{m}.cif").write_text(cif + f"model {m}\n")
            (pred / f"confidence_{job}_model_{m}.json").write_text(json.dumps({
                "confidence_score": score, "ptm": 0.8, "iptm": 0.7, "ligand_iptm": 0.9, "protein_iptm": 0.6, "complex_plddt": 0.75,
                "complex_iplddt": 0.7, "complex_pde": 1.1, "complex_ipde": 3.3, "chains_ptm": {"0": 0.8}, "pair_chains_iptm": {"0": {"1": 0.5}}}))
        if affinity:
            (pred / f"affinity_{job}.json").write_text(json.dumps({"affinity_pred_value": -1.5, "affinity_probability_binary": 0.4, "affinity_pred_value1": -1.4, "affinity_probability_binary1": 0.3, "affinity_pred_value2": -1.6, "affinity_probability_binary2": 0.5}))
    else:
        seed_dir.mkdir(parents=True, exist_ok=True)


def write_result(job, seeds, extra_runs=None):
    runs = {str(s): {"seed": s, "attempt": 1, "slurm": {"SLURM_JOB_ID": "777", "SLURMD_NODENAME": "eu-g6-9", "SLURM_JOB_PARTITION": "gpu", "host": "eu-g6-9", "pid": "1"},
                     "msa": "cached", "started_at": "2026-10-22T10:00:00", "finished_at": "2026-10-22T10:05:30", "duration_s": 330.0, "command": ["boltz", "predict"], "status": "finished"} for s in seeds}
    (scratch / job).mkdir(parents=True, exist_ok=True)
    (scratch / job / "result.json").write_text(json.dumps({"id": job, "runs": runs, "claims": []}))


s0, s1, s4 = seeds_of(names[0]), seeds_of(names[1]), seeds_of(names[4])
for i, s in enumerate(s0[:3]):
    write_prediction(names[0], s, 0.70 + i / 100, affinity=(i == 0))
write_result(names[0], s0[:3])
write_prediction(names[0], s0[3], None, finished=False)  # the runner recorded this seed as failed
result0 = json.loads((scratch / names[0] / "result.json").read_text())
result0["runs"][str(s0[3])] = {"seed": s0[3], "status": "failed"}
(scratch / names[0] / "result.json").write_text(json.dumps(result0))
(scratch / "zz_unknown__job").mkdir()  # a job folder nobody registered
write_prediction(names[1], s1[0], 0.6)
write_prediction(names[1], s1[1], None, finished=False)  # unfinished
(scratch / names[1] / "seed-123456789").mkdir()  # not one of the job's seeds
write_result(names[1], s1[:1])
write_prediction(bad, seeds_of(bad)[0], 0.5)  # job with the wrong synthetase name
write_result(bad, seeds_of(bad)[:1])
# names[2], names[5]: not started
for s in s4:
    write_prediction(names[4], s, 0.8)
write_result(names[4], s4)
(scratch / "logs").mkdir()
msa_ref = json.loads((jobs_dir / names[4] / "run.json").read_text())["msa_file"]
(msa / Path(msa_ref).name).write_text("key,sequence\n-1,AAAA\n0,AAAB\n1,AAAC\n")

before = counts()
check("start: no boltz rows", sum(before.values()) == 0, before)

# ---------------------------------------------------------------- path validation
code, out = run("--scratch-dir", str(WORK / "nope"), "--jobs-dir", str(jobs_dir), "--dry-run")
check("missing scratch folder: clear error", code == 1 and "scratch folder not found" in out and "mapped" in out, out)
code, out = run("--scratch-dir", str(scratch), "--jobs-dir", str(WORK / "nojobs"), "--dry-run")
check("missing jobs folder: clear error", code == 1 and "manifest.json" in out, out)
code, out = run()
check("nothing to import: clear error", code == 1 and "nothing to import" in out, out)

# ---------------------------------------------------------------- dry run writes nothing
files_before = tree_files(structs)
code, out = run("--scratch-dir", str(scratch), "--jobs-dir", str(jobs_dir), "--msa-dir", str(msa), "--structure-dir", str(structs), "--dry-run")
check("dry run: lists the jobs, would import 3+1+5 predictions", "would import" in out and "Predictions would be imported: 9" in out, out)
check("dry run: nothing in the database, no structure files", counts() == before and tree_files(structs) == files_before)
check("dry run: reports the skipped job, the foreign seed and the unfinished one",
      "SKIPPED" in out and "WrongName" in out and "1 prediction folder(s) have a seed" in out and "1 prediction folder(s) not finished yet" in out and "2 job(s) without results" in out, out)
summary = out[out.index("Left out, and why:"):]
check("every skip names the job (and the seed) and says why: foreign seed, with the seeds the job was registered with",
      f"{names[1]} seed 123456789: seed 123456789 is not one of the" in summary and "seed(s) the job was registered with" in summary, summary)
check("... a seed the runner has no record of yet (still queued or running)", f"{names[1]} seed {s1[1]}: the runner has not recorded it as finished" in summary and "no run record" in summary, summary)
check("... a seed the runner recorded as failed", f"{names[0]} seed {s0[3]}: the runner recorded this seed as 'failed'" in summary and "recorded as failed or interrupted" in summary and "resubmit" in summary, summary)
check("... a job whose configuration does not match the database", f"{bad}: its configuration does not match the database" in summary and "WrongName" in summary, summary)
check("... jobs that have no folder in scratch yet", f"{names[2]}: there is no folder for it in the scratch folder yet" in summary and f"{names[5]}: there is no folder" in summary, summary)
check("... a job folder nobody registered", "zz_unknown__job: the folder is in scratch, but no job of this name is registered" in summary and "manifest.json of the jobs folder" in summary and "scripts/create_euler_jobs.py" in summary, summary)
check("the log says it at the moment it skips (jobs and seeds that need attention only)",
      f"[skipped     ] {names[1]} seed 123456789  seed 123456789 is not one of" in out and f"[skipped     ] {bad}  its configuration" in out and f"[skipped     ] {names[2]}" not in out, out)
from core.appsettings import get  # noqa: E402
from core.importers.boltz_results import Skip, describe_skips  # noqa: E402
ATTENTION_LISTED, WAITING_LISTED = get("importer.attention_listed"), get("importer.waiting_listed")
lines = describe_skips([Skip(f"job{i}", i, "foreign_seed", "r") for i in range(ATTENTION_LISTED + 5)] + [Skip(f"w{i}", None, "not_started", "r") for i in range(WAITING_LISTED + 3)])
check("long lists are cut: the ones that need attention at 25 (pointing to the log), the waiting ones at 5", sum(l.startswith("  job") for l in lines) == ATTENTION_LISTED and sum(l.startswith("  w") for l in lines) == WAITING_LISTED
      and "  ... and 5 more (every one is in the log above)" in lines and "  ... and 3 more" in lines, lines)

# ---------------------------------------------------------------- real import
code, out = run("--scratch-dir", str(scratch), "--jobs-dir", str(jobs_dir), "--msa-dir", str(msa), "--structure-dir", str(structs))
c = counts()
check("import: 3 jobs, 9 predictions, 9 structures, 1 affinity, 1 msa, 1 campaign (exit 1 because one job was skipped)",
      code == 1 and c["boltz_job"] == 3 and c["boltz_prediction"] == 9 and c["boltz_structure"] == 9 and c["boltz_affinity"] == 1 and c["boltz_msa"] == 1 and c["boltz_campaign"] == 1, (code, c, out[-600:]))

from sqlalchemy import select
from sqlalchemy.orm import Session
from core.db import engine
from core.models import BoltzCampaign, BoltzJob, BoltzMsa

with Session(engine) as s:
    camp = s.scalar(select(BoltzCampaign))
    check("campaign: name, source, settings, creation time", camp.name == "euler" and camp.source == "euler" and camp.settings == {"selector": "tested"} and str(camp.created_at).startswith("2026-10-21 16:10:11") and camp.boltz_version, (camp.name, camp.settings, camp.created_at, camp.boltz_version))
    job = s.scalar(select(BoltzJob).where(BoltzJob.job_name == names[0]))
    config = json.loads((jobs_dir / names[0] / "run.json").read_text())
    check("job: entities, form, state, SMILES per chain, seeds, args, YAML, conditions",
          job.synthetase.name == config["synthetase_name"] and job.substrate_id == config["substrate_id"]
          and len(job.protein_sequence.sequence) == config["sequence_length"] and job.protein_sequence.sequence in job.input_yaml
          and len(job.trna_sequence.sequence) == config["trna_length"] and job.trna_sequence.kind == "rna" and job.substrate_form == config["substrate_form"] and job.oligomeric_state == config["oligomeric_state"]
          and job.ligand_smiles_by_chain == config["ligand_smiles_by_chain"] and job.seeds == config["seeds"] and job.sampling_steps == 250 and job.use_potentials == 1
          and job.input_yaml == (jobs_dir / names[0] / config["input_yaml"]).read_text() and job.conditions["id"] == names[0] and job.selection_reason == config["selection"]["reason"]
          and job.msa_mode == config["msa"])
    roles = {(c.chain_id, c.role, c.protomer_index) for c in job.chains}
    check("chains: roles and protomer index", ("A", "protein", 0) in roles and ("B", "protein", 1) in roles and ("F", "substrate", 1) in roles, sorted(roles))
    preds = sorted(job.predictions, key=lambda p: p.seed)
    p0 = preds[0]
    check("prediction: seed, times, duration, Slurm info, command, source folder",
          p0.seed == s0[0] and str(p0.started_at) == "2026-10-22 10:00:00" and p0.duration_s == 330.0 and p0.slurm_job_id == "777" and p0.slurm_node == "eu-g6-9"
          and p0.slurm_partition == "gpu" and p0.host == "eu-g6-9" and p0.command == ["boltz", "predict"] and str(scratch) in p0.source_dir)
    st = p0.structures[0]
    check("structure: scores, chain JSON, model index", st.model_index == 0 and st.confidence_score == 0.70 and st.ligand_iptm == 0.9 and st.complex_ipde == 3.3 and st.chains_ptm == {"0": 0.8} and st.pair_chains_iptm == {"0": {"1": 0.5}})
    check("affinity: values and binder chain", st.affinity and st.affinity.affinity_pred_value == -1.5 and st.affinity.affinity_pred_value2 == -1.6 and st.affinity.binder_chain_id == config["chains"]["substrate"][0] and preds[1].structures[0].affinity is None)
    stored = structs / st.structure_path
    check("structure file: stored under campaign/job/seed, gunzips to the original, hash and size match",
          st.structure_path == f"euler/{names[0]}/seed-{s0[0]}.cif.gz" and stored.is_file()
          and hashlib.sha256(gzip.decompress(stored.read_bytes())).hexdigest() == st.structure_sha256 and len(gzip.decompress(stored.read_bytes())) == st.size_bytes
          and gzip.decompress(stored.read_bytes()).startswith(b"data_x"))
    msa_row = s.scalar(select(BoltzMsa))
    j4 = s.scalar(select(BoltzJob).where(BoltzJob.job_name == names[4]))
    check("MSA row: key, sequence link, hash, number of alignments, linked from the job",
          msa_row.sequence_key == Path(msa_ref).stem and msa_row.input_sequence_id == j4.protein_sequence_id and msa_row.n_alignments == 3
          and msa_row.file_sha256 == hashlib.sha256((msa / Path(msa_ref).name).read_bytes()).hexdigest() and j4.msa_id == msa_row.id)
    check("the skipped job and the not started jobs have no rows", s.scalar(select(BoltzJob).where(BoltzJob.job_name.in_([bad, names[2], names[5]]))) is None)

# ---------------------------------------------------------------- idempotency and incremental import
files_after = tree_files(structs)
code, out = run("--scratch-dir", str(scratch), "--jobs-dir", str(jobs_dir), "--msa-dir", str(msa), "--structure-dir", str(structs))
check("second import: nothing new, nothing changed", counts() == c and tree_files(structs) == files_after and "Predictions imported: 0 (9 already" in out, out[-500:])
write_prediction(names[1], s1[1], 0.55)  # the unfinished one is done now
write_prediction(names[1], s1[2], 0.65, affinity=True)
write_result(names[1], s1[:3])
code, out = run("--scratch-dir", str(scratch), "--jobs-dir", str(jobs_dir), "--msa-dir", str(msa), "--structure-dir", str(structs))
c2 = counts()
check("later import adds only the new predictions to the existing job", c2["boltz_prediction"] == 11 and c2["boltz_job"] == 3 and c2["boltz_structure"] == 11 and c2["boltz_affinity"] == 2, (c2, out[-400:]))

# ---------------------------------------------------------------- every real job configuration resolves to database entities
from core.importers.boltz_results import _Importer
with Session(engine) as s:
    imp = _Importer(s, structs, msa, True, print)
    manifest_real = json.loads((FIXTURE_JOBS / "manifest.json").read_text())
    problems = {}
    for entry in manifest_real["jobs"]:
        cfg = json.loads((FIXTURE_JOBS / entry["id"] / "run.json").read_text())
        r = imp.entities(cfg, (FIXTURE_JOBS / entry["id"] / cfg["input_yaml"]).read_text(encoding="utf-8"))
        if isinstance(r, str):
            problems[entry["id"]] = r
    check(f"all {len(manifest_real['jobs'])} job configurations of the fixture match entities in the database", not problems, list(problems.items())[:3])

shutil.rmtree(WORK, ignore_errors=True)
finish()
