"""The incubation time of a run ("16-32 h" by default or "32-54 h"): the column and its migration (the time moves out of the condition label), the
folder name, the ingest function, the API, the upload form, the run page, and the automatic baseline (same medium AND incubation time).
Runs on the DB in AARS_DB_PATH (a scratch copy of the test fixture)."""

import io
import shutil
import sqlite3
import tempfile
from pathlib import Path

from _helpers import ROOT, check, check_schema_matches_models, finish  # noqa: E402 (also puts the project root on sys.path)

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.main import app
from app.routers.ui_runs import delete_run as run_delete
from core.db import engine
from core.importers.platereader_runs import FolderNameError, import_run_folder, parse_folder_name
from core.models import Run
from core.run_ingest import (
    DEFAULT_INCUBATION,
    INCUBATION_TIMES,
    RunIngestError,
    find_automatic_baseline_run,
    incubation_from_hours,
    ingest_plate_reader_run,
)

DB = Path(engine.url.database)

# ---------------------------------------------------------------- the brackets
check("the two brackets", INCUBATION_TIMES == ("16-32 h", "32-54 h") and DEFAULT_INCUBATION == "16-32 h")
check("hours -> bracket", [incubation_from_hours(h) for h in (16, 24, 31.9, 32, 48, 54)] == ["16-32 h", "16-32 h", "16-32 h", "32-54 h", "32-54 h", "32-54 h"])
for hours in (8, 15.9, 54.1, 72):
    try:
        incubation_from_hours(hours)
        check(f"{hours} h is outside the brackets", False)
    except ValueError as exc:
        check(f"{hours} h is outside the brackets", "outside" in str(exc), exc)

# ---------------------------------------------------------------- the column
c = sqlite3.connect(DB)
columns = {r[1]: r for r in c.execute("pragma table_info(run)")}
check("run.incubation_time is NOT NULL and defaults to '16-32 h'", "incubation_time" in columns and columns["incubation_time"][3] == 1 and "16-32 h" in str(columns["incubation_time"][4]), columns.get("incubation_time"))
check("every run has one of the two", c.execute("select count(*) from run where incubation_time not in ('16-32 h', '32-54 h')").fetchone()[0] == 0)
try:
    c.execute("update run set incubation_time = '24 h' where id = (select min(id) from run)")
    check("the database refuses another time", False)
except sqlite3.IntegrityError:
    check("the database refuses another time", True)
c.rollback()
check("no condition label ends with a time any more", not [r for r in c.execute("select condition_label from run") if r[0].rstrip()[-1:] == "h" and r[0].rstrip()[-2:-1].isdigit()])
c.close()
check_schema_matches_models()

# ---------------------------------------------------------------- the folder name
PREFIX = "DS_MK aaRS screen "
SUFFIX = "_20261008_102015"


def parsed(middle):
    return parse_folder_name(Path(PREFIX + middle + SUFFIX))


check("no time in the name: 16-32 h", parsed("Kan1_BocK").incubation_time == "16-32 h")
check("48h after the ncAA: 32-54 h", parsed("Kan1_BocK_48h").incubation_time == "32-54 h" and parsed("Kan1_BocK_48h").ncaa_token == "BocK")
check("24h: 16-32 h, the match ignores case", parsed("Kan1_BocK_24H").incubation_time == "16-32 h" and parsed("Kan1_BocK_24H").ncaa_token == "BocK")
check("after the medium, with Mirrored and a concentration", (lambda f: (f.media, f.incubation_time, f.mirrored, f.concentration_mm, f.ncaa_token))(parsed("Kan1_Mirrored_10mM_4-BrF_TB_48h")) == ("TB", "32-54 h", True, 10.0, "4-BrF"))
check("no_ncAA with a time", parsed("Amp1_no_ncAA_2xYT_48h").is_no_ncaa and parsed("Amp1_no_ncAA_2xYT_48h").incubation_time == "32-54 h" and parsed("Amp1_no_ncAA_48h").media == "14 aa AI")
check("an ncAA that ends in h is not cut", parsed("Kan1_BocKh").ncaa_token == "BocKh" and parsed("Kan1_BocKh").incubation_time == "16-32 h")
try:
    parsed("Kan1_BocK_8h")
    check("hours outside the brackets fail the folder name", False)
except FolderNameError as exc:
    check("hours outside the brackets fail the folder name", "outside" in str(exc), exc)

# ---------------------------------------------------------------- ingest, the automatic baseline, API (plate Kan 2: runs 14 = no ncAA, 15 = BocK)
from fake_exports import spark_bytes, write_folder  # noqa: E402

xlsx_bytes = spark_bytes(DB, 14)  # the Kan plate 2 no-ncAA run, rebuilt from the stored run
FAKE = Path(tempfile.mkdtemp())
BOCK = write_folder(DB, 3, FAKE, "DS_MK aaRS screen Kan1_BocK_20260917_100102")  # Kan1 BocK with its no-ncAA run, for the folder importer below
NO_NCAA = write_folder(DB, 2, FAKE, "DS_MK aaRS screen Kan1_no_ncAA_20260917_094246")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
with Session(engine) as db:
    plate2 = db.get(Run, 15).plate_id
    substrate_id = db.get(Run, 15).substrate_id
    check("test setup: run 14 is a 16-32 h no-ncAA run, run 15 a ncAA run of the plate", db.get(Run, 14).substrate_id is None and db.get(Run, 14).plate_id == plate2 and db.get(Run, 14).incubation_time == "16-32 h")


def ingest(db, **kwargs):
    base = dict(plate_id=plate2, substrate_id=substrate_id, condition_label="x", run_date="2026-10-30", operator=None, culture_volume_ul=100, diluent_volume_ul=100,
                filename="kan2.xlsx", file_bytes=io.BytesIO(xlsx_bytes))
    return ingest_plate_reader_run(db, **{**base, **kwargs})


with Session(engine) as db:
    n = len(db.scalars(select(Run.id)).all())
    try:
        ingest(db, incubation_time="24 h")
        check("ingest refuses a time that is not a bracket", False)
    except RunIngestError as exc:
        check("ingest refuses a time that is not a bracket", "incubation_time must be one of 16-32 h, 32-54 h" in str(exc), exc)
    db.rollback()
    try:
        ingest(db, incubation_time="32-54 h")
        check("a 32-54 h ncAA run without a 32-54 h no-ncAA run is refused (the 16-32 h one does not fit)", False)
    except RunIngestError as exc:
        check("a 32-54 h ncAA run without a 32-54 h no-ncAA run is refused (the 16-32 h one does not fit)", "no no-ncAA run" in str(exc) and "32-54 h" in str(exc), exc)
    db.rollback()
    check("... and nothing is stored", len(db.scalars(select(Run.id)).all()) == n)
    default = ingest(db).run
    check("the default is 16-32 h and the automatic baseline is run 14", default.incubation_time == "16-32 h" and default.baseline_run_id == 14)
    # a 32-54 h no-ncAA run, newer than run 14: only runs of its own time take it
    long_control = ingest(db, substrate_id=None, condition_label="no ncAA", run_date="2026-10-01", incubation_time="32-54 h", filename="long_control.xlsx").run
    long_control_id = long_control.id
    check("a no-ncAA run takes the time it is given, and has no baseline", long_control.incubation_time == "32-54 h" and long_control.baseline_run_id is None)
    long_run = ingest(db, incubation_time="32-54 h").run
    check("a 32-54 h ncAA run takes the 32-54 h no-ncAA run", long_run.incubation_time == "32-54 h" and long_run.baseline_run_id == long_control_id)
    short_run = ingest(db, run_date="2026-10-31").run
    check("a 16-32 h ncAA run does not take the newer 32-54 h no-ncAA run: run 14", short_run.baseline_run_id == 14)
    check("find_automatic_baseline_run looks at the time", find_automatic_baseline_run(db, plate_id=plate2, media="14 aa AI", incubation_time="32-54 h", run_date="2026-12-31", plate_reader="Spark").id == long_control_id
          and find_automatic_baseline_run(db, plate_id=plate2, media="14 aa AI", incubation_time="16-32 h", run_date="2026-12-31", plate_reader="Spark").id != long_control_id)
    chosen = ingest(db, run_date="2026-10-31", baseline_run_id=long_control_id).run
    check("a chosen baseline of another incubation time is allowed (the choice is the user's)", chosen.baseline_run_id == long_control_id and chosen.incubation_time == "16-32 h")
    long_run_id = long_run.id

client = TestClient(app)
form = client.get("/api/ui/runs/upload-form").json()
check("the upload form offers the two times with the default, and the no-ncAA runs carry theirs", form["incubation_options"] == ["16-32 h", "32-54 h"] and form["default_incubation"] == "16-32 h"
      and all("incubation_time" in r for r in form["control_runs"]) and {r["incubation_time"] for r in form["control_runs"] if r["id"] == long_control_id} == {"32-54 h"})


def api(**fields):
    data = {"plate_id": str(plate2), "substrate_id": str(substrate_id), "condition_label": "+BocK", "run_date": "2026-11-02", **fields}
    return client.post("/api/runs", data=data, files={"file": ("run.xlsx", xlsx_bytes, XLSX)})


r = api(incubation_time="32-54 h")
check("API: incubation_time is stored and returned", r.status_code == 201 and r.json()["run"]["incubation_time"] == "32-54 h" and r.json()["run"]["baseline_run_id"] == long_control_id, r.text[:300])
r = api()
check("API: the default is 16-32 h", r.status_code == 201 and r.json()["run"]["incubation_time"] == "16-32 h", r.text[:300])
r = api(incubation_time="24 h")
check("API: another value is refused (422)", r.status_code == 422 and "incubation_time must be one of" in r.json()["detail"], r.text[:300])
check("API: the run detail and the run list have it", client.get("/api/runs/15").json()["incubation_time"] == "16-32 h" and all("incubation_time" in x for x in client.get("/api/runs").json()))


def upload(**fields):
    data = {"plate_id": str(plate2), "substrate_id": str(substrate_id), "condition_label": "+BocK", "run_date": "2026-11-03", **fields}
    files = {"file": ("run.xlsx", xlsx_bytes, XLSX)}
    if fields.get("baseline_choice") == "upload":
        files["control_file"] = ("control.xlsx", xlsx_bytes, XLSX)
    return client.post("/api/ui/runs/upload", data=data, files=files)


r = upload(incubation_time="32-54 h")
check("form: automatic baseline of the chosen time", r.status_code == 200 and r.json()["baseline"]["id"] == long_control_id, r.text[:300])
r = upload(incubation_time="32-54 h", baseline_choice="upload", control_run_date="2026-11-01")
body = r.json()
with Session(engine) as db:
    created = db.get(Run, body["run"]["id"])
    control = db.get(Run, created.baseline_run_id)
    check("form: an uploaded no-ncAA run has the incubation time of the form", r.status_code == 200 and created.incubation_time == "32-54 h" and control.incubation_time == "32-54 h" and control.substrate_id is None, r.text[:300])
r = upload(incubation_time="24 h")
check("form: another value is refused (400)", r.status_code == 400 and "incubation_time must be one of" in r.json()["detail"], r.text[:300])

# ---------------------------------------------------------------- run page and plate page
page = client.get("/api/ui/runs/15").json()
check("run page: the time and the options", page["run"]["incubation_time"] == "16-32 h" and page["incubation_options"] == ["16-32 h", "32-54 h"])
check("run page: the baseline options carry their time", all("incubation_time" in o for o in page["baseline_options"]))
r = client.post("/api/ui/runs/15/incubation", data={"incubation_time": "32-54 h"})
page = client.get("/api/ui/runs/15").json()
check("changing the time of a run", r.status_code == 200 and page["run"]["incubation_time"] == "32-54 h" and page["baseline_run_id"] == 14, r.text)
r = client.post("/api/ui/runs/15/incubation", data={"incubation_time": "24 h"})
check("another value is refused (400)", r.status_code == 400 and client.get("/api/ui/runs/15").json()["run"]["incubation_time"] == "32-54 h", r.text)
check("an unknown run: 404", client.post("/api/ui/runs/999999/incubation", data={"incubation_time": "16-32 h"}).status_code == 404)
client.post("/api/ui/runs/15/incubation", data={"incubation_time": "16-32 h"})
plate_page = client.get(f"/api/ui/plates/{plate2}").json()
check("plate page: the runs list the time", plate_page["runs"] and all(r["incubation_time"] in ("16-32 h", "32-54 h") for r in plate_page["runs"]) and any(r["incubation_time"] == "32-54 h" for r in plate_page["runs"]))

# ---------------------------------------------------------------- the folder importer: the no_ncAA folder has the same incubation time
with Session(engine) as db:
    kan1 = db.get(Run, 3).plate_id
    for run in db.scalars(select(Run).where(Run.plate_id == kan1, Run.condition_label == "BocK", Run.run_date == "2026-09-17")).all():
        run_delete(run.id, db)
work = Path(tempfile.mkdtemp())
long_ncaa = work / BOCK.name.replace("Kan1_BocK_", "Kan1_BocK_48h_")
shutil.copytree(BOCK, long_ncaa)
shutil.copytree(NO_NCAA, work / NO_NCAA.name)
with Session(engine) as db:
    r = import_run_folder(db, long_ncaa)
    check("importer: a 48h folder fails when the only no_ncAA folder is a 16-32 h one", r.status == "failed" and "no no_ncAA folder" in r.detail and "32-54 h" in r.detail, r.detail)
    long_control_folder = work / NO_NCAA.name.replace("Kan1_no_ncAA_", "Kan1_no_ncAA_48h_").replace("_20260917_", "_20260916_")
    shutil.copytree(NO_NCAA, long_control_folder)
    r = import_run_folder(db, long_ncaa, dry_run=True)
    check("importer: dry run names the 48h no_ncAA folder and the time", r.status == "imported" and long_control_folder.name in r.detail and "32-54 h" in r.detail, r.detail)
    r = import_run_folder(db, long_ncaa)
    check("importer: with a 48h no_ncAA folder it imports (that folder first)", r.status == "imported", r.detail)
    ncaa = db.scalar(select(Run).where(Run.plate_id == kan1, Run.condition_label == "BocK", Run.run_date == "2026-09-17"))
    control = db.get(Run, ncaa.baseline_run_id)
    check("importer: both runs have 32-54 h, the ncAA run is normalized against the 48h one", ncaa.incubation_time == "32-54 h" and control.incubation_time == "32-54 h" and control.run_date == "2026-09-16"
          and control.substrate_id is None, (ncaa.incubation_time, control.incubation_time, control.run_date))
    run_delete(ncaa.id, db)
    plain = work / BOCK.name
    shutil.copytree(BOCK, plain)
    r = import_run_folder(db, plain)
    ncaa = db.scalar(select(Run).where(Run.plate_id == kan1, Run.condition_label == "BocK", Run.run_date == "2026-09-17"))
    check("importer: a folder without a time is 16-32 h and takes the 16-32 h no_ncAA folder", r.status == "imported" and ncaa.incubation_time == "16-32 h" and db.get(Run, ncaa.baseline_run_id).incubation_time == "16-32 h"
          and db.get(Run, ncaa.baseline_run_id).run_date == "2026-09-17", r.detail)
shutil.rmtree(work, ignore_errors=True)

finish()
