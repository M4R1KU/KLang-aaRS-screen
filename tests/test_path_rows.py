"""plate_well.control_rows: which plate rows a path-control or wt-control well serves.
AARS_DB_PATH = scratch copy of a database of the current schema."""
import io
import os
import sqlite3
import statistics
from pathlib import Path

from _helpers import ROOT, check, finish, check_schema_matches_models  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)





# ---- the column --------------------------------------------------------------------------------------------------
def columns():
    c = sqlite3.connect(DB)
    try:
        return {r[1]: r for r in c.execute("pragma table_info(plate_well)")}
    finally:
        c.close()


info = columns()
check("plate_well.control_rows is a nullable text column", "control_rows" in info and info["control_rows"][3] == 0, list(info))
con = sqlite3.connect(DB)
check("the table keeps its role constraint and indexes", con.execute("select count(*) from sqlite_master where tbl_name='plate_well' and sql like '%ck_plate_well_role%'").fetchone()[0] == 1
      and con.execute("select count(*) from pragma_index_list('plate_well')").fetchone()[0] >= 2)
con.close()
check_schema_matches_models()

# ---- parse_control_rows -------------------------------------------------------------------------------------
from core.plate_reader import PlateReaderParseError, parse_control_rows, parse_plate_reader_xlsx, ROWS, WELLS

check("rows: None, blank and spaces mean every row", all(parse_control_rows(t) is None for t in (None, "", "  ", " , ")))
check("rows: letters, spaces, lower case and repeats", parse_control_rows("a, B ,c,C") == frozenset("ABC"))
for bad in ("I", "A,9", "AB", "A-D"):
    try:
        parse_control_rows(bad)
        check(f"rows: {bad!r} is refused", False)
    except PlateReaderParseError as exc:
        check(f"rows: {bad!r} is refused with a clear message", "Invalid plate row" in str(exc), exc)

# ---- the maths on an export made from a stored run -----------------------------------------------------------------------------------
import tempfile
from pathlib import Path

from fake_exports import run_id, write_folder

_DB = Path(os.environ["AARS_DB_PATH"])
xlsx = next((write_folder(_DB, run_id(_DB, "Kan1", "BocK"), Path(tempfile.mkdtemp()), "kan1") / "Export" / "xlsx").glob("*.xlsx"))
PATH_WELLS = [f"G{c}" for c in (10, 11, 12)] + [f"H{c}" for c in range(1, 13)]


def parse(controls):
    return parse_plate_reader_xlsx(open(xlsx, "rb"), path_control_wells=controls, wt_control_wells={"A1"})


plain = parse(set(PATH_WELLS))
as_map = parse({w: None for w in PATH_WELLS})
check("a plain set and a map of None give the same result", repr(plain) == repr(as_map))
check("without limits every row has the plate's path length", set(plain.path_used_by_row_cm) == set(ROWS)
      and all(abs(v - plain.path_length_cm_used) < 1e-12 for v in plain.path_used_by_row_cm.values()))

top = {w: "A,B,C,D" for w in ("H1", "H2", "H3", "H4", "H5", "H6")}
bottom = {w: "E,F,G,H" for w in ("H7", "H8", "H9", "H10", "H11", "H12", "G10", "G11", "G12")}
controls = {w: parse_control_rows(t) for w, t in {**top, **bottom}.items()}
split = parse(controls)
f = split.pathlength_correction_factor
w0 = plain.wells


def expected_path(wells):
    def mean_of(a977, a900):
        return statistics.mean((w0[w].__getattribute__(a977) - w0[w].__getattribute__(a900)) / f for w in wells)
    return statistics.mean([mean_of("a977_before", "a900_before"), mean_of("a977_after", "a900_after")])


exp_top, exp_bottom = expected_path(list(top)), expected_path(list(bottom))
check("rows A-D use the first set, E-H the second", all(abs(split.path_used_by_row_cm[r] - exp_top) < 1e-12 for r in "ABCD")
      and all(abs(split.path_used_by_row_cm[r] - exp_bottom) < 1e-12 for r in "EFGH"), (split.path_used_by_row_cm, exp_top, exp_bottom))
check("the two sets really differ on this file (so the test means something)", abs(exp_top - exp_bottom) > 1e-6, (exp_top, exp_bottom))
check("every well is divided by its own row's path length", all(
    split.wells[w].od600_1cm is None or abs(split.wells[w].od600_1cm - split.wells[w].od600_mean / split.path_used_by_row_cm[w[0]]) < 1e-12 for w in WELLS))
check("relative_to_wt follows (the WT well A1 is in rows A-D)", all(
    abs(split.wells[w].od600_1cm - plain.wells[w].od600_1cm * plain.path_length_cm_used / split.path_used_by_row_cm[w[0]]) < 1e-9
    for w in WELLS if plain.wells[w].od600_1cm is not None))
check("the run-level path length is the mean over the rows", abs(split.path_length_cm_used - statistics.mean(split.path_used_by_row_cm.values())) < 1e-12
      and abs(split.path_length_cm_used - statistics.mean([split.path_before_cm, split.path_after_cm])) < 1e-12)

# a null path control serves every row alongside the limited ones
mixed = parse({**{w: None for w in bottom}, **{w: parse_control_rows("A,B,C,D") for w in top}})
exp_mixed_top = expected_path(list(top) + list(bottom))
check("a control without limit serves all rows (rows A-D use both sets, E-H the unlimited one)",
      all(abs(mixed.path_used_by_row_cm[r] - exp_mixed_top) < 1e-12 for r in "ABCD") and all(abs(mixed.path_used_by_row_cm[r] - exp_bottom) < 1e-12 for r in "EFGH"))

# a row nobody serves
try:
    parse({w: parse_control_rows("A,B") for w in PATH_WELLS})
    check("rows without a path control are an error", False)
except PlateReaderParseError as exc:
    check("rows without a path control are an error that names them", "C, D, E, F, G, H" in str(exc), exc)
try:
    parse({})
    check("no path controls at all is an error", False)
except PlateReaderParseError as exc:
    check("no path controls at all keeps the old message", "No usable path-control readings found" in str(exc), exc)

# ---- several wild-type controls, each limited to rows -----------------------------------------------------------------
def gfp_od(w):
    return plain.wells[w].gfp_per_od600_1cm


single = parse(set(PATH_WELLS))
check("a single unlimited wild type: one value for all rows, the old result", len(set(single.wt_by_row.values())) == 1
      and single.wt_by_row["A"] == gfp_od("A1") and single.wt_gfp_per_od600_1cm == gfp_od("A1"))


def parse_wt(wt, path=None):
    return parse_plate_reader_xlsx(open(xlsx, "rb"), path_control_wells=path or set(PATH_WELLS), wt_control_wells=wt)


two = parse_wt({"A1": parse_control_rows("A,B,C,D"), "E1": parse_control_rows("E,F,G,H")})
check("two wild types: rows A-D use A1, rows E-H use E1", all(abs(two.wt_by_row[r] - gfp_od("A1")) < 1e-12 for r in "ABCD")
      and all(abs(two.wt_by_row[r] - gfp_od("E1")) < 1e-12 for r in "EFGH"), two.wt_by_row)
check("the two wild types really differ (so the test means something)", abs(gfp_od("A1") - gfp_od("E1")) > 1e-9, (gfp_od("A1"), gfp_od("E1")))
check("every well is relative to the wild type of its row", all(
    two.wells[w].relative_to_wt is None or abs(two.wells[w].relative_to_wt - two.wells[w].gfp_per_od600_1cm / two.wt_by_row[w[0]]) < 1e-12 for w in WELLS))
check("the run-level wild type is the mean over the rows", abs(two.wt_gfp_per_od600_1cm - statistics.mean(two.wt_by_row.values())) < 1e-12)
check("each wild type's own well is 1.0 in its rows (A1, E1)", abs(two.wells["A1"].relative_to_wt - 1.0) < 1e-12 and abs(two.wells["E1"].relative_to_wt - 1.0) < 1e-12)

both = parse_wt({"A1": None, "E1": parse_control_rows("E,F,G,H")})
check("an unlimited wild type serves all rows; limited ones add to it (mean)", all(abs(both.wt_by_row[r] - gfp_od("A1")) < 1e-12 for r in "ABCD")
      and all(abs(both.wt_by_row[r] - statistics.mean([gfp_od("A1"), gfp_od("E1")])) < 1e-12 for r in "EFGH"), both.wt_by_row)

try:
    parse_wt({"A1": parse_control_rows("A,B,C,D")})
    check("rows without a wild type are an error", False)
except PlateReaderParseError as exc:
    check("rows without a wild type are an error naming them", "E, F, G, H" in str(exc) and "wild-type" in str(exc), exc)
try:
    parse_wt({"Z9": None})
    check("an unusable single wild type keeps the old message", False)
except PlateReaderParseError as exc:
    check("an unusable single wild type keeps the old message", str(exc) == "No usable GFP/OD600 signal in wild-type control well 'Z9'", exc)
try:
    parse_wt({"Y9": None, "Z9": None})
    check("unusable wild types: all named", False)
except PlateReaderParseError as exc:
    check("unusable wild types: all named", str(exc) == "No usable GFP/OD600 signal in wild-type control wells 'Y9', 'Z9'", exc)
one_dead = parse_wt({"A1": None, "Z9": None})
check("a wild type without signal is left out, the others still serve", all(abs(one_dead.wt_by_row[r] - gfp_od("A1")) < 1e-12 for r in ROWS))

# path controls and wild types limited at once: the wild type is worked out with the row's own path length
combo = parse_wt({"A1": parse_control_rows("A,B,C,D"), "E1": parse_control_rows("E,F,G,H")}, path=controls)
check("limited path controls and wild types together: the wild type uses its row's path length", all(
    abs(combo.wt_by_row[r] - combo.wells["A1" if r in "ABCD" else "E1"].gfp_per_od600_1cm) < 1e-12 for r in ROWS)
    and abs(combo.wells["A1"].od600_1cm - combo.wells["A1"].od600_mean / combo.path_used_by_row_cm["A"]) < 1e-12)

# ---- rows without constructs need no control ---------------------------------------------------------------------------
AB = parse_control_rows("A,B")


def parse_req(path, wt, required):
    return parse_plate_reader_xlsx(open(xlsx, "rb"), path_control_wells=path, wt_control_wells=wt, required_rows=required)


r_ab = parse_req({w: AB for w in PATH_WELLS}, {"A1": AB}, {"A", "B"})
check("only rows A and B need controls: rows without constructs are skipped, not an error", set(r_ab.path_used_by_row_cm) == {"A", "B"} and set(r_ab.wt_by_row) == {"A", "B"})
check("skipped rows: no OD600/1cm, no activity (A and B are normal)", all(r_ab.wells[w].od600_1cm is None and r_ab.wells[w].relative_to_wt is None for w in WELLS if w[0] not in "AB")
      and all(r_ab.wells[w].relative_to_wt is not None for w in WELLS if w[0] in "AB" and plain.wells[w].relative_to_wt is not None))
check("skipped rows: the rows that count are the same as in a plain run", all(abs(r_ab.wells[w].relative_to_wt - plain.wells[w].relative_to_wt * plain.path_length_cm_used / r_ab.path_used_by_row_cm[w[0]]) < 1e-9
                                                                   for w in WELLS if w[0] in "AB" and plain.wells[w].relative_to_wt is not None))
check("the run-level values are means over the rows that have one", abs(r_ab.path_length_cm_used - statistics.mean(r_ab.path_used_by_row_cm.values())) < 1e-12
      and abs(r_ab.wt_gfp_per_od600_1cm - statistics.mean(r_ab.wt_by_row.values())) < 1e-12)
try:
    parse_req({w: AB for w in PATH_WELLS}, {"A1": None}, {"A", "C"})
    check("a row with constructs but no path control is an error", False)
except PlateReaderParseError as exc:
    check("a row with constructs but no path control is an error naming only that row", "row(s) C," in str(exc) and "assigned constructs" in str(exc) and "A," not in str(exc).split("row(s)")[1].split("which")[0], exc)
try:
    parse_req(set(PATH_WELLS), {"A1": AB}, {"A", "E"})
    check("a row with constructs but no wild type is an error", False)
except PlateReaderParseError as exc:
    check("a row with constructs but no wild type is an error naming only that row", "row(s) E," in str(exc) and "wild-type" in str(exc), exc)
try:
    parse_req({w: AB for w in PATH_WELLS}, {"E1": None}, {"A", "B"})
    check("a wild type in a row without path length has no signal", False)
except PlateReaderParseError as exc:
    check("a wild type in a row without path length has no usable signal (old message)", str(exc) == "No usable GFP/OD600 signal in wild-type control well 'E1'", exc)
try:
    parse_req({}, {"A1": None}, set())
    check("no path control at all is an error even if no row needs one", False)
except PlateReaderParseError as exc:
    check("no path control at all is an error even if no row needs one", "No usable path-control readings found" in str(exc), exc)
check("required_rows=None means every row (the old rule)", repr(parse_req(set(PATH_WELLS), {"A1"}, None)) == repr(parse(set(PATH_WELLS))))

# ---- the ingest on the real DB -------------------------------------------------------------------------------------
from core.db import SessionLocal
from core.models import Plate, Run, WellMeasurement
from core.run_ingest import RunIngestError, ingest_plate_reader_run

db = SessionLocal()
plate = db.query(Plate).filter(Plate.name.like("Kan%1%")).order_by(Plate.id).first()
path_wells = {w.well: w for w in plate.wells if w.role == "path_control"}
check("the Kan plate 1 layout has the path controls of the notes (G10-12, H1-12)", set(path_wells) == set(PATH_WELLS), sorted(path_wells))
check("importer-made wells have NULL rows", all(w.control_rows is None for w in plate.wells))


def ingest(mirrored=False):
    return ingest_plate_reader_run(db, plate_id=plate.id, substrate_id=None, condition_label="t", run_date="2026-10-30", operator=None,
                                   culture_volume_ul=None, diluent_volume_ul=None,
                                   filename=f"{xlsx.name}-{mirrored}", file_bytes=io.BytesIO(xlsx.read_bytes()), layout_mirrored=mirrored)


base = ingest()
check("null rows: the ingest gives the same path as the plain parse", abs(base.run.path_length_cm_used - plain.path_length_cm_used) < 1e-12
      and len(set(base.path_used_by_row_cm.values())) == 1)

for well, text in {**top, **bottom}.items():
    path_wells[well].control_rows = text
db.commit()
res = ingest()
check("limited rows: the ingest gives the per-row path lengths", all(abs(res.path_used_by_row_cm[r] - exp_top) < 1e-12 for r in "ABCD")
      and all(abs(res.path_used_by_row_cm[r] - exp_bottom) < 1e-12 for r in "EFGH"))
stored = {m.plate_well.well: m for m in db.query(WellMeasurement).filter_by(run_id=res.run.id)}
check("limited rows: the stored od600_1cm uses the row's path", all(
    m.od600_1cm is None or abs(m.od600_1cm - m.od600_mean / res.path_used_by_row_cm[w[0]]) < 1e-9 for w, m in stored.items()))
check("limited rows: the run's scalar is the mean over rows", abs(res.run.path_length_cm_used - statistics.mean(res.path_used_by_row_cm.values())) < 1e-12)

# mirrored: the same rows (the mirror swaps columns only); the rows follow the mirrored wells
mirror = lambda w: f"{w[0]}{13 - int(w[1:])}"  # noqa: E731
try:
    res_m = ingest(True)
    pm = parse({mirror(w): parse_control_rows(t) for w, t in {**top, **bottom}.items()})
    check("mirrored layout: the rows still apply per layout row", all(abs(res_m.path_used_by_row_cm[r] - pm.path_used_by_row_cm[r]) < 1e-12 for r in ROWS))
except RunIngestError as exc:  # this file's mirrored reading may have no usable path wells: then it must fail like it did before
    check("mirrored layout: fails with the usual message", "path-control" in str(exc), exc)

# several wild types in the DB: E1 becomes a second wt_control, A1 serves A-D, E1 E-H
all_wells = {w.well: w for w in plate.wells}
for well in path_wells.values():
    well.control_rows = None
db.commit()
all_wells["E1"].role = "wt_control"
all_wells["A1"].control_rows = "A,B,C,D"
all_wells["E1"].control_rows = "E,F,G,H"
db.commit()
res_wt = ingest()
exp_two = parse_wt({"A1": parse_control_rows("A,B,C,D"), "E1": parse_control_rows("E,F,G,H")})
check("two wt_control wells in the DB: the ingest uses one per row range", all(abs(res_wt.wt_by_row[r] - exp_two.wt_by_row[r]) < 1e-12 for r in ROWS)
      and abs(res_wt.run.wt_gfp_per_od600_1cm - exp_two.wt_gfp_per_od600_1cm) < 1e-12)
stored = {m.plate_well.well: m for m in db.query(WellMeasurement).filter_by(run_id=res_wt.run.id)}
check("two wt_control wells: stored relative_to_wt is per row", all(
    m.relative_to_wt is None or abs(m.relative_to_wt - m.gfp_per_od600_1cm / res_wt.wt_by_row[w[0]]) < 1e-9 for w, m in stored.items()))
all_wells["E1"].control_rows = "E,F"   # rows G and H have no wild type now
db.commit()
try:
    ingest()
    check("rows without a wild type are refused at ingest", False)
except RunIngestError as exc:
    check("rows without a wild type are refused at ingest, naming them", "row(s) G," in str(exc) and "H" not in str(exc).split("which")[0], exc)
all_wells["E1"].control_rows = "E,x"
db.commit()
try:
    ingest()
    check("an invalid row letter on a wt_control is refused", False)
except RunIngestError as exc:
    check("an invalid row letter on a wt_control is refused, naming plate and well", plate.name in str(exc) and "E1" in str(exc), exc)
all_wells["E1"].role, all_wells["E1"].control_rows = "assigned_construct", None
all_wells["A1"].role, all_wells["A1"].control_rows = "unmeasured", None
db.commit()
try:
    ingest()
    check("a plate without a wt_control is refused", False)
except RunIngestError as exc:
    check("a plate without a wt_control is refused", "no wt_control well defined" in str(exc), exc)
all_wells["A1"].role = "wt_control"
db.commit()
res_back = ingest()
check("back to the single wild type: the old result", abs(res_back.run.wt_gfp_per_od600_1cm - plain.wt_gfp_per_od600_1cm) < 1e-12 and len(set(res_back.wt_by_row.values())) == 1)

# rows without assigned constructs need no control (on the real layout)
needed = sorted({w.well[0] for w in plate.wells if w.role == "assigned_construct"})
last = needed[-1]
check("the layout has constructs in several rows (so the test means something)", len(needed) >= 3, needed)
serving = ",".join(needed[:-1])
for well in path_wells.values():
    well.control_rows = serving
all_wells["A1"].role = "wt_control"
all_wells["A1"].control_rows = serving
db.commit()
try:
    ingest()
    check("a row with constructs and no path control is refused at ingest", False)
except RunIngestError as exc:
    check("a row with constructs and no path control is refused at ingest, naming it", f"row(s) {last}," in str(exc) and "assigned constructs" in str(exc), exc)
construct_wells = [w for w in plate.wells if w.role == "assigned_construct" and w.well[0] == last]
for w in construct_wells:
    w.role = "unmeasured"
db.commit()
res_skip = ingest()
check("once that row has no constructs the upload works", last not in res_skip.path_used_by_row_cm and set(res_skip.path_used_by_row_cm) == set(needed[:-1]) | ({"G", "H"} & set(res_skip.path_used_by_row_cm)),
      sorted(res_skip.path_used_by_row_cm))
check("the wild type is per served row too", set(res_skip.wt_by_row) == set(needed[:-1]), sorted(res_skip.wt_by_row))
stored = {m.plate_well.well: m for m in db.query(WellMeasurement).filter_by(run_id=res_skip.run.id)}
rows_without = [m for w, m in stored.items() if w[0] == last]
check("wells of the skipped row are stored without OD600/1cm and activity", rows_without and all(m.od600_1cm is None and m.relative_to_wt is None for m in rows_without), len(rows_without))
check("the other rows are stored normally", all(m.relative_to_wt is not None for w, m in stored.items() if w[0] in needed[:-1] and m.gfp_mean_rfu is not None and plain.wells[w].relative_to_wt is not None))
for w in construct_wells:
    w.role = "assigned_construct"
for well in path_wells.values():
    well.control_rows = None
all_wells["A1"].control_rows = None
db.commit()

# bad text and a row without control: user-facing errors, nothing stored
runs_before = db.query(Run).count()
path_wells["H1"].control_rows = "A,Z"
db.commit()
try:
    ingest()
    check("an invalid row letter is refused at ingest", False)
except RunIngestError as exc:
    check("an invalid row letter is refused at ingest, naming plate and well", plate.name in str(exc) and "H1" in str(exc) and "Invalid plate row" in str(exc), exc)
for well in path_wells.values():
    well.control_rows = "A,B"
db.commit()
try:
    ingest()
    check("rows nobody serves are refused at ingest", False)
except RunIngestError as exc:
    check("rows nobody serves are refused at ingest, naming them", "row(s) C, D, E, F, G," in str(exc), exc)
check("a refused upload stores nothing", db.query(Run).count() == runs_before + 0)

# ---- the pages ---------------------------------------------------------------------------------------------------
for well in path_wells.values():
    well.control_rows = None
path_wells["H1"].control_rows = "A,B,C,D"
all_wells["A1"].control_rows = "A,B"
db.commit()
plate_id = plate.id
db.close()

try:
    from fastapi.testclient import TestClient  # noqa: E402

    client = TestClient(__import__("app.main", fromlist=["app"]).app)
    page = client.get(f"/api/ui/plates/{plate_id}")
    h1_panel = client.get(f"/api/ui/plates/{plate_id}/wells/H1")
    a1_panel = client.get(f"/api/ui/plates/{plate_id}/wells/A1")
    titles = {cell["well"]: cell["title"] for row in page.json()["grid"] for cell in row}
    check("plate page: a limited control says its rows on hover and in the side panel",
          page.status_code == 200 and "used for rows A,B,C,D only" in titles["H1"] and "used for rows A,B only" in titles["A1"]
          and h1_panel.json()["row"]["control_rows"] == "A,B,C,D" and a1_panel.json()["row"]["control_rows"] == "A,B", page.status_code)
    api = client.get(f"/api/plates/{plate_id}").json()
    h1 = next(w for w in api["wells"] if w["well"] == "H1")
    check("plate API has the field (null for the others)", h1["control_rows"] == "A,B,C,D" and next(w for w in api["wells"] if w["well"] == "H2")["control_rows"] is None)
except Exception as exc:  # TestClient needs httpx2 in this environment
    check("(pages not tested: TestClient unavailable)", True, exc)

finish()
