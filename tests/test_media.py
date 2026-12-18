"""The growth medium of a run ("14 aa AI" by default, "2xYT" or "TB"): the folder name, the column, the upload form and the API.
AARS_DB_PATH = a scratch copy of a database of the current schema."""
import os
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

from core.importers.platereader_runs import FolderNameError, parse_folder_name  # noqa: E402

# ---------------------------------------------------------------- the folder name (no database needed)
PREFIX = "DS_MK aaRS screen "
SUFFIX = "_20261008_102015"


def parsed(middle):
    return parse_folder_name(Path(PREFIX + middle + SUFFIX))


check("no medium in the name: the default", parsed("Kan1_BocK").media == "14 aa AI")
check("2xYT after the ncAA", parsed("Kan1_BocK_2xYT").media == "2xYT" and parsed("Kan1_BocK_2xYT").ncaa_token == "BocK")
check("TB after the ncAA", parsed("Kan1_BocK_TB").media == "TB" and parsed("Kan1_BocK_TB").ncaa_token == "BocK")
check("TB: the match ignores case, with Mirrored and a concentration", parsed("Kan1_BocK_tb").media == "TB" and (lambda f: (f.media, f.mirrored, f.concentration_mm, f.ncaa_token))(parsed("Kan1_Mirrored_10mM_4-BrF_TB")) == ("TB", True, 10.0, "4-BrF"))
check("TB is only a medium after an underscore: an ncAA that ends in tb is not cut", parsed("Kan1_BocKTB").media == "14 aa AI" and parsed("Kan1_BocKTB").ncaa_token == "BocKTB")
check("14-aa-AI after the ncAA", parsed("Kan1_BocK_14-aa-AI").media == "14 aa AI" and parsed("Kan1_BocK_14-aa-AI").ncaa_token == "BocK")
check("the match ignores case", parsed("Kan1_BocK_2XYT").media == "2xYT" and parsed("Kan1_BocK_14-AA-ai").media == "14 aa AI")
check("no_ncAA with a medium", parsed("Amp1_no_ncAA_2xYT").ncaa_token == "no_ncAA" and parsed("Amp1_no_ncAA_2xYT").media == "2xYT" and parsed("Amp1_no_ncAA_2xYT").is_no_ncaa)
check("no_ncAA without a medium", parsed("Amp1_no_ncAA").media == "14 aa AI")
check("with Mirrored and a concentration", (lambda f: (f.media, f.mirrored, f.concentration_mm, f.ncaa_token))(parsed("Kan1_Mirrored_10mM_4-BrF_2xYT")) == ("2xYT", True, 10.0, "4-BrF"))
check("another medium is not accepted: the token stays part of the ncAA, which then matches no substrate", parsed("Kan1_BocK_LB").ncaa_token == "BocK_LB" and parsed("Kan1_BocK_LB").media == "14 aa AI")

# ---------------------------------------------------------------- the column
c = sqlite3.connect(DB)
columns = {r[1]: r for r in c.execute("pragma table_info(run)")}
check("run.media is a NOT NULL column that defaults to '14 aa AI'", "media" in columns and columns["media"][3] == 1 and "14 aa AI" in str(columns["media"][4]), columns.get("media"))
check("every run in the database has one of the three media", c.execute("select count(*) from run where media not in ('14 aa AI', '2xYT', 'TB')").fetchone()[0] == 0)
c.execute("update run set media = 'TB' where id = (select min(id) from run)")
check("the database accepts TB", c.execute("select count(*) from run where media = 'TB'").fetchone()[0] >= 1)
c.rollback()
try:
    c.execute("update run set media = 'LB' where id = (select min(id) from run)")
    check("the database refuses another medium", False)
except sqlite3.IntegrityError:
    check("the database refuses another medium", True)
c.rollback()
c.close()
check_schema_matches_models()

# ---------------------------------------------------------------- folder import
# the run folders are rebuilt from the stored runs (tests/fake_exports.py) before the runs are deleted: Kan2 BocK and Sac with the no-ncAA run of the plate
from fake_exports import write_folder  # noqa: E402

src_root = Path(tempfile.mkdtemp())
for stored_run, folder_name in ((15, "DS_MK aaRS screen Kan2_BocK_20260923_163956"), (16, "DS_MK aaRS screen Kan2_Sac_20260923_165500"), (14, "DS_MK aaRS screen Kan2_no_ncAA_20260923_161825")):
    write_folder(DB, stored_run, src_root, folder_name)
con = sqlite3.connect(DB)
con.execute("pragma foreign_keys=on")
con.execute("delete from run")
con.commit()
con.close()

shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)
plain = [f for f in sorted(src_root.iterdir()) if "Kan2_" in f.name and "Mirrored" not in f.name and "no_ncAA" not in f.name][:2]
control = next(f for f in sorted(src_root.iterdir()) if "Kan2_no_ncAA" in f.name and "Mirrored" not in f.name)


def stage(folder: Path, medium: str | None):
    """Copy a made run folder under its name with the medium between the ncAA and the date."""
    stem, date, time = folder.name.rsplit("_", 2)
    name = f"{stem}_{medium}_{date}_{time}" if medium else folder.name
    shutil.copytree(folder, WORK / name)
    return name


staged = {"2xYT": stage(plain[0], "2xYT"), "default": stage(plain[1], None), "control 2xYT": stage(control, "2xYT")}
# a ncAA run needs the no-ncAA run of its plate in the same medium in the same folder: one for the default medium as well (an earlier date, so that it
# is not the same run as the 2xYT one: a run is the plate, the date and the file)
default_control_name = control.name.rsplit("_", 2)[0] + "_20260101_090000"
shutil.copytree(control, WORK / default_control_name)
staged["control default"] = default_control_name
script = str(ROOT / "scripts" / "import_platereader_runs.py")
p = subprocess.run([sys.executable, script, "--runs-dir", str(WORK), "--dry-run"], env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
check("dry run names the medium of each run", p.stdout.count("2xYT") >= 2 and p.stdout.count("14 aa AI") >= 1 and "4 would be imported" in p.stdout, p.stdout)
p = subprocess.run([sys.executable, script, "--runs-dir", str(WORK)], env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
check("the import runs without failures", p.returncode == 0 and "4 imported" in p.stdout and "0 failed" in p.stdout, p.stdout[-400:])
c = sqlite3.connect(DB)
stored = c.execute("select source_filename, media from run").fetchall()
by_substrate = {(sub is None, media) for sub, media in c.execute("select substrate_id, media from run")}
c.close()
check("stored: 2xYT for the two runs with it in the name, the default for the other", sorted(media for _, media in stored) == ["14 aa AI", "14 aa AI", "2xYT", "2xYT"] and by_substrate == {(False, "2xYT"), (False, "14 aa AI"), (True, "2xYT"), (True, "14 aa AI")}, stored)
# the baseline (no-ncAA) run is looked for in the same medium only
from core.db import SessionLocal  # noqa: E402
from core.models import Run  # noqa: E402
from core.run_ingest import find_baseline_run, update_plate_baselines  # noqa: E402

c = sqlite3.connect(DB)
ids = {
    "2xYT": c.execute("select id from run where media = '2xYT' and substrate_id is not null").fetchone()[0],
    "default": c.execute("select id from run where media = '14 aa AI' and substrate_id is not null").fetchone()[0],
    "control 2xYT": c.execute("select id from run where media = '2xYT' and substrate_id is null").fetchone()[0],
    "control default": c.execute("select id from run where media = '14 aa AI' and substrate_id is null").fetchone()[0],
}
chosen = dict(c.execute("select id, baseline_run_id from run where substrate_id is not null"))
check("the importer stored each ncAA run's no-ncAA run of the same medium as its baseline",
      chosen == {ids["2xYT"]: ids["control 2xYT"], ids["default"]: ids["control default"]}, (chosen, ids))
c.close()
from core.db import SessionLocal  # noqa: E402
from core.models import Run  # noqa: E402
from core.run_ingest import find_baseline_run, find_automatic_baseline_run  # noqa: E402

with SessionLocal() as s:
    run_2xyt, run_default = s.get(Run, ids["2xYT"]), s.get(Run, ids["default"])
    check("a 2xYT run is normalized against the 2xYT no-ncAA run", find_baseline_run(s, run_2xyt).id == ids["control 2xYT"])
    check("a 14 aa AI run is normalized against the 14 aa AI no-ncAA run", find_baseline_run(s, run_default).id == ids["control default"])
    # without a choice the plate's most recent no-ncAA run of the same medium is stored, so the medium decides which one it is
    for run, control in ((run_2xyt, "control 2xYT"), (run_default, "control default")):
        found = find_automatic_baseline_run(s, plate_id=run.plate_id, media=run.media, incubation_time=run.incubation_time, run_date="2026-12-31", plate_reader=run.plate_reader)
        check(f"the automatic baseline of a {run.media} run is the {run.media} no-ncAA run", found is not None and found.id == ids[control])
    check("the automatic baseline of a TB run: none, the plate has no TB no-ncAA run", find_automatic_baseline_run(s, plate_id=run_2xyt.plate_id, media="TB", incubation_time="16-32 h", run_date="2026-12-31", plate_reader="Spark") is None)
c = sqlite3.connect(DB)
n_fold = lambda run_id: c.execute("select count(*) from well_measurement where run_id = ? and relative_to_no_ncaa is not null", (run_id,)).fetchone()[0]
check("fold changes against the no-ncAA run of the same medium", n_fold(ids["2xYT"]) > 0 and n_fold(ids["default"]) > 0, (n_fold(ids["2xYT"]), n_fold(ids["default"])))
c.close()

shutil.rmtree(WORK / staged["2xYT"])
shutil.copytree(plain[0], WORK / (plain[0].name.rsplit("_", 2)[0] + "_LB_" + "_".join(plain[0].name.rsplit("_", 2)[1:])))
p = subprocess.run([sys.executable, script, "--runs-dir", str(WORK)], env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
check("a folder with another medium fails with a message about the ncAA", "1 failed" in p.stdout and "_LB' matches 0 substrates" in p.stdout, p.stdout[-400:])

# ---------------------------------------------------------------- upload form and API
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)
form = client.get("/api/ui/runs/upload-form").json()
check("the upload form offers 14 aa AI (the default), 2xYT and TB", form["default_media"] == "14 aa AI" and form["media_options"] == ["14 aa AI", "2xYT", "TB"], form)
c = sqlite3.connect(DB)
plates = dict((n, i) for i, n in c.execute("select id, name from plate"))
c.close()
xlsx = next((plain[0] / "Export" / "xlsx").glob("*.xlsx"))
data = xlsx.read_bytes()


def upload(api, expect=(200, 201), **fields):
    form = {"plate_id": str(plates["Kan plate 2"]), "condition_label": "no ncAA", "run_date": "2026-10-23", **fields}
    files = {"file": (xlsx.name, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    r = client.post("/api/runs" if api else "/api/ui/runs/upload", data=form, files=files)
    c = sqlite3.connect(DB)
    row = c.execute("select id, media from run order by id desc limit 1").fetchone()
    n = c.execute("select count(*) from run").fetchone()[0]
    c.close()
    return r, row, n


r, row, n0 = upload(False)
check("form without a media field: the default", r.status_code == 200 and row[1] == "14 aa AI", (r.status_code, row))
r, row, n1 = upload(False, media="2xYT")
check("form: 2xYT is stored", r.status_code == 200 and row[1] == "2xYT", (r.status_code, row))
r, row, _ = upload(False, media="TB")
check("form: TB is stored", r.status_code == 200 and row[1] == "TB", (r.status_code, row))
n1 = sqlite3.connect(DB).execute("select count(*) from run").fetchone()[0]
r, row, n2 = upload(False, media="LB")
check("form: another medium is refused with a message (400) and nothing is stored", r.status_code == 400 and "media must be one of" in r.text and n2 == n1, (r.text[:200], n1, n2))
r, row, _ = upload(True)
check("API without media: the default", r.status_code == 201 and row[1] == "14 aa AI", (r.status_code, row))
r, row, _ = upload(True, media="2xYT")
api_id = row[0]
check("API: 2xYT is stored", r.status_code == 201 and row[1] == "2xYT" and r.json()["run"]["media"] == "2xYT", (r.status_code, row))
r, row, _ = upload(True, media="TB")
check("API: TB is stored", r.status_code == 201 and row[1] == "TB" and r.json()["run"]["media"] == "TB", (r.status_code, row))
n_before = sqlite3.connect(DB).execute("select count(*) from run").fetchone()[0]
r, row, n3 = upload(True, media="LB")
check("API: another medium is refused (422) and nothing is stored", r.status_code == 422 and "media must be one of" in r.text and n3 == n_before, (r.status_code, r.text[:200], n_before, n3))
detail = client.get(f"/api/runs/{api_id}").json()
check("API run detail and the run page data show the medium", detail["media"] == "2xYT" and client.get(f"/api/ui/runs/{api_id}").json()["run"]["media"] == "2xYT")

# every list of runs has the medium of each
c = sqlite3.connect(DB)
plate_id, substrate_id = c.execute("select plate_id, substrate_id from run where id = ?", (ids["2xYT"],)).fetchone()
synthetase_id = c.execute(
    "select pw.synthetase_id from well_measurement m join plate_well pw on pw.id = m.plate_well_id "
    "where m.run_id = ? and pw.role = 'assigned_construct' and pw.synthetase_id is not null limit 1", (ids["2xYT"],)).fetchone()
c.close()


check("plate page: the runs have their media", {"2xYT", "14 aa AI"} <= {r["media"] for r in client.get(f"/api/ui/plates/{plate_id}").json()["runs"]})
if synthetase_id:
    check("synthetase page: screening results have their media", "2xYT" in {r["media"] for r in client.get(f"/api/ui/synthetases/{synthetase_id[0]}").json()["results"]})
check("substrate page: screening results have their media", "2xYT" in {r["media"] for r in client.get(f"/api/ui/substrates/{substrate_id}").json()["results"]})

shutil.rmtree(WORK, ignore_errors=True)
finish()
