"""scripts/backfill_platereader_files.py: copies the xlsx of the runs that have no stored_filename under their full names, from source folders given in order; Mirrored from the run folder or
--mirrored-run; a dry run writes nothing; ambiguous, missing and conflicting files are left alone; re-running is safe. Runs on the DB in AARS_DB_PATH (a scratch copy of the test fixture)."""

import csv
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)

from core.db import engine  # noqa: E402
from core.paths import backups_dir, platereader_files_dir  # noqa: E402

DB = Path(engine.url.database)
SCRIPT = ROOT / "scripts" / "backfill_platereader_files.py"
FILES = platereader_files_dir()
work = Path(tempfile.mkdtemp())

# ---------------------------------------------------------------- the starting state: run 1 is a Spark run from a mirrored run folder; runs 3-8 get file names of their own
con = sqlite3.connect(DB)
run1_name = con.execute("select source_filename from run where id = 1").fetchone()[0]
check("test setup: no run has a stored_filename", con.execute("select count(*) from run where stored_filename is not null").fetchone()[0] == 0)
custom = {3: "vario_a.xlsx", 4: "vario_b.xlsx", 5: "vario_missing.xlsx", 6: "vario_c.xlsx", 7: "vario_d.xlsx", 8: "vario_e.xlsx"}
for run_id, name in custom.items():
    con.execute("update run set source_filename = ? where id = ?", (name, run_id))
con.commit()
con.close()

from fake_exports import write_folder  # noqa: E402

mirrored_folder = write_folder(DB, 1, work / "made", "DS_MK aaRS screen Amp1_Mirrored_BocK_20261008_102015", mirrored=True)  # the folder of run 1, rebuilt from the stored run
src_a, src_b = work / "a", work / "b"
shutil.copytree(mirrored_folder, src_a / mirrored_folder.name)
run1_file = next((src_a / mirrored_folder.name / "Export" / "xlsx").glob("*.xlsx"))
check("test setup: the folder's xlsx is the file of run 1", run1_file.name == run1_name, (run1_file.name, run1_name))


def put(folder, name, content):
    path = src_a / folder / name if folder else src_a / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


put("VarioSkanLux Data/LA", "vario_a.xlsx", b"A")  # the same bytes twice: fine
put("handmade", "vario_a.xlsx", b"A")
put("x", "vario_b.xlsx", b"B1")  # two different files of one name: ambiguous
put("y", "vario_b.xlsx", b"B2")
put("", "vario_c.xlsx", b"C")  # its copy is in the way
put("", "vario_d.xlsx", b"D")  # not in a run folder, said to be mirrored
(src_b / "z").mkdir(parents=True)
(src_b / "z" / "vario_e.xlsx").write_bytes(b"E-b")  # in both sources: the first one counts
put("", "vario_e.xlsx", b"E-a")


def script(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8")


def stored():
    con = sqlite3.connect(DB)
    try:
        return dict(con.execute("select id, stored_filename from run where stored_filename is not null"))
    finally:
        con.close()


def report(path):
    with open(path, encoding="utf-8-sig") as handle:
        return {int(r["run_id"]): r for r in csv.DictReader(handle)}


# ---------------------------------------------------------------- a dry run writes nothing, and says what it would do
sources = ["--source", str(src_a), "--source", str(src_b)]
dry = script(*sources, "--mirrored-run", "7", "--report", str(work / "dry.csv"))
rows = report(work / "dry.csv")
check("dry run: exit 0, nothing copied, nothing stored", dry.returncode == 0 and not (FILES.exists() and any(FILES.iterdir())) and stored() == {}, dry.stdout[-300:] + dry.stderr[-300:])
check("dry run: the statuses", (rows[1]["status"], rows[3]["status"], rows[4]["status"], rows[5]["status"], rows[6]["status"], rows[7]["status"], rows[8]["status"])
      == ("would copy", "would copy", "ambiguous", "no file", "would copy", "would copy", "would copy"), {i: rows[i]["status"] for i in range(1, 9)})
check("dry run: Mirrored comes from the run folder, from --mirrored-run, else it is unknown and not mirrored",
      (rows[1]["mirrored"], rows[1]["mirrored_basis"], rows[7]["mirrored"], rows[7]["mirrored_basis"], rows[3]["mirrored"], rows[3]["mirrored_basis"])
      == ("yes", "run folder", "yes", "--mirrored-run", "no", "unknown (not mirrored)"), (rows[1], rows[7], rows[3]))
check("the name of run 1 is the full one", rows[1]["stored_filename"] == "20261008_XY_Amp1_Mirrored_BocK_2mM_14-aa-AI_16-32h_Spark_run1.xlsx", rows[1]["stored_filename"])
check("the unknown ones are listed at the end", "Mirrored is not known" in dry.stdout and "--mirrored-run" in dry.stdout)
check("the first source folder wins for a file that is in both", rows[8]["source_path"].startswith(str(src_a)), rows[8]["source_path"])

# a different file under the name of run 6 is a conflict
FILES.mkdir(parents=True, exist_ok=True)
(FILES / rows[6]["stored_filename"]).write_bytes(b"something else")

# ---------------------------------------------------------------- apply
done = script(*sources, "--mirrored-run", "7", "--apply", "--report", str(work / "done.csv"))
rows = report(work / "done.csv")
names = stored()
check("apply: exit 0", done.returncode == 0, done.stdout[-400:] + done.stderr[-400:])
check("apply: the database is backed up first", any("before-platereader-files" in p.name for p in backups_dir().iterdir()) and "Backup:" in done.stdout, done.stdout[:400])
check("apply: statuses", (rows[1]["status"], rows[3]["status"], rows[4]["status"], rows[5]["status"], rows[6]["status"], rows[7]["status"], rows[8]["status"])
      == ("copied", "copied", "ambiguous", "no file", "conflict", "copied", "copied"), {i: rows[i]["status"] for i in range(1, 9)})
check("apply: the names of the copied runs are stored, the others have none", set(names) == {1, 3, 7, 8} and names[1].endswith("_Spark_run1.xlsx"), names)
check("apply: the copies have the bytes of the sources", (FILES / names[1]).read_bytes() == run1_file.read_bytes() and (FILES / names[3]).read_bytes() == b"A"
      and (FILES / names[7]).read_bytes() == b"D" and (FILES / names[8]).read_bytes() == b"E-a")
check("apply: --mirrored-run is in the name, an unknown one is not mirrored", "_Mirrored_" in names[7] and "_Mirrored_" not in names[3], (names[7], names[3]))
check("apply: the conflicting file was not touched", (FILES / rows[6]["stored_filename"]).read_bytes() == b"something else")
check("apply: no half-written file is left", not list(FILES.glob("*.part")))

# ---------------------------------------------------------------- again: safe
again = script(*sources, "--mirrored-run", "7", "--apply", "--no-backup", "--report", str(work / "again.csv"))
rows = report(work / "again.csv")
check("re-run: the stored runs are skipped, the others stay as they were", again.returncode == 0 and set(rows) & {1, 3, 7, 8} == set() and rows[4]["status"] == "ambiguous"
      and rows[6]["status"] == "conflict" and stored() == names, (again.stdout[-300:], sorted(rows)[:6]))
(FILES / rows[6]["stored_filename"]).unlink()  # a copy that is in place with the right bytes only needs its name stored
(FILES / rows[6]["stored_filename"]).write_bytes(b"C")
placed = script(*sources, "--apply", "--no-backup", "--report", str(work / "placed.csv"))
check("a copy that is in place already is only stored", placed.returncode == 0 and report(work / "placed.csv")[6]["status"] == "in place" and 6 in stored(), placed.stdout[-300:] + placed.stderr[-300:])

# ---------------------------------------------------------------- a source folder that is not there
missing = script("--source", str(work / "nowhere"))
check("a missing source folder is an error", missing.returncode != 0 and "does not exist" in (missing.stdout + missing.stderr))

shutil.rmtree(work, ignore_errors=True)
finish()
