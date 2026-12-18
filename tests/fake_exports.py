"""Plate-reader exports for the tests, made from the runs that are stored in the test database (no real run folders needed).

A Spark export is rebuilt from what a stored run keeps of it: the four water absorbance grids (``well_measurement.a977_before`` ...), the GFP and OD600
reads of every well (``well_read``) and the settings of the method (reads per well, shaking). Parsed with the layout of the plate it gives back the
stored values (path length, GFP/OD600, activity relative to the wild type), so a test can import "the run folder of run 3" and compare with run 3.

    from fake_exports import run_id, write_folder, spark_bytes
    folder = write_folder(DB, run_id(DB, "Kan1", "BocK"), work, "DS_MK aaRS screen Kan1_BocK_20260917_100102")

Read the database *before* a test deletes runs from it: the exports are made from the rows that are there at that moment.
"""

from __future__ import annotations

import io
import json
import sqlite3
from pathlib import Path

import openpyxl

ROWS = "ABCDEFGH"
WELLS = [f"{r}{c}" for r in ROWS for c in range(1, 13)]
CORRECTION_FACTOR = 0.186  # the manual path length correction factor of the lab's method (the stored path lengths are computed with it)


def mirror_well(well: str) -> str:
    """Left-right mirror of a 96-well position (A1 <-> A12), the same as ``core.run_ingest.ingest.mirror_well``."""
    return f"{well[0]}{13 - int(well[1:])}"


def run_id(db: Path | str, plate: str, condition: str, date: str | None = None, *, media: str = "14 aa AI", nth: int = 0) -> int:
    """The id of a stored run: the plate (abbreviation or name), its condition label ('BocK', 'no ncAA'), optionally the date (YYYY-MM-DD) and the medium."""
    con = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True)
    try:
        rows = con.execute(
            "select r.id from run r join plate p on p.id = r.plate_id where coalesce(p.abbreviation, p.name) = ? and r.condition_label = ? "
            "and r.media = ? and (? is null or r.run_date = ?) order by r.id",
            (plate, condition, media, date, date),
        ).fetchall()
    finally:
        con.close()
    if len(rows) <= nth:
        raise LookupError(f"no run of {plate} / {condition} / {date} / {media}")
    return rows[nth][0]


def spark_bytes(db: Path | str, run: int, *, mirrored: bool = False) -> bytes:
    """The xlsx a Spark would have exported for the stored run `run`. `mirrored`: the run was ingested left-right mirrored (its wells are then
    stored on the mirrored layout wells, so the reader position of a stored well is its mirror image)."""
    con = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True)
    try:
        reads_per_well, shaking = con.execute("select planned_repeated_reads_n, shaking_between_reads_s from run where id = ?", (run,)).fetchone()
        grids = {name: {} for name in ("a977_before", "a900_before", "a977_after", "a900_after")}
        gfp: dict[str, list] = {}
        od600: dict[str, list] = {}
        rows = con.execute(
            "select w.well, m.a977_before, m.a900_before, m.a977_after, m.a900_after, g.\"values\", g.over_flags, o.\"values\" "
            "from well_measurement m join plate_well w on w.id = m.plate_well_id "
            "join well_read g on g.well_measurement_id = m.id and g.read_kind = 'gfp' "
            "join well_read o on o.well_measurement_id = m.id and o.read_kind = 'od600' where m.run_id = ?",
            (run,),
        ).fetchall()
    finally:
        con.close()
    if not rows:
        raise LookupError(f"run {run} has no stored measurements")
    for well, a977b, a900b, a977a, a900a, gfp_values, gfp_over, od_values in rows:
        reader = mirror_well(well) if mirrored else well
        for name, value in zip(grids, (a977b, a900b, a977a, a900a)):
            grids[name][reader] = value
        values, over = json.loads(gfp_values), json.loads(gfp_over)
        gfp[reader] = ["OVER" if flag else value for value, flag in zip(values, over)]
        od600[reader] = json.loads(od_values)
    return _workbook(grids, gfp, od600, int(reads_per_well or len(next(iter(gfp.values())))), shaking)


def _workbook(grids: dict, gfp: dict, od600: dict, reads: int, shaking: float | None) -> bytes:
    sheet: list[list] = [
        ["Method name: aaRS screen (test export)"],
        ["Application: SparkControl", "V3.2"],
        [],
        ["Mode", "Absorbance"],
        ["Name", "water 977 before"],
        ["Pathlength test wavelength [nm]", 977],
        ["Pathlength reference wavelength [nm]", 900],
        ["Pathlength correction factor (Manual)", CORRECTION_FACTOR],
        [],
        ["Mode", "Kinetic"],
        ["Kinetic cycles", reads],
    ]
    if shaking is not None:
        sheet.append(["Shaking (Orbital) Duration [s]", shaking])
    sheet.append([])

    def grid(label: str, values: dict) -> None:
        sheet.extend([[label], ["<>", *range(1, 13)]])
        for row in ROWS:
            sheet.append([row, *[values.get(f"{row}{c}") for c in range(1, 13)]])
        sheet.append([])

    def kinetic(label: str, values: dict) -> None:
        sheet.extend([[label], ["Cycle Nr.", "Time [s]", "Temp. [°C]", *WELLS]])
        for cycle in range(reads):
            sheet.append([cycle + 1, cycle * 128, 28.5, *[(values.get(w) or [None] * reads)[cycle] for w in WELLS]])
        sheet.append([])

    grid("water 977 before", grids["a977_before"])
    grid("water 900 before", grids["a900_before"])
    kinetic("GFP", gfp)
    kinetic("OD600", od600)
    grid("water 977 after", grids["a977_after"])
    grid("water 900 after", grids["a900_after"])
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Result sheet"
    for row in sheet:
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def write_folder(db: Path | str, run: int, parent: Path, name: str, *, mirrored: bool = False) -> Path:
    """A run folder `parent/name/Export/xlsx/<source filename of the run>` with the export of the stored run (the folder name is the caller's)."""
    con = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True)
    try:
        filename = con.execute("select source_filename from run where id = ?", (run,)).fetchone()[0]
    finally:
        con.close()
    target = Path(parent) / name / "Export" / "xlsx"
    target.mkdir(parents=True, exist_ok=True)
    (target / filename).write_bytes(spark_bytes(db, run, mirrored=mirrored))
    return Path(parent) / name
