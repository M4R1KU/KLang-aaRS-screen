"""Nothing is written outside the user folder, the data folder and the folders the AARS_* variables name (core/paths.py: safe_name, safe_join, confine). Unit checks of the three
functions, then the places where a typed, read or stored path could lead out: the job creator (--out, campaign), the structure importer (campaign, job and structure paths),
the structure clean-up and the removal of outdated jobs (paths from the database), the substrate drawings. AARS_DB_PATH = scratch copy of the test fixture; the work folder is inside
the user folder (run_all.py). Usage: test_path_safety.py <work dir>"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _helpers import FIXTURE_STRUCTURES, ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)

WORK = Path(sys.argv[1]).resolve()
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)
os.chdir(ROOT)

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from core import paths  # noqa: E402
from core.boltz.outdated_jobs import remove_outdated_jobs  # noqa: E402
from core.boltz.structure_store import clean_store  # noqa: E402
from core.cluster import Settings, create_jobs  # noqa: E402
from core.db import engine  # noqa: E402
from core.importers.boltz_results import _structure_path, import_boltz_results, import_structures_only  # noqa: E402
from core.models import BoltzCampaign, BoltzJob, BoltzPrediction, BoltzStructure  # noqa: E402
from core.paths import PathError, confine, inside, safe_join, safe_name, writable_roots  # noqa: E402
from core.structures import generate_structure_image  # noqa: E402

user_raw = Path(os.environ["AARS_USER_DIR"])  # as the settings give it (the short form of a Windows path stays short)
user = user_raw.resolve()
outside = Path(tempfile.mkdtemp(prefix="outside-"))  # in the temp folder, beside the user folder: not writable
check("setup: the work folder is in the user folder, the 'outside' folder is not", inside(WORK, user) and not inside(outside, user) and not inside(outside, paths.data_dir()), (WORK, outside))


def refused(call, *args, **kwargs):
    try:
        call(*args, **kwargs)
    except PathError as exc:
        return str(exc)
    return None


# ---------------------------------------------------------------- safe_name
good = ["euler", "euler-rec10", "d4__bock-amp__dimer~404", "mw42__bock-amp__dimer__rec10", "seed-1.cif.gz", "a b", "Übung", "x" * 200]
check("safe_name keeps the names the app makes", all(safe_name(name) == name for name in good), [n for n in good if refused(safe_name, n)])
bad = ["", ".", "..", "a/b", "a\\b", "../x", "..\\x", "/abs", "C:", "C:x", "x:y", "a\x00b", "a\nb", "tab\there", "x ", "x.", "CON", "con", "NUL.txt", "com1", "LPT9.log", "y" * 201, None, 5]
check("safe_name refuses empty names, '.', '..', separators, colons, control characters, trailing space / dot, Windows device names, long names, non-text",
      all(refused(safe_name, name) for name in bad), [n for n in bad if not refused(safe_name, n)])
check("... and says what it was about", "campaign name" in (refused(safe_name, "..", "campaign name") or ""))

# ---------------------------------------------------------------- safe_join
base = WORK / "base"
base.mkdir()
check("safe_join: a structure path of the database", safe_join(base, "euler/job/seed-1.cif.gz") == base / "euler" / "job" / "seed-1.cif.gz" and safe_join(base, "a\\b") == base / "a" / "b" and safe_join(base, "a", "b") == base / "a" / "b")
traversals = ["../x", "a/../../x", "a/../x", "..", "/etc/passwd", "\\windows", "C:/x", "C:\\x", "", "a//b", "euler/../../../x", "x/./y", ".."]
check("safe_join refuses '..', a leading slash, a drive, empty segments and '.' anywhere", all(refused(safe_join, base, t) for t in traversals), [t for t in traversals if not refused(safe_join, base, t)])
linked = None
try:
    (base / "target").mkdir()
    os.symlink(outside, base / "link", target_is_directory=True)
    linked = True
except (OSError, NotImplementedError):
    linked = False  # no right to make links on this machine
if linked:
    check("safe_join: a link inside the folder that leads out is refused", refused(safe_join, base, "link/x.txt") is not None and not inside(base / "link" / "x.txt", base))
    check("... confine too", refused(confine, base / "link" / "x.txt", "folder", [base]) is not None)
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    os.symlink(outside / "keep.txt", base / "filelink")
    check("follow_last=False: a file that is itself a link can be named for removal (the link, not its target); followed, it is refused",
          safe_join(base, "filelink", follow_last=False) == base / "filelink" and refused(safe_join, base, "filelink") is not None)
else:
    print("(no links on this machine: the link checks are skipped)")

# ---------------------------------------------------------------- confine / writable_roots
roots = writable_roots()
check("the writable folders: the user folder, the data folder and the folders the AARS_* variables name", user in [r.resolve() for r in roots] and paths.data_dir().resolve() in [r.resolve() for r in roots]
      and Path(os.environ["AARS_MSA_DIR"]).resolve() in [r.resolve() for r in roots] and Path(os.environ["AARS_ADMIN_DIR"]).resolve() in [r.resolve() for r in roots]
      and Path(os.environ["AARS_BOLTZ_STRUCTURE_DIR"]).resolve() in [r.resolve() for r in roots], [str(r) for r in roots])
check("confine: below the user folder, the folder itself, below the data folder", confine(user / "a" / "b") == user / "a" / "b" and confine(user) == user and confine(paths.data_dir() / "x") == paths.data_dir() / "x")
check("... '..' is folded before it is judged", confine(user / "a" / ".." / "b") == user / "b" and refused(confine, user / ".." / "elsewhere") is not None)
check("... a folder beside the user folder, one with the same start of the name, and a relative path are refused",
      refused(confine, outside) is not None and refused(confine, Path(str(user) + "-other")) is not None and refused(confine, "relative/folder") is not None and "outside the folders" in (refused(confine, outside) or ""))
check("resolve_user_path: relative to the folder given, '~' is the home folder", paths.resolve_user_path("x/y", user) == user / "x" / "y" and paths.resolve_user_path("~", user) == Path.home())
check("campaign_out_dir: a campaign is one folder name", paths.campaign_out_dir("euler") == user_raw / "outputs" / "euler" and refused(paths.campaign_out_dir, "../../x") is not None and refused(paths.campaign_out_dir, "a/b") is not None)

# ---------------------------------------------------------------- the job creator
with Session(engine) as s:
    r = refused(create_jobs, s, outside / "jobs", Settings(), dry_run=True, limit=1)
    check("create_jobs: an output folder outside refuses (dry run too), nothing is made", r is not None and "output folder" in r and not (outside / "jobs").exists(), r)
    r = refused(create_jobs, s, user / "outputs" / ".." / ".." / "escape", Settings(), dry_run=False, limit=1)
    check("... '..' out of the user folder", r is not None and not (user.parent / "escape").exists(), r)
    ok = create_jobs(s, user / "outputs" / "fine", Settings(), dry_run=True, limit=1)
    check("... a folder in the user folder works", ok.pairs >= 1)
    r = refused(create_jobs, s, None, Settings(), dry_run=True, limit=1, campaign="../../escape")
    check("... a campaign name that is a path is refused", r is not None, r)


def script(*args):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, "scripts/create_euler_jobs.py", "--dry-run", "--limit", "1", *args], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")


run = script("--out", str(outside / "x"))
check("script --out outside: an error naming the folders that are allowed, nothing is made", run.returncode != 0 and "outside the folders the app may write to" in run.stderr + run.stdout and not (outside / "x").exists(), (run.stdout + run.stderr)[-300:])
run = script("--out", "../../../../../../escape")
check("script --out '../..': relative to the outputs folder, it leaves the user folder: refused", run.returncode != 0 and "outside the folders" in run.stderr + run.stdout, (run.stdout + run.stderr)[-300:])
run = script("--campaign", "..\\..\\x")
check("script --campaign that is a path: refused", run.returncode != 0 and "campaign name" in run.stderr + run.stdout, (run.stdout + run.stderr)[-300:])
run = script("--out", "mine")
check("script --out with a relative name: below the outputs folder of the user folder", run.returncode == 0 and str(user_raw / "outputs" / "mine") in run.stdout, (run.stdout + run.stderr)[-300:])

# ---------------------------------------------------------------- the structure importer
check("_structure_path: names that are paths are refused", refused(_structure_path, "euler", "../../x", 1, 0, 1) is not None and refused(_structure_path, "../x", "job", 1, 0, 1) is not None
      and _structure_path("euler", "job~3", 1, 0, 1) == "euler/job~3/seed-1.cif.gz")
scratch = WORK / "scratch"
scratch.mkdir()
quiet = lambda message: None  # noqa: E731
with Session(engine) as s:
    r = refused(import_boltz_results, s, scratch_dir=scratch, structure_dir=outside / "store", dry_run=True, log=quiet)
    check("import: a structure folder outside is refused, even for a dry run", r is not None and "structure folder" in r and not (outside / "store").exists(), r)
    r = refused(import_boltz_results, s, scratch_dir=scratch, structure_dir=WORK / "store", campaign="../evil", dry_run=True, log=quiet)
    check("import: a campaign name that is a path is refused", r is not None and "campaign name" in r, r)
    r = refused(import_structures_only, s, scratch_dir=scratch, campaign="euler", structure_dir=outside / "store", dry_run=True, log=quiet)
    check("structures-only: a structure folder outside is refused", r is not None and not (outside / "store").exists(), r)

# a structure path in the database that leads out (a hand-edited or damaged row)
store = WORK / "store"
shutil.copytree(FIXTURE_STRUCTURES, store)
(WORK / "escape.txt").write_text("must stay", encoding="utf-8")
with Session(engine) as s:
    structure = s.scalars(select(BoltzStructure).join(BoltzPrediction).where(BoltzPrediction.job_id == 399).order_by(BoltzStructure.id)).first()  # a job with several structures
    prediction = s.get(BoltzPrediction, structure.prediction_id)
    job = s.get(BoltzJob, prediction.job_id)
    campaign = s.get(BoltzCampaign, job.campaign_id).name
    good_path = structure.structure_path
    structure.structure_path = "../escape.txt"  # = WORK/escape.txt from the store
    s.commit()
    log: list[str] = []
    found = import_structures_only(s, scratch_dir=scratch, campaign=campaign, structure_dir=store, log=log.append)
    check("structures-only: a database path that leads out is reported as unusable and left alone, nothing is written there",
          any("leads out of the structure folder" in line for line in log) and (WORK / "escape.txt").read_text(encoding="utf-8") == "must stay", log[:3])

    # the removal of outdated jobs deletes the files of the jobs it removes: a path that leads out is never touched
    job.outdated_reason = "test"
    s.commit()
    report = remove_outdated_jobs(s, store, unreplaced="delete", campaign=campaign, reason="test", log=quiet)
    check("remove outdated jobs: the file outside the structure folder is not deleted and is named in the report",
          (WORK / "escape.txt").exists() and any("../escape.txt" in line for line in report.not_removed) and report.files_removed > 0, (report.not_removed[:2], report.jobs, report.files, report.files_removed, report.files_shared))
    r = refused(remove_outdated_jobs, s, outside, dry_run=True)
    check("... a structure folder outside is refused", r is not None and "structure folder" in r, r)

# ---------------------------------------------------------------- clean-up of the structure folder
(outside / "orphan.cif.gz").write_bytes(b"x")
with Session(engine) as s:
    r = refused(clean_store, s, outside)
    check("clean_store: a folder outside is refused and nothing is deleted from it", r is not None and (outside / "orphan.cif.gz").exists(), r)
    inside_store = WORK / "clean-store"
    (inside_store / "euler" / "gone").mkdir(parents=True)
    (inside_store / "euler" / "gone" / "seed-1.cif.gz").write_bytes(b"x")
    keep = WORK / "kept-outside.cif.gz"
    keep.write_bytes(b"y")
    removed = clean_store(s, inside_store)
    check("clean_store: inside the folders, orphans are removed as before", removed.removed == 1 and not (inside_store / "euler").exists())
    if linked:
        (inside_store / "euler").mkdir()
        os.symlink(keep, inside_store / "euler" / "link.cif.gz")
        again = clean_store(s, inside_store)
        check("clean_store: an orphan that is a link to a file outside is removed as a link, its target stays", keep.exists() and not (inside_store / "euler" / "link.cif.gz").exists() and again.removed == 1, again.not_removed)

# ---------------------------------------------------------------- the substrate drawings
r = refused(generate_structure_image, 1, "CCO", out_dir=outside / "drawings")
check("generate_structure_image: a folder outside is refused", r is not None and not (outside / "drawings").exists(), r)
check("... inside the work folder (the user folder) it draws", generate_structure_image(1, "CCO", out_dir=WORK / "drawings") == "1.svg" and (WORK / "drawings" / "1.svg").is_file())

shutil.rmtree(outside, ignore_errors=True)
finish()
