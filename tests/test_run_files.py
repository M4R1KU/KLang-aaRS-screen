"""The copy of a run's xlsx in the data folder: the full file name, Run.stored_filename, the copy made by ingest (upload form, API, folder importer) and
removed again by a rollback. Runs on the DB in AARS_DB_PATH (a scratch copy of the test fixture); the copies go to a scratch folder."""

import io
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

work = Path(tempfile.mkdtemp())
os.environ["AARS_PLATEREADER_FILES_DIR"] = str(work / "platereader_files")  # before anything reads the folder

from _helpers import ROOT, check, check_schema_matches_models, finish  # noqa: E402 (also puts the project root on sys.path)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.main import app  # noqa: E402
from core.db import engine  # noqa: E402
from core.importers.platereader_runs import import_run_folder  # noqa: E402
from core.models import Run  # noqa: E402
from core.paths import platereader_files_dir  # noqa: E402
from core.run_ingest import ingest_plate_reader_run  # noqa: E402
from core.run_ingest.files import _token, run_file_name  # noqa: E402

DB = Path(engine.url.database)
FILES = platereader_files_dir()
check("the folder of the copies is the one the test set", FILES == work / "platereader_files", FILES)

# ---------------------------------------------------------------- the name
name = run_file_name(run_id=1, run_date="2026-10-08", operator="XY", plate="Amp1", mirrored=True, ncaa="BocK", concentration_mm=2.0, media="14 aa AI",
                     incubation_time="16-32 h", plate_reader="Spark")
check("a full name", name == "20261008_XY_Amp1_Mirrored_BocK_2mM_14-aa-AI_16-32h_Spark_run1.xlsx", name)
name = run_file_name(run_id=7, run_date="2026-11-06", operator=None, plate="PCC-only plate", mirrored=False, ncaa=None, concentration_mm=None, media="2xYT",
                     incubation_time="32-54 h", plate_reader="VarioSkan")
check("no operator, no ncAA (no concentration), not mirrored, a plate name with spaces", name == "20261106_PCC-only-plate_no_ncAA_2xYT_32-54h_VarioSkan_run7.xlsx", name)
name = run_file_name(run_id=9, run_date="2026-11-06", operator="JH", plate="Kan1", mirrored=False, ncaa="4-Br/F: x", concentration_mm=10.0, media="TB",
                     incubation_time="16-32 h", plate_reader="Spark")
check("characters that cannot be in a name become one '-', 10 mM", name == "20261106_JH_Kan1_4-Br-F-x_10mM_TB_16-32h_Spark_run9.xlsx", name)
check("a no-ncAA run has no concentration even if one is given", "mM" not in run_file_name(run_id=2, run_date="2026-01-02", operator="XY", plate="Kan1", mirrored=False, ncaa=None,
      concentration_mm=2.0, media="TB", incubation_time="16-32 h", plate_reader="Spark"))

# ---------------------------------------------------------------- the column
con = sqlite3.connect(DB)
check("run.stored_filename exists", "stored_filename" in {r[1] for r in con.execute("pragma table_info(run)")})
check("the runs of the fixture have none", con.execute("select count(*) from run where stored_filename is not null").fetchone()[0] == 0)
con.close()
check_schema_matches_models()
# ---------------------------------------------------------------- ingest (plate Kan 2: run 14 = no ncAA, run 15 = BocK)
from fake_exports import spark_bytes, write_folder  # noqa: E402

xlsx_bytes = spark_bytes(DB, 14)  # the Kan plate 2 no-ncAA run, rebuilt from the stored run
MIRRORED = Path(tempfile.mkdtemp())  # the run folders of two mirrored Amp1 runs (1: BocK, 39: no ncAA), rebuilt from the stored runs
for run_number, folder_name in ((1, "DS_MK aaRS screen Amp1_Mirrored_BocK_20261008_102015"), (39, "DS_MK aaRS screen Amp1_Mirrored_no_ncAA_20261008_122340")):
    write_folder(DB, run_number, MIRRORED, folder_name, mirrored=True)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
with Session(engine) as db:
    plate2, substrate_id = db.get(Run, 15).plate_id, db.get(Run, 15).substrate_id


def ingest(db, **kwargs):
    base = dict(plate_id=plate2, substrate_id=substrate_id, condition_label="x", run_date="2026-10-30", operator="XY", culture_volume_ul=100, diluent_volume_ul=100,
                filename="kan2.xlsx", file_bytes=io.BytesIO(xlsx_bytes))
    return ingest_plate_reader_run(db, **{**base, **kwargs})


with Session(engine) as db:
    run = ingest(db, layout_mirrored=False, incubation_time="16-32 h", commit=False).run
    stored = run.stored_filename
    check("ingest stores the copy under the full name and keeps the original name", stored is not None and stored.startswith("20261030_XY_Kan2_") and stored.endswith(f"_Spark_run{run.id}.xlsx")
          and run.source_filename == "kan2.xlsx", (stored, run.source_filename))
    check("the copy has the bytes of the upload", (FILES / stored).read_bytes() == xlsx_bytes)
    check("not mirrored: no Mirrored in the name", "Mirrored" not in stored, stored)
    mirrored = ingest(db, layout_mirrored=True, run_date="2026-10-31", filename="kan2m.xlsx", commit=False).run
    check("mirrored: it is in the name", "_Kan2_Mirrored_BocK_" in mirrored.stored_filename, mirrored.stored_filename)
    control = ingest(db, substrate_id=None, condition_label="no ncAA", run_date="2026-10-29", operator=None, media="2xYT", incubation_time="32-54 h", filename="c.xlsx", commit=False).run
    check("a no-ncAA run: no ncAA concentration, no operator, its medium and time", control.stored_filename == f"20261029_Kan2_no_ncAA_2xYT_32-54h_Spark_run{control.id}.xlsx", control.stored_filename)
    ids = [run.id, mirrored.id, control.id]
    names = [run.stored_filename, mirrored.stored_filename, control.stored_filename]
    check("every run has its own file", len(set(names)) == 3 and all((FILES / n).is_file() for n in names))
    db.rollback()  # flushed only (commit=False): the three runs and their copies go
    check("a rolled-back transaction removes its copies", not any((FILES / n).exists() for n in names), [n for n in names if (FILES / n).exists()])
    check("... and the runs", db.scalar(select(Run.id).where(Run.id.in_(ids))) is None)

    named = db.get(Run, 15).substrate
    keep_abbreviation, named.abbreviation = named.abbreviation, None  # a substrate without an abbreviation is named by its full name
    unabbreviated = ingest(db, run_date="2026-10-28", filename="u.xlsx", commit=False).run
    check("a substrate without an abbreviation: its full name", f"_Kan2_{_token(named.full_name)}_" in unabbreviated.stored_filename, (unabbreviated.stored_filename, named.full_name))
    db.rollback()
    named = db.get(Run, 15).substrate
    check("... (the abbreviation is back after the rollback)", named.abbreviation == keep_abbreviation)

    kept = ingest(db, run_date="2026-11-01", filename="kept.xlsx").run
    kept_name = kept.stored_filename
    check("committed: the file stays and the name is in the database", (FILES / kept_name).is_file() and db.get(Run, kept.id).stored_filename == kept_name)
    two = ingest(db, run_date="2026-11-02", filename="two.xlsx", commit=False).run
    one_more = ingest(db, run_date="2026-11-03", filename="three.xlsx", commit=False).run
    pair = [two.stored_filename, one_more.stored_filename]
    db.rollback()
    check("two runs stored with commit=False and rolled back together: both copies go, the committed one stays", not any((FILES / n).exists() for n in pair) and (FILES / kept_name).is_file())

# a copy that cannot be written fails before anything is stored
blocked = work / "blocked"
blocked.write_text("a file where the folder should be", encoding="utf-8")
os.environ["AARS_PLATEREADER_FILES_DIR"] = str(blocked / "inside")
with Session(engine) as db:
    n = len(db.scalars(select(Run.id)).all())
    try:
        ingest(db, run_date="2026-11-04", filename="nowhere.xlsx")
        check("a data folder that cannot be written to refuses the run", False)
    except OSError:
        db.rollback()
        check("a data folder that cannot be written to refuses the run", len(db.scalars(select(Run.id)).all()) == n)
os.environ["AARS_PLATEREADER_FILES_DIR"] = str(work / "platereader_files")

# ---------------------------------------------------------------- the upload form (an uploaded no-ncAA run is stored with the run) and the API
client = TestClient(app)
data = {"plate_id": str(plate2), "substrate_id": str(substrate_id), "condition_label": "+BocK", "run_date": "2026-11-05", "operator": "JH",
        "plate_reader": "Spark", "layout_mirrored": "1", "baseline_choice": "upload", "control_run_date": "2026-11-04"}
r = client.post("/api/ui/runs/upload", data=data, files={"file": ("run.xlsx", xlsx_bytes, XLSX), "control_file": ("control.xlsx", xlsx_bytes, XLSX)})
check("form: the run and its uploaded no-ncAA run are stored", r.status_code == 200, r.text[:300])
with Session(engine) as db:
    created = db.get(Run, r.json()["run"]["id"])
    control = db.get(Run, created.baseline_run_id)
    check("form: both have a copy, the control one without the form's mirrored flag", (FILES / created.stored_filename).is_file() and (FILES / control.stored_filename).is_file()
          and "_JH_Kan2_Mirrored_BocK_" in created.stored_filename and "Mirrored" not in control.stored_filename and "_no_ncAA_" in control.stored_filename,
          (created.stored_filename, control.stored_filename))
    page_run = client.get(f"/api/ui/runs/{created.id}").json()["run"]
    check("the run page data carries the source and the stored file name", page_run["source_filename"] == "run.xlsx" and page_run["stored_filename"] == created.stored_filename, page_run)
r = client.post("/api/ui/runs/upload", data={**data, "run_date": "2026-11-06", "allow_unusual_path": ""}, files={"file": ("bad.xlsx", b"not an xlsx", XLSX), "control_file": ("control.xlsx", xlsx_bytes, XLSX)})
check("form: a bad file is refused, and the control run uploaded with it leaves no copy", r.status_code == 400 and sorted(p.name for p in FILES.iterdir() if "20261104" in p.name and "no_ncAA" in p.name) == [control.stored_filename],
      (r.status_code, sorted(p.name for p in FILES.iterdir())))
r = client.post("/api/runs", data={"plate_id": str(plate2), "substrate_id": str(substrate_id), "condition_label": "+BocK", "run_date": "2026-11-07"},
                files={"file": ("api.xlsx", xlsx_bytes, XLSX)})
check("API: the run has a copy", r.status_code == 201 and (FILES / client.get(f"/api/runs/{r.json()['run']['id']}").json()["stored_filename"]).is_file(), r.text[:300])

# ---------------------------------------------------------------- the folder importer (the time of the folder name is not part of the name; Mirrored is)
for source in ("DS_MK aaRS screen Amp1_Mirrored_BocK_20261008_102015", "DS_MK aaRS screen Amp1_Mirrored_no_ncAA_20261008_122340"):
    target = work / "folders" / source.replace("20261008", "20261120")
    shutil.copytree(MIRRORED / source, target)
    original = next((target / "Export" / "xlsx").glob("*.xlsx"))
    original.rename(original.with_name(f"copy_{original.name}"))  # not "already imported": the run of the original folder is in the database
with Session(engine) as db:
    ncaa_folder = next(p for p in (work / "folders").iterdir() if "BocK" in p.name)
    r = import_run_folder(db, ncaa_folder)
    check("importer: the run is imported", r.status == "imported", r.detail)
    imported = db.scalar(select(Run).where(Run.run_date == "2026-11-20", Run.condition_label == "BocK"))
    control = db.get(Run, imported.baseline_run_id)
    check("importer: the copy has the full name, mirrored from the folder name", imported.stored_filename == f"20261120_MK_Amp1_Mirrored_BocK_2mM_14-aa-AI_16-32h_Spark_run{imported.id}.xlsx"
          and (FILES / imported.stored_filename).is_file() and imported.source_filename.startswith("copy_"), imported.stored_filename)
    check("importer: so has the no_ncAA run it brought with it", control.stored_filename == f"20261120_MK_Amp1_Mirrored_no_ncAA_14-aa-AI_16-32h_Spark_run{control.id}.xlsx"
          and (FILES / control.stored_filename).is_file(), control.stored_filename)
    check("importer: the copy is the xlsx of the folder", (FILES / imported.stored_filename).read_bytes() == next((ncaa_folder / "Export" / "xlsx").glob("*.xlsx")).read_bytes())

shutil.rmtree(work, ignore_errors=True)
finish()
