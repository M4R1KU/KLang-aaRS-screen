"""The structures-only import: the structure files of the jobs in the database that are missing on this computer are copied from the
scratch folder when the scratch file is the one the database describes; nothing is written to the database; a scratch file of
another run, a job without scratch folder and job folders the database does not know are reported. Through the script too (--mode as
the admin page passes it). AARS_DB_PATH = scratch copy of the test fixture. Usage: test_structures_only.py <work dir>"""
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
os.chdir(ROOT)

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from core.admin.tasks import TASKS  # noqa: E402
from core.db import engine  # noqa: E402
from core.importers.boltz_results import BoltzImportError, import_structures_only  # noqa: E402
from core.models import BoltzJob, BoltzPrediction, BoltzStructure  # noqa: E402

shutil.rmtree(WORK, ignore_errors=True)
scratch, structs = WORK / "scratch", WORK / "structs"
scratch.mkdir(parents=True)
structs.mkdir(parents=True)


def counts(session):
    return tuple(session.scalar(select(func.count()).select_from(t)) for t in (BoltzJob, BoltzPrediction, BoltzStructure))


def write_scratch(job, seed, text):
    pred = scratch / job / f"seed-{seed}" / f"boltz_results_{job}" / "predictions" / job
    pred.mkdir(parents=True, exist_ok=True)
    (pred / f"{job}_model_0.cif").write_bytes(text.encode())  # bytes: write_text would write CRLF on Windows and change the hash
    return hashlib.sha256(text.encode()).hexdigest()


with Session(engine) as s:
    jobs = s.scalars(select(BoltzJob).where(BoltzJob.campaign.has(name="euler")).order_by(BoltzJob.id)).all()[:4]
    J1, J2, J3, J4 = jobs
    # the starting state: J1's scratch files are the runs the database describes (same hash), J2's scratch holds other runs, J3 is not in scratch
    for pred in s.scalars(select(BoltzPrediction).where(BoltzPrediction.job_id == J1.id)):
        st = pred.structures[0]
        st.structure_sha256 = write_scratch(J1.job_name, pred.seed, f"data_x\nseed {pred.seed}\n")
    # J3 was replaced by a regenerated job: the database calls it '<name>~<id>', its folder in scratch keeps '<name>'
    for pred in s.scalars(select(BoltzPrediction).where(BoltzPrediction.job_id == J3.id)):
        pred.structures[0].structure_sha256 = write_scratch(J3.job_name, pred.seed, f"data_y\nseed {pred.seed}\n")
    J3_folder = J3.job_name
    J3.job_name = f"{J3.job_name}~{J3.id}"
    for pred in s.scalars(select(BoltzPrediction).where(BoltzPrediction.job_id == J2.id)):
        write_scratch(J2.job_name, pred.seed, f"data_other_run\nseed {pred.seed}\n")
    s.commit()
    (scratch / "zz_unknown__job__dimer").mkdir()
    (scratch / "logs").mkdir()  # not a job
    # one structure of an unrelated job already has its file here
    already = s.scalars(select(BoltzStructure).join(BoltzPrediction).where(BoltzPrediction.job_id == J1.id)).first()
    (structs / already.structure_path).parent.mkdir(parents=True, exist_ok=True)
    (structs / already.structure_path).write_bytes(b"already here")
    before = counts(s)
    n_all = s.scalar(select(func.count()).select_from(BoltzStructure).where(BoltzStructure.prediction.has(BoltzPrediction.job.has(BoltzJob.campaign.has(name="euler")))))

    dry = import_structures_only(s, scratch_dir=scratch, structure_dir=structs, dry_run=True, log=lambda m: None)
    check("dry run: reports what would be copied (J1's four missing files and J3's five), writes no file (only the one that was there)", dry.files_copied == 9 and [f.name for f in structs.rglob("*.gz")] == [Path(already.structure_path).name], vars(dry))
    check("... counts every structure of the database without a file as missing", dry.files_missing == n_all - 1, (dry.files_missing, n_all))
    check("... J2's other runs are reported, not copied", dry.different_run.get(J2.job_name) == 5 and J2.job_name not in dry.not_in_scratch, dry.different_run)
    check("... J4 is not in scratch", dry.not_in_scratch.get(J4.job_name) == 5 and J3.job_name not in dry.not_in_scratch, dry.not_in_scratch)
    check("... the job folder the database does not know is reported ('logs' is not a job; J3's folder is known under its old name)", dry.unregistered == ["zz_unknown__job__dimer"], dry.unregistered)

    real = import_structures_only(s, scratch_dir=scratch, structure_dir=structs, log=lambda m: None)
    files = sorted((structs / "euler" / J1.job_name).glob("*.cif.gz")) if (structs / "euler").exists() else []
    check("copy: J1's four missing files are stored under the database's paths, the one that was there is kept",
          real.files_copied == 9 and len(files) == 5 and (structs / already.structure_path).read_bytes() == b"already here", [f.name for f in files])
    st = s.scalars(select(BoltzStructure).join(BoltzPrediction).where(BoltzPrediction.job_id == J1.id, BoltzPrediction.seed != already.prediction.seed)).first()
    check("... a stored file holds the scratch content (its uncompressed hash is the database's)", hashlib.sha256(gzip.open(structs / st.structure_path).read()).hexdigest() == st.structure_sha256)
    check("... nothing of J2 was stored", not (structs / "euler" / J2.job_name).exists())
    check("... J3's files (database name '<name>~<id>') came from the folder '<name>', and are stored under the path the database has", len(list((structs / "euler" / J3_folder).glob("*.cif.gz"))) == 5)
    s.expire_all()
    check("the database has no new or changed rows", counts(s) == before)
    again = import_structures_only(s, scratch_dir=scratch, structure_dir=structs, log=lambda m: None)
    check("a second run copies nothing", again.files_copied == 0 and again.files_missing == real.files_missing - 9, vars(again))
    try:
        import_structures_only(s, scratch_dir=scratch, campaign="no-such-campaign", structure_dir=structs, log=lambda m: None)
        check("an unknown campaign is refused", False)
    except BoltzImportError as exc:
        check("an unknown campaign is refused", "no-such-campaign" in str(exc))
    try:
        import_structures_only(s, scratch_dir=WORK / "nowhere", structure_dir=structs, log=lambda m: None)
        check("a missing scratch folder is refused", False)
    except BoltzImportError as exc:
        check("a missing scratch folder is refused", "scratch folder not found" in str(exc))

# the script, the way the admin page starts it (--mode=structures-only), into another structure folder
db_hash = hashlib.sha256(DB.read_bytes()).hexdigest()
out = WORK / "structs2"
proc = subprocess.run([sys.executable, "scripts/import_boltz_results.py", f"--scratch-dir={scratch}", "--mode=structures-only", f"--structure-dir={out}"],
                      capture_output=True, text=True, encoding="utf-8")
check("script: --mode=structures-only copies the files, says the database was not changed and names the unknown job folder",
      proc.returncode == 0 and "copied: 10 of" in proc.stdout and "The database was not changed" in proc.stdout and "zz_unknown__job__dimer" in proc.stdout
      and "NOT copied" in proc.stdout, proc.stdout[-700:] + proc.stderr[-300:])
check("... and the database file is byte-identical afterwards", hashlib.sha256(DB.read_bytes()).hexdigest() == db_hash)
bad = subprocess.run([sys.executable, "scripts/import_boltz_results.py", f"--scratch-dir={scratch}", "--structures-only", "--replace-existing"], capture_output=True, text=True)
check("script: --structures-only with --replace-existing is refused", bad.returncode != 0 and "cannot be combined" in bad.stderr, bad.stderr[-200:])
task = next(t for t in TASKS if t.id == "import-boltz-results")
args, clean = task.build_args({"scratch_dir": "/path/to/scratch/aaRS_screen", "mode": "structures-only"})
check("admin task: a 'what to import' choice with replace-existing and structures-only, passed as --mode=...", "--mode=structures-only" in args and clean["mode"] == "structures-only"
      and any(p.name == "mode" and p.choices == ("", "replace-existing", "structures-only") for p in task.params))

finish()
