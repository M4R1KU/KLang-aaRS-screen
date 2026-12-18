"""The structure store against the database (core/boltz/structure_store.py, scripts/clean_boltz_structures.py, the admin task): structure files
that no structure of the database points to are removed together with the folders that are empty afterwards (other files stay), a dry run
removes nothing, structures without a file and predictions without a structure are reported, and nothing is removed from a database that holds
no structure at all. AARS_DB_PATH = scratch copy of the test fixture. Usage: test_clean_structures.py <work dir>"""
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

from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from core.admin.tasks import TASKS  # noqa: E402
from core.boltz.structure_store import StructureStoreError, check_store, clean_store  # noqa: E402
from core.db import engine  # noqa: E402
from core.models import Base, BoltzJob, BoltzPrediction, BoltzStructure  # noqa: E402

shutil.rmtree(WORK, ignore_errors=True)
store = WORK / "structs"
shutil.copytree(FIXTURE_STRUCTURES, store)


def files_of(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


with Session(engine) as s:
    n_structures = s.scalar(select(func.count()).select_from(BoltzStructure))
    start = check_store(s, store)
    check("the fixture's store and database agree: no orphan, no missing file, no prediction without a structure",
          start.structures == n_structures == start.files and not start.orphans and not start.missing and not start.without_structures, vars(start))

    # the state to clean: orphans (also a .cif file inside a folder named like a file, the way the live store has it), a file that is no structure,
    # a structure whose file is gone, a prediction of which every file is gone, and a prediction without any structure row
    orphans = ["euler/zz_gone__job__dimer/seed-1.cif.gz", "euler/zz_gone__job__dimer/seed-2.cif.gz", "local/old/model-3.cif", "euler/zz_odd__job__dimer/seed-9.cif/seed-9.cif"]
    for relative in orphans:
        (store / relative).parent.mkdir(parents=True, exist_ok=True)
        (store / relative).write_bytes(b"x" * 100)
    (store / "euler" / "NOTES.txt").write_text("not a structure")
    (store / "euler" / "zz_empty_already").mkdir()
    predictions = s.scalars(select(BoltzPrediction).where(BoltzPrediction.structures.any()).order_by(BoltzPrediction.id)).all()
    one_missing, all_missing = predictions[0], predictions[1]
    multi = next((p for p in predictions if len(p.structures) > 1), None)
    gone = [one_missing.structures[0].structure_path] + [st.structure_path for st in all_missing.structures]
    if multi is not None and multi.id not in (one_missing.id, all_missing.id):
        gone.append(multi.structures[-1].structure_path)  # one model of several
    for path in gone:
        (store / path).unlink()
    job = s.get(BoltzJob, one_missing.job_id)
    s.add(BoltzPrediction(job_id=job.id, seed=123456789))  # a prediction without any structure row
    s.commit()
    referenced_before = files_of(store) - set(orphans) - {"euler/NOTES.txt"}
    db_hash = hashlib.sha256(DB.read_bytes()).hexdigest()

    report = check_store(s, store)
    check("check: the four orphans are found (with their size), the text file is listed as another file, not as an orphan",
          sorted(report.orphans) == sorted(orphans) and report.orphan_bytes == 400 and report.other_files == ["euler/NOTES.txt"], (report.orphans, report.other_files))
    missing = {(m.job, m.seed): m for m in report.missing}
    first = missing.get((job.job_name, one_missing.seed))
    check("check: the predictions with a structure without a file are reported, with the model indices", report.files_missing == len(gone)
          and first is not None and first.models_missing == (one_missing.structures[0].model_index,), [vars(m) for m in report.missing])
    all_of_it = missing.get((s.get(BoltzJob, all_missing.job_id).job_name, all_missing.seed))
    check("... a prediction whose every file is gone says so (as many models missing as it has)", all_of_it is not None and len(all_of_it.models_missing) == all_of_it.models == len(all_missing.structures))
    check("check: the prediction without any structure row is reported", report.without_structures == [(job.campaign.name, job.job_name, 123456789)], report.without_structures)
    check("check removes nothing", files_of(store) == referenced_before | set(orphans) | {"euler/NOTES.txt"})

    dry = clean_store(s, store, dry_run=True)
    check("dry run: reports the orphans, removes nothing", len(dry.orphans) == 4 and dry.removed == 0 and files_of(store) == referenced_before | set(orphans) | {"euler/NOTES.txt"})

    real = clean_store(s, store)
    check("clean: the orphans are removed, every file the database points to stays, the text file stays",
          real.removed == 4 and real.bytes_freed == 400 and files_of(store) == referenced_before | {"euler/NOTES.txt"} and not real.not_removed, (real.removed, real.not_removed))
    check("... the folders that were left empty (also one that was empty before) are gone, the others stay",
          real.folders_removed >= 4 and not (store / "euler/zz_gone__job__dimer").exists() and not (store / "euler/zz_odd__job__dimer").exists()
          and not (store / "local/old").exists() and not (store / "euler/zz_empty_already").exists() and (store / "euler").is_dir() and store.is_dir(), real.folders_removed)
    again = check_store(s, store)
    check("... a second check finds no orphan, and the missing files are still reported", not again.orphans and again.files_missing == len(gone), (again.orphans, again.files_missing))
    s.expire_all()
    check("the database was not changed (one structure count, the prediction added above)", s.scalar(select(func.count()).select_from(BoltzStructure)) == n_structures)

    try:
        check_store(s, WORK / "no-such-store")
        check("a store that does not exist is refused", False)
    except StructureStoreError as exc:
        check("a store that does not exist is refused", "does not exist" in str(exc))

# a database without any structure: every file would be an orphan, so nothing is removed
empty_engine = create_engine("sqlite://")
Base.metadata.create_all(empty_engine)
guarded = WORK / "guarded"
(guarded / "euler" / "a__b__dimer").mkdir(parents=True)
(guarded / "euler" / "a__b__dimer" / "seed-1.cif.gz").write_bytes(b"x")
with Session(empty_engine) as empty:
    try:
        clean_store(empty, guarded)
        check("an empty database removes nothing (refused)", False)
    except StructureStoreError as exc:
        check("an empty database removes nothing (refused)", "no structures" in str(exc) and (guarded / "euler" / "a__b__dimer" / "seed-1.cif.gz").is_file(), exc)
    check("... but a dry check of it works", len(check_store(empty, guarded).orphans) == 1)

# the script, as the admin page starts it
script_store = WORK / "script_structs"
shutil.copytree(FIXTURE_STRUCTURES, script_store)
(script_store / "euler" / "zz__job__dimer").mkdir(parents=True)
(script_store / "euler" / "zz__job__dimer" / "seed-5.cif.gz").write_bytes(b"x" * 10)
victim = next(p for p in script_store.rglob("*.cif.gz") if "zz__job" not in str(p))
victim.unlink()
db_hash = hashlib.sha256(DB.read_bytes()).hexdigest()
command = [sys.executable, "scripts/clean_boltz_structures.py", f"--structure-dir={script_store}"]
dry = subprocess.run([*command, "--dry-run"], capture_output=True, text=True, encoding="utf-8")
check("script --dry-run: names the orphan folder and the prediction without a file, removes nothing",
      dry.returncode == 0 and "euler/zz__job__dimer: 1" in dry.stdout and "would be removed" in dry.stdout and "no file in the store" in dry.stdout
      and (script_store / "euler" / "zz__job__dimer" / "seed-5.cif.gz").is_file(), dry.stdout[-600:] + dry.stderr[-300:])
real = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
check("script: removes the orphan and its folder, says the database was not changed",
      real.returncode == 0 and "1 file(s) removed" in real.stdout and not (script_store / "euler" / "zz__job__dimer").exists() and "The database was not changed" in real.stdout,
      real.stdout[-600:] + real.stderr[-300:])
check("... and the database file is byte-identical afterwards", hashlib.sha256(DB.read_bytes()).hexdigest() == db_hash)
missing_dir = subprocess.run([*command[:2], f"--structure-dir={WORK / 'nowhere'}"], capture_output=True, text=True, encoding="utf-8")
check("script: a store that does not exist is an error", missing_dir.returncode == 1 and "does not exist" in missing_dir.stdout, missing_dir.stdout[-200:])

task = next((t for t in TASKS if t.id == "clean-boltz-structures"), None)
check("admin task: registered with a dry run and a confirmation, its script exists", task is not None and task.has_dry_run and bool(task.confirm) and task.available)
args, _ = task.build_args({"list_limit": "5"})
check("... the list limit is passed as --list-limit=5", args == ["--list-limit=5"], args)

finish()
