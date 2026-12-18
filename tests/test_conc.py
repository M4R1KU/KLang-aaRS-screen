"""ncAA concentration on runs: the column, folder import (the 2 mM baseline when the folder has none), upload field.
AARS_DB_PATH = a scratch copy of a database of the current schema."""
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from _helpers import ROOT, check, finish, check_schema_matches_models  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
os.chdir(ROOT)


c = sqlite3.connect(DB)
columns = {r[1]: r for r in c.execute("pragma table_info(run)")}
c.close()
check("run has a nullable ncaa_concentration_mm column", "ncaa_concentration_mm" in columns and columns["ncaa_concentration_mm"][3] == 0)
check_schema_matches_models()

# ---------------------------------------------------------------- folder import
# the run folders are rebuilt from the stored runs (tests/fake_exports.py) before the runs are deleted: Amp1 3-FF, Kan1 BocK and AcK, Kan2 BocK and Sac,
# and the no-ncAA runs of Kan1, Kan2 and Amp1 (the mirrored one) that the ncAA runs need
from fake_exports import write_folder  # noqa: E402

src_root = Path(tempfile.mkdtemp())
for stored_run, folder_name, mirrored in (
    (47, "DS_MK aaRS screen Amp1_3-FF_20261013_130258", False), (39, "DS_MK aaRS screen Amp1_Mirrored_no_ncAA_20261008_122340", True),
    (3, "DS_MK aaRS screen Kan1_BocK_20260917_100102", False), (4, "DS_MK aaRS screen Kan1_AcK_20260917_103647", False), (2, "DS_MK aaRS screen Kan1_no_ncAA_20260917_094246", False),
    (15, "DS_MK aaRS screen Kan2_BocK_20260923_163956", False), (16, "DS_MK aaRS screen Kan2_Sac_20260923_165500", False), (14, "DS_MK aaRS screen Kan2_no_ncAA_20260923_161825", False),
):
    write_folder(DB, stored_run, src_root, folder_name, mirrored=mirrored)
con = sqlite3.connect(DB)
con.execute("pragma foreign_keys=on")
con.execute("delete from run")
con.commit()
con.close()

shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)
real = {}
for folder in sorted(src_root.iterdir()):
    for token in ("Amp1", "Kan1", "Kan2"):
        if f"{token}_" in folder.name and "Mirrored" not in folder.name and token not in real and "no_ncAA" not in folder.name:
            real[token] = folder
control = next(f for f in sorted(src_root.iterdir()) if "Kan2_no_ncAA" in f.name)
# every ncAA run needs the no-ncAA run of its plate (same medium) in the same folder
controls = {
    "Kan1": next(f for f in sorted(src_root.iterdir()) if "Kan1_no_ncAA_2" in f.name and "2xYT" not in f.name),
    "Amp1": next(f for f in sorted(src_root.iterdir()) if "Amp1_Mirrored_no_ncAA" in f.name),
}


def stage(folder: Path, token: str, concentration: str | None, plate: str):
    """Copy a made run folder under a name with (or without) a concentration between the plate and the ncAA."""
    name = folder.name
    new = name.replace(f"{plate}_", f"{plate}_{concentration}_", 1) if concentration else name
    shutil.copytree(folder, WORK / new)
    return new


staged = {
    "Kan1 10 mM": stage(real["Kan1"], "Kan1", "10mM", "Kan1"),
    "Kan2 10 mM": stage(real["Kan2"], "Kan2", "10mM", "Kan2"),
    "Amp1 5 mM": stage(real["Amp1"], "Amp1", "5mM", "Amp1"),
}
base_k1 = next(f for f in sorted(src_root.iterdir()) if "Kan1_" in f.name and "Mirrored" not in f.name and "no_ncAA" not in f.name and f != real["Kan1"])
base_k2 = next(f for f in sorted(src_root.iterdir()) if "Kan2_" in f.name and "Mirrored" not in f.name and "no_ncAA" not in f.name and f != real["Kan2"])
staged["Kan1 default"] = stage(base_k1, "Kan1", None, "Kan1")
staged["Kan2 default"] = stage(base_k2, "Kan2", None, "Kan2")
staged["Kan2 control"] = stage(control, "Kan2", None, "Kan2")
staged["Kan1 control"] = stage(controls["Kan1"], "Kan1", None, "Kan1")
staged["Amp1 control"] = stage(controls["Amp1"], "Amp1", None, "Amp1")
script = str(ROOT / "scripts" / "import_platereader_runs.py")
env = dict(os.environ)
p = subprocess.run([sys.executable, script, "--runs-dir", str(WORK), "--dry-run"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
out = p.stdout
check("dry run shows the concentration (and no volume)", "10 mM" in out and "5 mM" in out and "2 mM" in out and "uL stock" not in out, out)
check("dry run: the control run shows neither", all("mM" not in l for l in out.splitlines() if "no ncAA" in l) and "no ncAA" in out)
p = subprocess.run([sys.executable, script, "--runs-dir", str(WORK)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
check("import runs without failures", p.returncode == 0 and "8 imported" in p.stdout and "0 failed" in p.stdout, p.stdout[-400:])
c = sqlite3.connect(DB)
rows = {r[0]: r[1:] for r in c.execute("select r.source_filename, r.ncaa_concentration_mm, p.name, r.substrate_id, r.id from run r join plate p on p.id = r.plate_id")}
c.close()
by = {}
for name, (conc, plate, sub, run_id) in rows.items():
    by.setdefault((plate, conc), 0)
    by[(plate, conc)] += 1
check("stored per run: (plate, concentration)", by == {("Kan plate 1", 10.0): 1, ("Kan plate 2", 10.0): 1, ("Amp plate 1", 5.0): 1, ("Kan plate 1", 2.0): 1, ("Kan plate 2", 2.0): 1, ("Kan plate 2", None): 1, ("Kan plate 1", None): 1, ("Amp plate 1", None): 1}, by)

# ---------------------------------------------------------------- upload form and API: the concentration is stored as given, nothing calculated
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
check("the upload form answers (the field and its start value, 2 mM, are in the frontend)", client.get("/api/ui/runs/upload-form").status_code == 200)
c = sqlite3.connect(DB)
sub_id = c.execute("select id from substrate where abbreviation = 'BocK'").fetchone()[0]
plates = dict((n, i) for i, n in c.execute("select id, name from plate"))
c.close()
folder = real["Kan2"]
xlsx = next((folder / "Export" / "xlsx").glob("*.xlsx"))
data = xlsx.read_bytes()


def upload(api, **fields):
    form = {"plate_id": str(plates["Kan plate 2"]), "condition_label": "+BocK", "run_date": "2026-10-23", **fields}
    files = {"file": (xlsx.name, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    r = client.post("/api/runs" if api else "/api/ui/runs/upload", data=form, files=files)
    assert r.status_code in (200, 201), (r.status_code, r.text[:300])
    c = sqlite3.connect(DB)
    row = c.execute("select id, ncaa_concentration_mm from run order by id desc limit 1").fetchone()
    c.close()
    return row


row = upload(False, substrate_id=str(sub_id), ncaa_concentration_mm="10")
check("form: the concentration is stored exactly as typed (10 mM: nothing scaled or checked)", row[1] == 10.0, row)
row = upload(False, substrate_id=str(sub_id), ncaa_concentration_mm="")
check("form: a blank concentration is stored empty", row[1] is None, row)
row = upload(False, ncaa_concentration_mm="2")
check("form: a run without a substrate stores no concentration", row[1] is None, row)
row = upload(True, substrate_id=str(sub_id), ncaa_concentration_mm="10")
check("API: the concentration is stored as given", row[1] == 10.0, row)
row = upload(True, substrate_id=str(sub_id))
check("API: without the field the concentration is empty (not guessed)", row[1] is None, row)
run_id = upload(True, substrate_id=str(sub_id), ncaa_concentration_mm="5")[0]
api = client.get(f"/api/runs/{run_id}").json()
page = client.get(f"/api/ui/runs/{run_id}").json()["run"]
check("API run detail has the concentration; the run page data too", api.get("ncaa_concentration_mm") == 5.0 and page["ncaa_concentration_mm"] == 5.0, (api.get("ncaa_concentration_mm")))

shutil.rmtree(WORK, ignore_errors=True)
finish()
