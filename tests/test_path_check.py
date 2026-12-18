"""The upload refuses a path length outside 0.25-1 cm (96-well plates): the path-control wells held no water. The override stores the run as measured.
Uses two exports of plate Kan3 made from the stored runs (tests/fake_exports.py): the no-ncAA run of 2026-10-27 (run 61: its water grids give a path
of 0.019 cm, the run that a data migration repaired afterwards) and a good one (run 71, pAF of 2026-11-04, 0.466 cm).
AARS_DB_PATH = a scratch copy of a database of the current schema."""
import io
import os
import sqlite3
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)

DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)

from core.db import SessionLocal  # noqa: E402
from core.importers.platereader_runs import import_run_folder  # noqa: E402
from core.appsettings import get  # noqa: E402
from core.run_ingest import RunIngestError, ingest_plate_reader_run  # noqa: E402

import tempfile  # noqa: E402

from fake_exports import run_id, write_folder  # noqa: E402

RUNS = Path(tempfile.mkdtemp())
BAD_FOLDER = write_folder(DB, run_id(DB, "Kan3", "no ncAA", "2026-10-27"), RUNS, "DS_MK aaRS screen Kan3_no_ncAA_20261027_114957")
GOOD_FOLDER = write_folder(DB, run_id(DB, "Kan3", "pAF", "2026-11-04"), RUNS, "DS_MK aaRS screen Kan3_pAF_20261104_144110")
BAD = next((BAD_FOLDER / "Export" / "xlsx").glob("*.xlsx"))
GOOD = next((GOOD_FOLDER / "Export" / "xlsx").glob("*.xlsx"))
PLATE, SUBSTRATE = 3, 56  # Kan3, BocK


def sql(query, *args):
    c = sqlite3.connect(DB)
    try:
        c.execute("pragma foreign_keys = on")
        rows = c.execute(query, args).fetchall()
        c.commit()
        return rows
    finally:
        c.close()


def counts():
    return sql("select (select count(*) from run), (select count(*) from well_measurement)")[0]


def upload(file, **extra):
    with SessionLocal() as db:
        return ingest_plate_reader_run(
            db, plate_id=PLATE, substrate_id=SUBSTRATE, condition_label="BocK", run_date="2026-12-01", operator=None, culture_volume_ul=100,
            diluent_volume_ul=100, filename=file.name, file_bytes=io.BytesIO(file.read_bytes()), **extra,
        )


# ---------------------------------------------------------------- the range fits the runs that are stored
lengths = [r[0] for r in sql("select path_length_cm_used from run")]
check("the range is wider than the runs stored so far and excludes the repaired 0.02 cm", get("runs.path_length_min_cm") < min(lengths) and max(lengths) < get("runs.path_length_max_cm") and get("runs.path_length_min_cm") > 0.1,
      (min(lengths), max(lengths)))

# ---------------------------------------------------------------- a path length without water is refused and nothing is stored
before = counts()
try:
    upload(BAD)
    check("an export with a path length of 0.02 cm is refused", False)
except RunIngestError as exc:
    check("an export with a path length of 0.02 cm is refused", True)
    message = str(exc)
    check("the message names the path length, the likely cause and the override", ("0.01" in message or "0.02" in message) and "path-control wells" in message and "allow" in message and "Kan plate 3" in message, message[:300])
    print("  message:", message)
check("a refused upload stores nothing (runs, measurements)", counts() == before, (before, counts()))

# ---------------------------------------------------------------- a good export is accepted as before
result = upload(GOOD)
check("a normal export is accepted", 0.4 < result.run.path_length_cm_used < 0.5, result.run.path_length_cm_used)
check("... and stores its measurements", counts()[1] > before[1])

# ---------------------------------------------------------------- the override stores the run as measured
after_good = counts()
result = upload(BAD, allow_unusual_path=True)
check("with allow_unusual_path the same export is stored as measured", result.run.path_length_cm_used < 0.05 and counts()[0] == after_good[0] + 1, result.run.path_length_cm_used)

# ---------------------------------------------------------------- only 96-well plates are checked
sql("update plate set format = 384 where id = ?", PLATE)
try:
    stored = upload(BAD)
    check("a plate of another format is not checked", stored.run.path_length_cm_used < 0.05)
finally:
    sql("update plate set format = 96 where id = ?", PLATE)

# ---------------------------------------------------------------- the folder importer
sql("delete from run where plate_id = ? and source_filename = ?", PLATE, BAD.name)
with SessionLocal() as db:
    refused = import_run_folder(db, BAD_FOLDER)
check("importer: the folder fails with the reason", refused.status == "failed" and "path length" in refused.detail, (refused.status, refused.detail[:120]))
check("importer: nothing was stored for it", not sql("select 1 from run where source_filename = ?", BAD.name))
with SessionLocal() as db:
    allowed = import_run_folder(db, BAD_FOLDER, allow_unusual_path=True)
check("importer: allow_unusual_path imports it", allowed.status == "imported" and sql("select path_length_cm_used from run where source_filename = ?", BAD.name)[0][0] < 0.05, (allowed.status, allowed.detail[:120]))
sql("delete from run where plate_id = ? and source_filename = ?", PLATE, GOOD.name)
with SessionLocal() as db:
    check("importer: a normal folder imports", import_run_folder(db, GOOD_FOLDER).status == "imported")
# (the no-ncAA run of the folder stays: the API runs below are normalized against it)

# ---------------------------------------------------------------- the API and the upload form
try:
    from fastapi.testclient import TestClient  # noqa: E402

    client = TestClient(__import__("app.main", fromlist=["app"]).app)
    form = {"plate_id": PLATE, "substrate_id": SUBSTRATE, "condition_label": "BocK", "run_date": "2026-12-02"}
    files = lambda: {"file": (BAD.name, BAD.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    n = counts()[0]
    r = client.post("/api/runs", data=form, files=files())
    check("API: a path length without water gives 422 with the reason", r.status_code == 422 and "path length" in r.text and "allow_unusual_path" in r.text, (r.status_code, r.text[:200]))
    check("API: nothing was stored", counts()[0] == n)
    r = client.post("/api/runs", data={**form, "allow_unusual_path": "true"}, files=files())
    check("API: allow_unusual_path=true stores it", r.status_code == 201 and r.json()["run"]["path_length_cm_used"] < 0.05, (r.status_code, r.text[:200]))
    check("upload form data is served (the checkbox for an unusual path length is part of the frontend form)", client.get("/api/ui/runs/upload-form").status_code == 200)
    n = counts()[0]
    r = client.post("/api/ui/runs/upload", data={**form, "include_in_analysis": "on"}, files=files())
    check("form: the refusal is 400 with the reason and nothing is stored", r.status_code == 400 and "path length" in r.json()["detail"] and counts()[0] == n, r.text[:200])
    r = client.post("/api/ui/runs/upload", data={**form, "allow_unusual_path": "on"}, files=files())
    check("form: the checkbox stores the run", r.status_code == 200 and r.json()["run"]["id"] and counts()[0] == n + 1, r.text[:200])
except ImportError as exc:  # TestClient needs httpx2 in this environment
    check("(API and form not tested: TestClient unavailable)", True, exc)

finish()
