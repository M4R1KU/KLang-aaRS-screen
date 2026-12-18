"""relative_to_no_ncaa: recalculation, importer / ingest, recalculation on delete. Runs on the DB in AARS_DB_PATH
(a scratch copy of the test fixture; the test empties the columns first)."""

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)

import io
import shutil
import tempfile
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.routers.ui_runs import delete_run as run_delete
from core.db import engine
from core.importers.platereader_runs import import_run_folder
from core.models import Run, WellMeasurement
from core.run_ingest import BaselineError, find_baseline_run, ingest_plate_reader_run, set_run_baseline, update_plate_baselines
from fake_exports import spark_bytes, write_folder

# the run folders the importer reads are made from the stored runs (before the test deletes them): Kan1 BocK (run 3) with its no-ncAA run (run 2)
DB_FILE = Path(engine.url.database)
FAKE = Path(tempfile.mkdtemp())
BOCK = write_folder(DB_FILE, 3, FAKE, "DS_MK aaRS screen Kan1_BocK_20260917_100102")
NO_NCAA = write_folder(DB_FILE, 2, FAKE, "DS_MK aaRS screen Kan1_no_ncAA_20260917_094246")
KAN2_XLSX = spark_bytes(DB_FILE, 14)  # the Kan plate 2 no-ncAA run



def values(db, run_id):
    return {m.plate_well_id: m.relative_to_no_ncaa for m in db.scalars(select(WellMeasurement).where(WellMeasurement.run_id == run_id))}


def named(db, run_id):
    """relative_to_no_ncaa by well name (ids of plate wells differ between plates, names do not)."""
    return {m.plate_well.well: m.relative_to_no_ncaa for m in db.scalars(select(WellMeasurement).where(WellMeasurement.run_id == run_id))}


def wt(db, run_id):
    return {m.plate_well_id: m.relative_to_wt for m in db.scalars(select(WellMeasurement).where(WellMeasurement.run_id == run_id))}


def diffs(db, run_id):
    return {m.plate_well_id: m.relative_to_wt_minus_no_ncaa for m in db.scalars(select(WellMeasurement).where(WellMeasurement.run_id == run_id))}


def expected_diff(db, run_id, baseline_id):
    base, cur = wt(db, baseline_id), wt(db, run_id)
    return {k: (cur[k] - base[k] if cur[k] is not None and base.get(k) is not None else None) for k in cur}


def expected(db, run_id, baseline_id):
    base, cur = wt(db, baseline_id), wt(db, run_id)
    return {k: (cur[k] / base[k] if cur[k] is not None and base.get(k) not in (None, 0) and base[k] > 0 else None) for k in cur}


def same(a, b):
    return a.keys() == b.keys() and all((a[k] is None) == (b[k] is None) and (a[k] is None or abs(a[k] - b[k]) < 1e-12) for k in a)


def recalculate():
    """Recalculate both columns of every run, plate by plate."""
    with Session(engine) as db:
        for plate_id in sorted({r.plate_id for r in db.scalars(select(Run))}):
            update_plate_baselines(db, plate_id)
        db.commit()


import sqlite3
con = sqlite3.connect(engine.url.database)
filled = con.execute("select count(*) from well_measurement where relative_to_no_ncaa is not null").fetchone()[0]
diff_filled = con.execute("select count(*) from well_measurement where relative_to_wt_minus_no_ncaa is not null").fetchone()[0]
check("the live copy has both columns filled", filled > 0 and diff_filled > 0, f"{filled} {diff_filled}")
# the recalculation below has to produce both columns from scratch, so empty them in the copy
# the migration made the baseline of every run explicit: the most recent no-ncAA run of the same plate and medium that is not newer
rule = con.execute("""select r.id, (select b.id from run b where b.plate_id = r.plate_id and b.media = r.media and b.substrate_id is null and b.run_date <= r.run_date
                      order by b.run_date desc, b.id desc limit 1), r.baseline_run_id from run r where r.substrate_id is not null""").fetchall()
check("the migration stored the automatic baseline of every run with a substrate", len(rule) > 0 and all(found == stored for _, found, stored in rule), [x for x in rule if x[1] != x[2]][:5])
legacy_without = {rid for rid, found, stored in rule if stored is None}
check("only a run without any earlier no-ncAA run of its plate and medium has none (run 60, the PCC plate)", 60 in legacy_without and all(f is None for rid, f, _ in rule if rid in legacy_without))
check("runs without a substrate have no baseline", con.execute("select count(*) from run where substrate_id is null and baseline_run_id is not null").fetchone()[0] == 0)
con.execute("update well_measurement set relative_to_no_ncaa = null, relative_to_wt_minus_no_ncaa = null")
con.commit()
con.close()

with Session(engine) as db:
    check("columns start empty", all(v is None for r in db.scalars(select(Run)) for f in (values, diffs) for v in f(db, r.id).values()))

recalculate()
with Session(engine) as db:
    check("Kan1 BocK (3) vs no-ncAA (2)", same(values(db, 3), expected(db, 3, 2)))
    check("difference: Kan1 BocK (3) minus no-ncAA (2)", same(diffs(db, 3), expected_diff(db, 3, 2)))
    check("difference: Amp1 run 41 minus 39", same(diffs(db, 41), expected_diff(db, 41, 39)))
    check("difference: Kan2 BocK (15) minus 14", same(diffs(db, 15), expected_diff(db, 15, 14)))
    check("difference: WT well is 0, a real well is not", diffs(db, 3).get(min(diffs(db, 3))) is not None
          and any(v is not None and abs(v) > 0.05 for v in diffs(db, 3).values()))
    check("difference: baselines empty", all(v is None for rid in (2, 14, 39, 60) for v in diffs(db, rid).values()))
    check("Kan1 CpK (51) later run uses run 2", same(values(db, 51), expected(db, 51, 2)))
    check("Kan2 BocK (15) vs run 14", same(values(db, 15), expected(db, 15, 14)))
    check("Amp1 run 1 uses the same-day no-ncAA run 39 (higher id)", same(values(db, 1), expected(db, 1, 39)))
    check("Amp1 run 41 (later) uses run 39", same(values(db, 41), expected(db, 41, 39)))
    for rid in (2, 14, 39, 60):
        check(f"run {rid} (no baseline) empty", all(v is None for v in values(db, rid).values()))
    check("baseline of run 41 is 39", find_baseline_run(db, db.get(Run, 41)).id == 39)
    check("baseline of run 60 is None", find_baseline_run(db, db.get(Run, 60)) is None)
    check("baseline of no-ncAA run is None", find_baseline_run(db, db.get(Run, 39)) is None)
    check("some real values", any(v is not None and v > 1.5 for v in values(db, 3).values()))
    before = {r.id: values(db, r.id) for r in db.scalars(select(Run))}

recalculate()
with Session(engine) as db:
    check("a second recalculation changes nothing", all(same(values(db, rid), v) for rid, v in before.items()))

# the baseline of Kan plate 1 (run 2) is the chosen baseline of its runs: it cannot be deleted from under them
with Session(engine) as db:
    ref3 = {(m.plate_well.well): m.relative_to_no_ncaa for m in db.scalars(select(WellMeasurement).where(WellMeasurement.run_id == 3))}
    ref4 = {(m.plate_well.well): m.relative_to_no_ncaa for m in db.scalars(select(WellMeasurement).where(WellMeasurement.run_id == 4))}
    ref51 = {(m.plate_well.well): m.relative_to_no_ncaa for m in db.scalars(select(WellMeasurement).where(WellMeasurement.run_id == 51))}
    dependents = list(db.scalars(select(Run.id).where(Run.baseline_run_id == 2)))
    check("test setup: runs 3, 4 and 51 are normalized against run 2", {3, 4, 51} <= set(dependents), dependents)
    try:
        run_delete(2, db)
        check("deleting the baseline of other runs is refused", False)
    except HTTPException as exc:
        check("deleting the baseline of other runs is refused", exc.status_code == 409 and "3" in exc.detail, exc.detail)
    db.rollback()
    check("... and nothing changed", db.get(Run, 2) is not None and same(named(db, 3), ref3))
    # take the runs off it (as if they were never normalized), then it can go; a run without a baseline has no fold change
    db.execute(text("update run set baseline_run_id = null where baseline_run_id = 2"))
    db.commit()
    run_delete(2, db)
    update_plate_baselines(db, db.get(Run, 3).plate_id)
    db.commit()
    check("a run without a baseline has no values (run 3, run 51)", all(v is None for v in values(db, 3).values()) and all(v is None for v in diffs(db, 3).values())
          and all(v is None for v in values(db, 51).values()) and find_baseline_run(db, db.get(Run, 3)) is None)
    check("... but not Kan plate 2", same(values(db, 15), before[15]))
    run_delete(3, db)  # BocK, so that the importer does not skip it

# importer: a ncAA folder brings the no-ncAA folder next to it (imported first when it is not stored yet) and stores it as its baseline
with Session(engine) as db:
    r = import_run_folder(db, BOCK, dry_run=True)
    check("dry run names the no-ncAA folder", r.status == "imported" and NO_NCAA.name in r.detail, r.detail)
    check("... and stores nothing", db.scalar(select(Run).where(Run.condition_label == "BocK", Run.run_date == "2026-09-17")) is None)
    r = import_run_folder(db, BOCK)
    check("BocK imported", r.status == "imported" and NO_NCAA.name in r.detail, r.detail)
    boc = db.scalar(select(Run).where(Run.plate_id == db.get(Run, 4).plate_id, Run.condition_label == "BocK", Run.run_date == "2026-09-17"))
    base = db.scalar(select(Run).where(Run.plate_id == boc.plate_id, Run.substrate_id.is_(None), Run.run_date == "2026-09-17"))
    base_id = base.id
    check("the no-ncAA folder was imported with it", base is not None and base.run_date == "2026-09-17" and base.source_filename == next((NO_NCAA / "Export" / "xlsx").glob("*.xlsx")).name)
    check("the importer chose that run as the baseline", boc.baseline_run_id == base.id and find_baseline_run(db, boc).id == base.id)
    new3 = {m.plate_well.well: m.relative_to_no_ncaa for m in db.scalars(select(WellMeasurement).where(WellMeasurement.run_id == boc.id))}
    check("the new run is filled", same(new3, ref3) and any(v is not None for v in new3.values()))
    # the runs that were taken off the deleted baseline are given the new one on the run page
    for rid in dependents:
        if rid != 3:
            set_run_baseline(db, db.get(Run, rid), base_id)
    db.commit()
    check("... and the other Kan1 runs (AcK, run 4; CpK, run 51) are normalized against it once chosen", same({m.plate_well.well: m.relative_to_no_ncaa for m in db.scalars(select(WellMeasurement).where(WellMeasurement.run_id == 4))}, ref4)
          and same(named(db, 51), ref51))
    check("the baseline itself stays empty", all(v is None for v in values(db, base.id).values()))
    # the chosen run cannot be deleted from under the run
    try:
        run_delete(base.id, db)
        check("deleting a run that another run was normalized against is refused", False)
    except HTTPException as exc:
        check("deleting a run that another run was normalized against is refused", exc.status_code == 409 and str(boc.id) in exc.detail, exc.detail)
    check("... and nothing was deleted", db.get(Run, base.id) is not None and db.get(Run, boc.id).baseline_run_id == base.id)
    # a ncAA run imported while its baseline is stored is filled at once
    run_delete(boc.id, db)
    r = import_run_folder(db, BOCK)
    again = db.scalar(select(Run).where(Run.plate_id == boc.plate_id, Run.condition_label == "BocK", Run.run_date == "2026-09-17"))
    check("ncAA run imported after its baseline is filled at once and uses the stored run",
          again.baseline_run_id == base.id and same({m.plate_well.well: m.relative_to_no_ncaa for m in db.scalars(select(WellMeasurement).where(WellMeasurement.run_id == again.id))}, ref3), r.detail)
    check("deleting a ncAA run leaves the others", same({m.plate_well.well: m.relative_to_no_ncaa for m in db.scalars(select(WellMeasurement).where(WellMeasurement.run_id == 4))}, ref4))

    # no no-ncAA folder next to the ncAA folder: the import fails with a message and stores nothing
    run_delete(again.id, db)
    alone = Path(tempfile.mkdtemp()) / BOCK.name
    shutil.copytree(BOCK, alone)
    r = import_run_folder(db, alone)
    check("a ncAA folder without a no_ncAA folder fails with a message", r.status == "failed" and "no no_ncAA folder" in r.detail and "Kan plate 1" in r.detail, r.detail)
    check("... and stores nothing", db.scalar(select(Run).where(Run.plate_id == boc.plate_id, Run.condition_label == "BocK", Run.run_date == "2026-09-17")) is None)
    # a no_ncAA folder of another medium or a later date does not count
    other_medium = alone.parent / NO_NCAA.name.replace("_20260917_", "_2xYT_20260917_")
    shutil.copytree(NO_NCAA, other_medium)
    later = alone.parent / NO_NCAA.name.replace("_20260917_094246", "_20260918_094246")
    shutil.copytree(NO_NCAA, later)
    r = import_run_folder(db, alone)
    check("a no_ncAA folder of another medium or of a later date does not count", r.status == "failed" and "no no_ncAA folder" in r.detail, r.detail)
    # the no-ncAA run is in the database but another reader measured it
    base.plate_reader = "VarioSkan"
    db.commit()
    r = import_run_folder(db, BOCK)
    check("a no-ncAA run of the other plate reader fails with a message", r.status == "failed" and "VarioSkan" in r.detail and "Spark" in r.detail, r.detail)
    check("... and stores nothing", db.scalar(select(Run).where(Run.plate_id == boc.plate_id, Run.condition_label == "BocK", Run.run_date == "2026-09-17")) is None)
    base.plate_reader = "Spark"
    db.commit()

# explicit choice: another no-ncAA run of Kan plate 2, with doubled activity so that the numbers differ
with Session(engine) as db:
    plate2 = db.get(Run, 15).plate_id
    check("test setup: run 14 is the Kan2 no-ncAA run and 15 a ncAA run on the same plate", db.get(Run, 14).substrate_id is None and db.get(Run, 15).substrate_id is not None and db.get(Run, 14).plate_id == plate2)
    second = ingest_plate_reader_run(
        db, plate_id=plate2, substrate_id=None, condition_label="no ncAA", run_date="2026-01-01", operator=None, culture_volume_ul=100, diluent_volume_ul=100,
        filename="second_control.xlsx", file_bytes=io.BytesIO(KAN2_XLSX),
    ).run
    db.execute(text("update well_measurement set relative_to_wt = relative_to_wt * 2 where run_id = :r"), {"r": second.id})
    db.commit()
    second_id = second.id
    check("a no-ncAA run dated before run 15 is not its automatic baseline (run 14 is the later one)", find_baseline_run(db, db.get(Run, 15)).id == 14)
    check("run 15 is normalized against run 14 (stored by the migration)", db.get(Run, 15).baseline_run_id == 14)

    errors = {}
    for label, target in {
        "unknown": 999999,
        "a ncAA run": 51,
        "itself": 15,
        "another plate": base_id,
    }.items():
        try:
            set_run_baseline(db, db.get(Run, 15), target)
            errors[label] = None
        except BaselineError as exc:
            errors[label] = str(exc)
        db.rollback()
    check("unknown run refused", errors["unknown"] and "not found" in errors["unknown"], errors)
    check("a run with a substrate refused", errors["a ncAA run"] is not None and "not a no-ncAA run" in errors["a ncAA run"], errors)
    check("itself refused", errors["itself"] is not None and "itself" in errors["itself"], errors)
    check("another plate refused", errors["another plate"] and "same plate" in errors["another plate"], errors)
    db.get(Run, second_id).plate_reader = "VarioSkan"
    try:
        set_run_baseline(db, db.get(Run, 15), second_id)
        refused = None
    except BaselineError as exc:
        refused = str(exc)
    db.rollback()
    check("another plate reader refused", refused and "VarioSkan" in refused and "Spark" in refused, refused)
    try:
        set_run_baseline(db, db.get(Run, 14), second_id)
        refused = None
    except BaselineError as exc:
        refused = str(exc)
    db.rollback()
    check("a no-ncAA run cannot be given a baseline", refused is not None and "itself a baseline" in refused, refused)
    check("nothing changed after the refusals", db.get(Run, 15).baseline_run_id == 14 and same(values(db, 15), before[15]))

    n = set_run_baseline(db, db.get(Run, 15), second_id)
    db.commit()
    check("choosing the other no-ncAA run recalculates the values", n > 0 and same(values(db, 15), expected(db, 15, second_id)) and same(diffs(db, 15), expected_diff(db, 15, second_id)))
    check("... the fold change is half of the one against run 14 (the other run has twice the activity)",
          all(abs(values(db, 15)[k] * 2 - v) < 1e-9 for k, v in before[15].items() if v is not None and values(db, 15)[k] is not None))
    check("find_baseline_run follows the choice", find_baseline_run(db, db.get(Run, 15)).id == second_id)
    update_plate_baselines(db, plate2)
    db.commit()
    check("a recalculation of the plate keeps the choice", db.get(Run, 15).baseline_run_id == second_id and same(values(db, 15), expected(db, 15, second_id)))
    check("the other ncAA runs of the plate are not affected", all(same(values(db, r.id), expected(db, r.id, find_baseline_run(db, r).id)) for r in db.scalars(select(Run).where(Run.plate_id == plate2, Run.substrate_id.is_not(None), Run.id != 15))))
    try:
        run_delete(second_id, db)
        check("the chosen no-ncAA run cannot be deleted", False)
    except HTTPException as exc:
        check("the chosen no-ncAA run cannot be deleted", exc.status_code == 409 and "15" in exc.detail, exc.detail)
    try:
        set_run_baseline(db, db.get(Run, 15), None)
        refused = None
    except BaselineError as exc:
        refused = str(exc)
    db.rollback()
    check("a run with a substrate cannot be left without a baseline", refused is not None and "choose one" in refused and db.get(Run, 15).baseline_run_id == second_id, refused)
    set_run_baseline(db, db.get(Run, 15), 14)
    db.commit()
    check("back to run 14: the old values", db.get(Run, 15).baseline_run_id == 14 and same(values(db, 15), before[15]))

# the ingest function: the choice is checked and stored with the run
from core.run_ingest import RunIngestError  # noqa: E402

with Session(engine) as db:
    plate2 = db.get(Run, 15).plate_id
    substrate_id = db.get(Run, 15).substrate_id
    common = dict(plate_id=plate2, condition_label="x", run_date="2026-10-30", operator=None, culture_volume_ul=100, diluent_volume_ul=100,
                  filename="kan2.xlsx", file_bytes=io.BytesIO(KAN2_XLSX))
    for label, kwargs, text_in_error in [
        ("a no-ncAA run cannot be normalized", dict(substrate_id=None, baseline_run_id=14), "itself"),
        ("a ncAA run as the baseline", dict(substrate_id=substrate_id, baseline_run_id=15), "not a no-ncAA run"),
        ("another plate", dict(substrate_id=substrate_id, baseline_run_id=base_id), "same plate"),
        ("another plate reader", dict(substrate_id=substrate_id, baseline_run_id=14, plate_reader="VarioSkan"), "VarioSkan"),
    ]:
        common["file_bytes"] = io.BytesIO(KAN2_XLSX)
        n_runs = len(db.scalars(select(Run.id)).all())
        try:
            ingest_plate_reader_run(db, **common, **kwargs)
            check(f"ingest refuses: {label}", False)
        except RunIngestError as exc:
            check(f"ingest refuses: {label}", text_in_error in str(exc), str(exc))
        db.rollback()
        check(f"... and stores nothing ({label})", len(db.scalars(select(Run.id)).all()) == n_runs)
    common["file_bytes"] = io.BytesIO(KAN2_XLSX)
    stored = ingest_plate_reader_run(db, **common, substrate_id=substrate_id, baseline_run_id=second_id).run
    check("ingest with a chosen baseline stores the choice and the values", stored.baseline_run_id == second_id and same(values(db, stored.id), expected(db, stored.id, second_id)))
    common["file_bytes"] = io.BytesIO(KAN2_XLSX)
    stored = ingest_plate_reader_run(db, **common, substrate_id=substrate_id).run
    check("ingest without one stores the plate's most recent no-ncAA run of the medium and reader (run 14) explicitly", stored.baseline_run_id == 14 and same(values(db, stored.id), expected(db, stored.id, 14)))
    for label, kwargs in [("another medium", dict(media="2xYT")), ("another plate reader", dict(plate_reader="VarioSkan")), ("an earlier date", dict(run_date="2025-12-31"))]:
        common["file_bytes"] = io.BytesIO(KAN2_XLSX)
        n_runs = len(db.scalars(select(Run.id)).all())
        try:
            ingest_plate_reader_run(db, **{**common, **kwargs}, substrate_id=substrate_id)
            check(f"ingest without a baseline refuses when the plate has no fitting no-ncAA run ({label})", False)
        except RunIngestError as exc:
            check(f"ingest without a baseline refuses when the plate has no fitting no-ncAA run ({label})", "no no-ncAA run" in str(exc), str(exc))
        db.rollback()
        check(f"... and stores nothing ({label})", len(db.scalars(select(Run.id)).all()) == n_runs)

# the upload form and the run page endpoints
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)
form = client.get("/api/ui/runs/upload-form").json()
controls_of = lambda plate_id: {c["id"] for c in form["control_runs"] if c["plate_id"] == plate_id}
check("the upload form lists the no-ncAA runs with their plate, date, medium and plate reader", {14, second_id} <= controls_of(plate2) and 15 not in controls_of(plate2)
      and all({"id", "plate_id", "run_date", "media", "plate_reader", "source_filename"} <= set(c) for c in form["control_runs"]))
page = client.get("/api/ui/runs/15").json()
check("run page: the stored baseline and the options of the plate", page["baseline_run_id"] == 14 and {14, second_id} <= {o["id"] for o in page["baseline_options"]} and 15 not in {o["id"] for o in page["baseline_options"]}
      and all(o["plate_id"] == plate2 and o["plate_reader"] == "Spark" for o in page["baseline_options"]), page["baseline_options"])
page = client.get("/api/ui/runs/14").json()
check("run page of a no-ncAA run: no options", page["baseline_options"] == [] and page["baseline_run_id"] is None)
r = client.post("/api/ui/runs/15/baseline", data={"baseline_run_id": str(second_id)})
check("choosing a run on the run page", r.status_code == 200 and r.json()["baseline_run_id"] == second_id, r.text)
page = client.get("/api/ui/runs/15").json()
check("... the page follows", page["baseline_run_id"] == second_id and page["baseline_label"] == "2026-01-01"
      and any(m["relative_to_no_ncaa"] is not None for m in page["measurements"]))
r = client.post("/api/ui/runs/15/baseline", data={"baseline_run_id": "15"})
check("choosing the run itself is refused (400 with the reason)", r.status_code == 400 and "itself" in r.json()["detail"], r.text)
other_ncaa = next(c for c in [4, 51] if c != 15)
r = client.post("/api/ui/runs/15/baseline", data={"baseline_run_id": str(other_ncaa)})
check("choosing another ncAA run is refused (400 with the reason)", r.status_code == 400 and "not a no-ncAA run" in r.json()["detail"], r.text)
r = client.post("/api/ui/runs/15/baseline", data={"baseline_run_id": ""})
check("no run is not a choice (422)", r.status_code == 422 and client.get("/api/ui/runs/15").json()["baseline_run_id"] == second_id, r.text)
r = client.post("/api/ui/runs/15/baseline", data={"baseline_run_id": "14"})
check("back to run 14", r.status_code == 200 and client.get("/api/ui/runs/15").json()["baseline_run_id"] == 14, r.text)
check("an unknown run on the run page: 404", client.post("/api/ui/runs/999999/baseline", data={"baseline_run_id": "14"}).status_code == 404)

kan2_bytes = KAN2_XLSX
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def upload(choice=None, run_file=kan2_bytes, **fields):
    data = {"plate_id": str(plate2), "condition_label": "+BocK", "run_date": "2026-10-31", "substrate_id": str(substrate_id), **fields}
    if choice:
        data["baseline_choice"] = choice
    files = {"file": ("run.xlsx", run_file, XLSX)}
    if choice == "upload":
        files["control_file"] = ("control.xlsx", kan2_bytes, XLSX)
    return client.post("/api/ui/runs/upload", data=data, files=files)


n_runs = lambda: len(Session(engine).scalars(select(Run.id)).all())
before_n = n_runs()
r = upload("auto")
check("upload, automatic: the most recent no-ncAA run is stored on the run", r.status_code == 200 and r.json()["baseline"]["id"] == 14 and r.json()["baseline"]["chosen"] is False, r.text[:300])
with Session(engine) as db:
    check("... as its baseline_run_id", db.get(Run, r.json()["run"]["id"]).baseline_run_id == 14)
r0 = upload("auto", run_date="2025-12-31")
check("upload, automatic without a fitting no-ncAA run: 400 with the reason", r0.status_code == 400 and "no no-ncAA run" in r0.json()["detail"], r0.text[:300])
r = upload("existing", baseline_run_id=str(second_id))
check("upload, an existing run", r.status_code == 200 and r.json()["baseline"] == {"id": second_id, "run_date": "2026-01-01", "uploaded": False, "chosen": True}, r.text[:300])
r = upload("existing")
check("upload, existing without a run: 400", r.status_code == 400 and "Choose the no-ncAA run" in r.json()["detail"], r.text[:300])
r = upload("existing", baseline_run_id=str(base_id))
check("upload, a run of another plate: 400 with the reason, nothing stored", r.status_code == 400 and "same plate" in r.json()["detail"] and n_runs() == before_n + 2, r.text[:300])
r = upload("upload", control_run_date="2026-10-30")
body = r.json()
check("upload with a no-ncAA file: both runs stored, the new no-ncAA run is the baseline", r.status_code == 200 and body["baseline"]["uploaded"] is True and body["baseline"]["run_date"] == "2026-10-30" and n_runs() == before_n + 4, r.text[:300])
with Session(engine) as db:
    created = db.get(Run, body["run"]["id"])
    control = db.get(Run, created.baseline_run_id)
    check("... the control is a no-ncAA run of the same plate, reader and medium, the run is normalized against it", control.substrate_id is None and control.plate_id == plate2 and control.plate_reader == created.plate_reader and control.media == created.media
          and control.condition_label == "no ncAA" and control.source_filename == "control.xlsx" and same(values(db, created.id), expected(db, created.id, control.id)))
before_n = n_runs()
r = upload("upload", run_file=b"not an xlsx", control_run_date="2026-10-30")
check("upload: the run is refused, so the no-ncAA run is not stored either", r.status_code == 400 and n_runs() == before_n, r.text[:300])
r = client.post("/api/ui/runs/upload", data={"plate_id": str(plate2), "condition_label": "no ncAA", "run_date": "2026-10-31", "baseline_choice": "upload", "control_run_date": "2026-10-30"},
                files={"file": ("run.xlsx", kan2_bytes, XLSX), "control_file": ("control.xlsx", kan2_bytes, XLSX)})
check("upload: a run without a substrate is a baseline itself, a choice is refused", r.status_code == 400 and "baseline itself" in r.json()["detail"] and n_runs() == before_n, r.text[:300])
r = upload("upload", control_run_date="2026-10-30", baseline_run_id="")
r2 = client.post("/api/ui/runs/upload", data={"plate_id": str(plate2), "condition_label": "+BocK", "run_date": "2026-10-31", "substrate_id": str(substrate_id), "baseline_choice": "upload"}, files={"file": ("run.xlsx", kan2_bytes, XLSX)})
check("upload with a no-ncAA run chosen but no file: 400", r2.status_code == 400 and "xlsx file of the no-ncAA run" in r2.json()["detail"], r2.text[:300])

# the API
with Session(engine) as db:
    from core.run_ingest import find_automatic_baseline_run  # noqa: E402

    newest_control = find_automatic_baseline_run(db, plate_id=plate2, media="14 aa AI", incubation_time="16-32 h", run_date="2026-10-31", plate_reader="Spark").id
check("test setup: the newest no-ncAA run before 2026-10-31 is the one uploaded above (2026-10-30), not run 14", newest_control not in (14, second_id))
r = client.post("/api/runs", data={"plate_id": str(plate2), "substrate_id": str(substrate_id), "condition_label": "+BocK", "run_date": "2026-10-31"}, files={"file": ("run.xlsx", kan2_bytes, XLSX)})
check("API: without baseline_run_id the most recent one is stored and returned", r.status_code == 201 and r.json()["run"]["baseline_run_id"] == newest_control, r.text[:300])
r = client.post("/api/runs", data={"plate_id": str(plate2), "substrate_id": str(substrate_id), "condition_label": "+BocK", "run_date": "2025-12-31"}, files={"file": ("run.xlsx", kan2_bytes, XLSX)})
check("API: no fitting no-ncAA run is refused (422)", r.status_code == 422 and "no no-ncAA run" in r.json()["detail"], r.text[:300])
r = client.post("/api/runs", data={"plate_id": str(plate2), "substrate_id": str(substrate_id), "condition_label": "+BocK", "run_date": "2026-10-31", "baseline_run_id": str(second_id)}, files={"file": ("run.xlsx", kan2_bytes, XLSX)})
check("API: baseline_run_id is stored and returned", r.status_code == 201 and r.json()["run"]["baseline_run_id"] == second_id, r.text[:300])
r = client.post("/api/runs", data={"plate_id": str(plate2), "substrate_id": str(substrate_id), "condition_label": "+BocK", "run_date": "2026-10-31", "baseline_run_id": "15"}, files={"file": ("run.xlsx", kan2_bytes, XLSX)})
check("API: a run that cannot be a baseline is refused (422)", r.status_code == 422 and "not a no-ncAA run" in r.json()["detail"], r.text[:300])
check("API: the run detail has the field", client.get("/api/runs/15").json()["baseline_run_id"] == 14)
with Session(engine) as db:
    runs = db.scalars(select(Run)).all()
    check("every run has a substrate and a baseline, or neither (apart from the runs without an earlier no-ncAA run)",
          all((r.substrate_id is None) == (r.baseline_run_id is None) for r in runs if r.id not in legacy_without), [r.id for r in runs if (r.substrate_id is None) != (r.baseline_run_id is None) and r.id not in legacy_without])

finish()
