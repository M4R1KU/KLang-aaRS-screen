"""The plate reader of a run (Run.plate_reader: "Spark" or "VarioSkan") and the VarioSkan export: parser, upload form, API, run page.
AARS_DB_PATH = a scratch copy of a database of the current schema. The VarioSkan workbooks are made here with openpyxl in the layout of a
SkanIt export (sheets "Absorbance 1_01" / "Fluorescence 1_02", a grid under the corner cell "Abs" / "RFU", an "analysis" sheet that must be ignored)."""
import io
import os
import sqlite3
import sys
from pathlib import Path

import openpyxl

from _helpers import ROOT, check, finish, check_schema_matches_models  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)

from core.plate_reader import (  # noqa: E402
    DEFAULT_PLATE_READER, PLATE_READERS, PlateReaderParseError, ROWS, WELLS, parse_export, parse_varioskan_xlsx,
)


# ---------------------------------------------------------------- the workbooks
def grid_sheet(wb, title, corner, values, extra_text=None):
    """A measurement sheet: a header block, then the 8x12 grid with `corner` in its corner cell (values: well -> number / text / None)."""
    ws = wb.create_sheet(title)
    ws["A1"] = "Measurement results"
    ws["A5"] = extra_text or title
    ws.cell(10, 1, corner)
    for c in range(1, 13):
        ws.cell(10, 1 + c, c)
    for r, row in enumerate(ROWS):
        ws.cell(11 + r, 1, row)
        for c in range(1, 13):
            ws.cell(11 + r, 1 + c, values.get(f"{row}{c}"))
    ws.cell(30, 1, "Autoloading range A1 - M28")
    return ws


def workbook(od, gfp, order=("abs", "rfu"), analysis=True, sheets=2):
    """A VarioSkan-like workbook: the absorbance sheet, the fluorescence sheet, an `analysis` sheet with other numbers, information sheets."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    made = {"abs": lambda: grid_sheet(wb, "Absorbance 1_01", "Abs", od), "rfu": lambda: grid_sheet(wb, "Fluorescence 1_02", "RFU", gfp)}
    for kind in order[:sheets]:
        made[kind]()
    if analysis:
        grid_sheet(wb, "analysis", "Abs", {w: 99.0 for w in WELLS}, "analysis")
    info = wb.create_sheet("Instrument information")
    info["B3"], info["E3"] = "Name", "Varioskan LUX"
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return out


# OD 0.5 everywhere (a blank-like 0.04 in H10, H11); GFP 100 (WT A1: 1000, so GFP/OD 2000 against 200)
OD = {w: 0.5 for w in WELLS}
OD["H10"] = OD["H11"] = 0.04
GFP = {w: 100.0 for w in WELLS}
GFP["A1"] = 1000.0
GFP["B2"] = 500.0  # with OD 0.25: GFP/OD 2000, as much as the WT
OD["B2"] = 0.25
GFP["D4"] = "OVER"  # over range: no value, flagged
GFP["E5"] = None  # not measured
OD["F6"] = None
GFP["G7"] = 5000.0  # 5x the WT's GFP/OD600


def parse(**kwargs):
    return parse_varioskan_xlsx(workbook(OD, GFP, **{k: v for k, v in kwargs.items() if k in ("order", "analysis", "sheets")}), wt_control_wells={"A1"},
                                required_rows=kwargs.get("required_rows"))


# ---------------------------------------------------------------- the parser
check("the plate readers are Spark and VarioSkan, the default Spark", PLATE_READERS == ("Spark", "VarioSkan") and DEFAULT_PLATE_READER == "Spark")
run = parse()
w = run.wells
check("one read per well, from the first (absorbance) and second (fluorescence) sheet, not from the analysis sheet",
      w["A1"].gfp_reads == [1000.0] and w["A1"].od600_reads == [0.5] and w["C3"].gfp_mean_rfu == 100.0 and w["C3"].od600_mean == 0.5 and run.reads_per_well == 1)
check("no SD with one value, valid read counts are 0 / 1", w["A1"].gfp_sd_rfu is None and w["A1"].od600_sd is None and w["A1"].valid_gfp_reads_n == 1
      and w["E5"].valid_gfp_reads_n == 0 and w["F6"].valid_od600_reads_n == 0)
check("no path length: none on the run, no OD600/1 cm, no water absorbances, no rows",
      run.path_length_cm_used is None and run.path_before_cm is None and run.path_after_cm is None and run.path_used_by_row_cm == {}
      and w["A1"].od600_1cm is None and w["A1"].a977_before is None and w["A1"].a900_after is None and run.shaking_between_reads_s is None)
check("GFP/OD600 is GFP over the raw OD600 (the WT's is 2000)", abs(w["A1"].gfp_per_od600_1cm - 2000) < 1e-9 and abs(w["C3"].gfp_per_od600_1cm - 200) < 1e-9
      and abs(run.wt_gfp_per_od600_1cm - 2000) < 1e-9 and run.wt_by_row == {row: 2000.0 for row in ROWS})
check("relative to the WT: 1 for the WT and for a well with the same GFP/OD (B2), 0.1 for a tenth (C3), 5 for G7 (10000 against 2000)",
      w["A1"].relative_to_wt == 1.0 and abs(w["B2"].relative_to_wt - 1.0) < 1e-9 and abs(w["C3"].relative_to_wt - 0.1) < 1e-9 and abs(w["G7"].relative_to_wt - 5.0) < 1e-9)
check("an OVER cell is flagged and has no value; an empty cell is no value, not a flag",
      w["D4"].gfp_over_flags == [True] and w["D4"].gfp_reads == [None] and w["D4"].gfp_partially_saturated and w["D4"].relative_to_wt is None
      and w["E5"].gfp_over_flags == [False] and w["E5"].gfp_partially_saturated is False and w["E5"].gfp_per_od600_1cm is None and w["F6"].relative_to_wt is None)
check("the analysis sheet is ignored wherever it is: a workbook without one reads the same", parse(analysis=False).wells["C3"].relative_to_wt == w["C3"].relative_to_wt)

wb = openpyxl.load_workbook(workbook(OD, GFP))
wb.move_sheet("analysis", offset=-2)  # the analysis sheet first
buffer = io.BytesIO()
wb.save(buffer)
buffer.seek(0)
check("an analysis sheet in front does not take the place of the absorbance sheet", parse_varioskan_xlsx(buffer, wt_control_wells={"A1"}).wells["C3"].relative_to_wt == w["C3"].relative_to_wt)


def parse_error(source, **kwargs):
    try:
        parse_varioskan_xlsx(source, wt_control_wells={"A1"}, **kwargs)
    except PlateReaderParseError as exc:
        return str(exc)
    return None


message = parse_error(workbook(OD, GFP, order=("rfu", "abs")))
check("the fluorescence sheet first and an absorbance sheet second is refused: the absorbance has to come first", message is not None and "absorbance has to come first" in message, message)
message = parse_error(workbook(OD, GFP, order=("abs", "abs")))
check("two absorbance sheets (no fluorescence) are refused with a message about the second sheet", message is not None and "second (fluorescence)" in message and "'RFU'" in message, message)
message = parse_error(workbook(OD, GFP, sheets=1))
check("a single measurement sheet is refused", message is not None and "second" in message, message)
message = parse_error(io.BytesIO(b"not a workbook"))
check("a file that is no xlsx is refused", message is not None and "Could not read xlsx" in message, message)
message = parse_error(workbook(OD, {**GFP, "A1": None}))
check("a WT well without signal is refused", message is not None and "wild-type" in message, message)
try:
    parse_export(workbook(OD, GFP), "Tecan", path_control_wells=set(), wt_control_wells={"A1"})
    check("an unknown plate reader is refused", False)
except PlateReaderParseError as exc:
    check("an unknown plate reader is refused", "Unknown plate reader" in str(exc), exc)
by_dispatch = parse_export(workbook(OD, GFP), "VarioSkan", path_control_wells=set(), wt_control_wells={"A1"})
check("parse_export gives the VarioSkan parser for VarioSkan, with no path controls", by_dispatch.wells["C3"].relative_to_wt == w["C3"].relative_to_wt)

# ---------------------------------------------------------------- an export without absorbance: not OD normalized
nod = parse_varioskan_xlsx(workbook(OD, GFP, order=("rfu",)), wt_control_wells={"A1"})
nw = nod.wells
check("a fluorescence-only export (first sheet RFU, no absorbance) is read: not OD normalized, flagged on the run", nod.od_normalized is False and run.od_normalized is True)
check("no OD600 values or reads, the plain fluorescence stands in for GFP/OD600 (the WT's is 1000)",
      nw["C3"].od600_mean is None and nw["C3"].od600_reads == [] and nw["C3"].valid_od600_reads_n == 0 and nw["C3"].od600_1cm is None
      and nw["C3"].gfp_per_od600_1cm == 100.0 and nw["A1"].gfp_per_od600_1cm == 1000.0 and nod.wt_gfp_per_od600_1cm == 1000.0 and nod.path_length_cm_used is None)
check("relative to the WT is the plain fluorescence over the WT's: 1 / 0.1 (C3) / 5 (G7: 5000) / 0.5 (B2, its OD does not count)",
      nw["A1"].relative_to_wt == 1.0 and abs(nw["C3"].relative_to_wt - 0.1) < 1e-9 and abs(nw["G7"].relative_to_wt - 5.0) < 1e-9 and abs(nw["B2"].relative_to_wt - 0.5) < 1e-9)
check("OVER and empty cells are handled as before", nw["D4"].gfp_over_flags == [True] and nw["D4"].relative_to_wt is None and nw["E5"].relative_to_wt is None)
check("the analysis sheet and the information sheets after the fluorescence are not read: the same without the analysis sheet",
      parse_varioskan_xlsx(workbook(OD, GFP, order=("rfu",), analysis=False), wt_control_wells={"A1"}).wells["C3"].relative_to_wt == nw["C3"].relative_to_wt)
check("with absorbance the OD is still used (the previous run: B2 is 1.0, not 0.5)", abs(w["B2"].relative_to_wt - 1.0) < 1e-9)

# ---------------------------------------------------------------- the column
c = sqlite3.connect(DB)
columns = {r[1]: r for r in c.execute("pragma table_info(run)")}
check("run.plate_reader is a NOT NULL column that defaults to 'Spark'", "plate_reader" in columns and columns["plate_reader"][3] == 1 and "Spark" in str(columns["plate_reader"][4]), columns.get("plate_reader"))
check("every run that exists has the Spark as its reader (the migration's default)", c.execute("select count(*) from run where plate_reader != 'Spark'").fetchone()[0] == 0)
try:
    c.execute("update run set plate_reader = 'Biotek' where id = (select min(id) from run)")
    check("the database refuses another plate reader", False)
except sqlite3.IntegrityError:
    check("the database refuses another plate reader", True)
c.rollback()
check("the database accepts VarioSkan", c.execute("update run set plate_reader = 'VarioSkan' where id = (select min(id) from run)").rowcount == 1)
c.rollback()
c.close()
check_schema_matches_models()

# ---------------------------------------------------------------- upload form and API
from fake_exports import spark_bytes  # noqa: E402

SPARK_BYTES = spark_bytes(DB, 14)  # the export of the Kan plate 2 no-ncAA run, rebuilt from the stored run (before the runs are deleted)
con = sqlite3.connect(DB)
con.execute("pragma foreign_keys=on")
con.execute("delete from run")
con.commit()
plates = dict((n, i) for i, n in con.execute("select id, name from plate"))
substrate_id = con.execute("select id from substrate order by id limit 1").fetchone()[0]
con.close()

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)
form_data = client.get("/api/ui/runs/upload-form").json()
check("the upload form offers the plate readers, Spark the default and VarioSkan the other choice", form_data["plate_reader_options"] == ["Spark", "VarioSkan"] and form_data["default_plate_reader"] == "Spark")

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
vario = workbook(OD, GFP).getvalue()
spark = SPARK_BYTES  # a Spark export of the Kan plate 2 no-ncAA run, made before the runs were deleted above
SPARK_NAME = "DS aaRS screen_20260923_161825.xlsx"


def last_run():
    c = sqlite3.connect(DB)
    row = c.execute("select id, plate_reader, path_length_cm_used, wt_gfp_per_od600_1cm, planned_repeated_reads_n, shaking_between_reads_s from run order by id desc limit 1").fetchone()
    n = c.execute("select count(*) from run").fetchone()[0]
    c.close()
    return row, n


def upload(api, data, name, plate="Kan plate 2", **fields):
    form = {"plate_id": str(plates[plate]), "condition_label": "no ncAA", "run_date": "2026-10-23", **fields}
    return client.post("/api/runs" if api else "/api/ui/runs/upload", data=form, files={"file": (name, data, XLSX)})


r = upload(False, spark, SPARK_NAME)
row, n0 = last_run()
check("form without a plate reader field: Spark, with its path length", r.status_code == 200 and row[1] == "Spark" and 0.25 < row[2] < 1.0, (r.status_code, row))
r = upload(False, vario, "20250604_LysN3_Amp1_neg_24h.xlsx", plate_reader="VarioSkan")
row, n1 = last_run()
check("form: a VarioSkan file is stored as VarioSkan, with no path length, one read per well, no shaking, the raw GFP/OD of the WT",
      r.status_code == 200 and r.json()["run"]["id"] and row[1] == "VarioSkan" and row[2] is None and abs(row[3] - 2000) < 1e-9 and row[4] == 1 and row[5] is None and n1 == n0 + 1, (r.status_code, row, r.text[:300]))
check("the result says there is no path length and names the reader", r.json()["run"]["path_length_cm_used"] is None and r.json()["run"]["plate_reader"] == "VarioSkan" and r.json()["path_by_row"] is None, r.text[:400])
vario_id = row[0]
c = sqlite3.connect(DB)
measured = c.execute("select count(*), count(od600_1cm), count(gfp_per_od600_1cm), count(relative_to_wt), count(a977_before) from well_measurement where run_id = ?", (vario_id,)).fetchone()
check("stored measurements: GFP/OD600 and relative to WT where there are values, never OD600/1 cm or water absorbances",
      measured[0] > 0 and measured[1] == 0 and measured[2] > 0 and measured[3] > 0 and measured[4] == 0, measured)
c.close()
detail = client.get(f"/api/runs/{vario_id}").json()
a1 = next(m for m in detail["measurements"] if m["well"] == "A1")
check("API run detail: plate_reader, the reads of a well are one value each, relative_to_wt 1 for the WT",
      detail["plate_reader"] == "VarioSkan" and detail["path_length_cm_used"] is None and a1["relative_to_wt"] == 1.0
      and {r_["read_kind"]: r_["values"] for r_ in a1["reads"]} == {"gfp": [1000.0], "od600": [0.5]} and a1["od600_1cm"] is None)
run_page = client.get(f"/api/ui/runs/{vario_id}").json()
check("the run page data has the reader, no path length (the page says raw OD600 and not measured) and the OD", run_page["run"]["plate_reader"] == "VarioSkan" and run_page["run"]["path_length_cm_used"] is None and run_page["run"]["od_normalized"] is True)
listed = client.get("/api/runs").json()
check("the run list has the plate reader of every run", {r_["plate_reader"] for r_ in listed} == {"Spark", "VarioSkan"})

r = upload(True, vario, "vario.xlsx", plate_reader="VarioSkan", culture_volume_ul="100", diluent_volume_ul="100")
check("API: VarioSkan upload is accepted, plate_reader in the answer, path fields empty",
      r.status_code == 201 and r.json()["run"]["plate_reader"] == "VarioSkan" and r.json()["path_before_cm"] is None and r.json()["path_used_by_row_cm"] == {}, (r.status_code, r.text[:300]))
r = upload(True, spark, SPARK_NAME)
check("API without plate_reader: Spark, path length reported", r.status_code == 201 and r.json()["run"]["plate_reader"] == "Spark" and r.json()["path_before_cm"] > 0, (r.status_code, r.text[:300]))
_, n_before = last_run()
r = upload(True, vario, "vario.xlsx", plate_reader="Biotek")
check("API: another plate reader is refused (422) and nothing is stored", r.status_code == 422 and "plate_reader must be one of" in r.text and last_run()[1] == n_before, (r.status_code, r.text[:200]))
r = upload(False, vario, "vario.xlsx", plate_reader="Biotek")
check("form: another plate reader is refused with a message", "plate_reader must be one of" in r.text and last_run()[1] == n_before, r.text[:200])
r = upload(True, spark, SPARK_NAME, plate_reader="VarioSkan")
check("a Spark file uploaded as VarioSkan is refused (422), nothing stored", r.status_code == 422 and last_run()[1] == n_before, (r.status_code, r.text[:300]))
r = upload(True, vario, "vario.xlsx", plate_reader="Spark")
check("a VarioSkan file uploaded as Spark is refused (422), nothing stored", r.status_code == 422 and last_run()[1] == n_before, (r.status_code, r.text[:300]))

# a VarioSkan run needs no path-control wells (a Spark run does)
c = sqlite3.connect(DB)
path_control_ids = [i for (i,) in c.execute("select id from plate_well where role = 'path_control' and plate_id = ?", (plates["Kan plate 2"],))]
c.execute("update plate_well set role = 'unmeasured' where id in (%s)" % ",".join(map(str, path_control_ids)))
c.commit()
c.close()
n_before = last_run()[1]
r = upload(True, vario, "vario.xlsx", plate_reader="VarioSkan")
check("a plate without path-control wells takes a VarioSkan run", r.status_code == 201 and last_run()[1] == n_before + 1, (r.status_code, r.text[:300]))
r = upload(True, spark, SPARK_NAME)
check("and still refuses a Spark run (no path-control wells)", r.status_code == 422 and "no path-control wells" in r.text, (r.status_code, r.text[:300]))

# a run is normalized against a no-ncAA run of the same plate reader (the readers are not comparable)
# (the path-control wells go back first: the Spark run needs them)
from core.db import SessionLocal  # noqa: E402
from core.models import Run  # noqa: E402
from core.run_ingest import find_baseline_run  # noqa: E402

c = sqlite3.connect(DB)
c.execute("pragma foreign_keys=on")  # the measurements and reads go with their runs
c.execute("delete from run")
c.commit()
c.close()
r = upload(True, vario, "vario.xlsx", plate_reader="VarioSkan", run_date="2026-10-01")  # no ncAA
vario_control_id = r.json()["run"]["id"]
check("a VarioSkan no-ncAA run is stored without a substrate (and without a baseline)", r.status_code == 201 and r.json()["run"]["substrate_id"] is None and r.json()["run"]["baseline_run_id"] is None, r.text[:200])
c = sqlite3.connect(DB)
c.execute("update plate_well set role = 'path_control' where id in (%s)" % ",".join(map(str, path_control_ids)))
c.commit()
c.close()
ncaa = dict(run_date="2026-10-02", substrate_id=str(substrate_id), ncaa_concentration_mm="2", plate_reader="Spark")
r = upload(True, spark, SPARK_NAME, **ncaa)
check("a Spark ncAA run is refused when the plate only has a VarioSkan no-ncAA run", r.status_code == 422 and "no no-ncAA run" in r.text and "Spark" in r.text, (r.status_code, r.text[:300]))
r = upload(True, spark, SPARK_NAME, baseline_run_id=str(vario_control_id), **ncaa)
check("... also when that run is chosen explicitly", r.status_code == 422 and "VarioSkan" in r.text and "not comparable" in r.text, (r.status_code, r.text[:300]))
r = upload(True, spark, SPARK_NAME, run_date="2026-10-01")  # no ncAA, Spark
baseline_id = r.json()["run"]["id"]
r = upload(True, spark, SPARK_NAME, **ncaa)
check("a Spark ncAA run is stored once there is a Spark no-ncAA run", r.status_code == 201, (r.status_code, r.text[:300]))
spark_run_id = r.json()["run"]["id"]
with SessionLocal() as s:
    base = find_baseline_run(s, s.get(Run, spark_run_id))
    check("a Spark ncAA run takes the Spark no-ncAA run as its baseline", base is not None and base.id == baseline_id and base.plate_reader == "Spark")
c = sqlite3.connect(DB)
n_fold = c.execute("select count(relative_to_no_ncaa) from well_measurement where run_id = ?", (spark_run_id,)).fetchone()[0]
c.close()
check("and gets fold changes over it", n_fold > 0, n_fold)

# ---------------------------------------------------------------- a run without absorbance: the note, the pages
from core.plate_reader import NOT_OD_NORMALIZED_NOTE  # noqa: E402

c = sqlite3.connect(DB)
c.execute("pragma foreign_keys=on")
c.execute("delete from run")
c.commit()
c.close()
fluo_only = workbook(OD, GFP, order=("rfu",)).getvalue()
r = upload(False, fluo_only, "fluorescence_only.xlsx", plate_reader="VarioSkan")
c = sqlite3.connect(DB)
rid, notes, wt = c.execute("select id, notes, wt_gfp_per_od600_1cm from run order by id desc limit 1").fetchone()
counts = c.execute("select count(*), count(od600_mean), count(od600_1cm), count(gfp_per_od600_1cm), count(relative_to_wt) from well_measurement where run_id = ?", (rid,)).fetchone()
od_reads = c.execute("select count(*) from well_read r join well_measurement m on m.id = r.well_measurement_id where m.run_id = ? and r.read_kind = 'od600'", (rid,)).fetchone()[0]
c.close()
check("form: a run without absorbance is stored, its notes say it was not OD normalized", r.status_code == 200 and r.json()["run"]["id"] == rid and notes == NOT_OD_NORMALIZED_NOTE and "Not OD normalized" in notes, (r.status_code, notes, r.text[:300]))
check("its wells have no OD600 (no OD reads stored), plain fluorescence and activity relative to the WT, the WT value is the plain fluorescence",
      counts[0] > 0 and counts[1] == 0 and counts[2] == 0 and counts[3] > 0 and counts[4] > 0 and od_reads == 0 and abs(wt - 1000.0) < 1e-9, (counts, od_reads, wt))
check("the upload result carries the note and says the run is not OD normalized (the page shows the plain-fluorescence label)", r.json()["run"]["notes"] == NOT_OD_NORMALIZED_NOTE and r.json()["run"]["od_normalized"] is False, r.text[:500])
page_data = client.get(f"/api/ui/runs/{rid}").json()
svg = page_data["plate_map_svg"]
detail = client.get(f"/api/runs/{rid}").json()
check("the run page data has the note and the flag for the plain-fluorescence labels", page_data["run"]["notes"] == NOT_OD_NORMALIZED_NOTE and page_data["run"]["od_normalized"] is False)
check("the plate map tooltip and footer say the plain fluorescence", "GFP (plain RFU, not OD normalized)" in svg and "not OD normalized (plain fluorescence)" in svg and "GFP/OD600 (raw OD600)" not in svg)
check("API: notes in the run, no OD600 in the measurements", detail["notes"] == NOT_OD_NORMALIZED_NOTE and all(m["od600_mean"] is None for m in detail["measurements"]), detail["notes"])
r = upload(True, vario, "vario.xlsx", plate_reader="VarioSkan", run_date="2026-10-03")
c = sqlite3.connect(DB)
check("a VarioSkan run with absorbance has no note", r.status_code == 201 and c.execute("select notes from run where id = ?", (r.json()["run"]["id"],)).fetchone()[0] is None)
c.close()
page_data = client.get(f"/api/ui/runs/{r.json()['run']['id']}").json()
check("and keeps the raw-OD600 labels (the OD flag, the raw label in the plate map)", page_data["run"]["od_normalized"] is True and "GFP/OD600 (raw OD600)" in page_data["plate_map_svg"] and "plain RFU" not in page_data["plate_map_svg"])
r = upload(True, fluo_only, "fluorescence_only.xlsx", plate_reader="Spark", run_date="2026-10-04")
check("a fluorescence-only file uploaded as Spark is refused (422)", r.status_code == 422, (r.status_code, r.text[:200]))

finish()
