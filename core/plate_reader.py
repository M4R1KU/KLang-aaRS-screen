"""Parse a raw plate-reader xlsx export and compute per-well GFP/OD600 activity, normalized to a same-plate
wild-type control well. Two plate readers are supported (`PLATE_READERS`; the caller says which one made the file):

* Spark (Tecan): the "Result sheet" described below; path length from water absorbances, several reads per well.
* VarioSkan (Thermo SkanIt): one sheet per measurement, one value per well, no path length (`_parse_varioskan`, last in this file).

The Spark export ("Result sheet") is a single column of labeled blocks rather
than a normal table: a method-configuration header (wavelengths, path
correction factor, shaking duration, ...) followed by four 8x12
absorbance grids (977/900 nm, before and after the kinetic read) and two
kinetic-cycle blocks (GFP, OD600), each block located by searching for its
label text rather than assuming fixed row numbers - the label text and
grid layout are stable, but exact row numbers can shift between exports
(e.g. plate maps with a different comment block length upstream).

The sheet is read once into an in-memory list of rows (via
ws.iter_rows(values_only=True), a single forward streaming pass) and all
subsequent lookups work against that list. Do NOT reintroduce random
ws.cell(row, col) access on an openpyxl read_only worksheet: read_only
worksheets have no random-access index, so each such call re-parses the
sheet's XML from the start up to that row, making repeated cell-by-cell
access (as this module originally did) quadratic in sheet size - fine on
a small test file, but ~17s+ on a real export with a longer header block.

Calculation mirrors the lab's established method:

  1. path_cm[well] = (A977[well] - A900[well]) / pathlength_correction_factor,
     computed before and after the kinetic read.
  2. path_used_cm = mean of the before/after path_cm values, averaged only
     over the plate's designated path-control wells (culture turbidity in
     occupied wells would corrupt the water-absorbance estimate there).
     A path-control well can be limited to some plate rows (plate_well.control_rows);
     each row then uses the path-control wells that serve it (those without a limit
     serve every row). With no limits there is one path length for the whole plate.
  3. od600_1cm[well] = mean(OD600 reads) / path_used_cm (of the well's row)
  4. gfp_per_od600_1cm[well] = mean(GFP reads) / od600_1cm[well]
  5. relative_to_wt[well] = gfp_per_od600_1cm[well] / the wild type's gfp_per_od600_1cm,
     the mean over the plate's wt_control wells that serve the well's row (a plate can
     have several, each limited to some rows like the path controls; with one wt_control
     well that is just its value).
  Only the rows that hold constructs to measure (`required_rows`, the rows with assigned_construct
  wells; every row if not given) must have a path control and a wild type: other rows
  are skipped (their wells get no OD600/1cm and no activity) if nothing serves them.

Wavelengths, the path correction factor, and reads-per-well are all read
from the file's own method-configuration block rather than hardcoded, so
this keeps working if the measurement script settings ever change.
"""

from __future__ import annotations

import statistics
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import BinaryIO

import openpyxl

from core.stats import mean_sd

ROWS = "ABCDEFGH"
COLS = range(1, 13)
WELLS = [f"{r}{c}" for r in ROWS for c in COLS]

SHEET_NAME = "Result sheet"  # the sheet of a Spark export

# The plate reader a run was measured with (Run.plate_reader); the file format follows from it.
SPARK = "Spark"
VARIOSKAN = "VarioSkan"
PLATE_READERS = (SPARK, VARIOSKAN)
DEFAULT_PLATE_READER = SPARK


class PlateReaderParseError(ValueError):
    """The uploaded file doesn't look like the expected plate-reader export."""


class SheetGrid:
    """1-indexed, read-only view over a sheet's values, loaded in one pass."""

    def __init__(self, rows: list[tuple]):
        self._rows = rows  # rows[0] is row 1

    @property
    def max_row(self) -> int:
        return len(self._rows)

    def value(self, row: int, col: int) -> object:
        row_idx = row - 1
        if row_idx < 0 or row_idx >= len(self._rows):
            return None
        row_values = self._rows[row_idx]
        col_idx = col - 1
        if col_idx < 0 or col_idx >= len(row_values):
            return None
        return row_values[col_idx]

    def max_col_in_row(self, row: int) -> int:
        row_idx = row - 1
        if row_idx < 0 or row_idx >= len(self._rows):
            return 0
        return len(self._rows[row_idx])


@dataclass
class WellResult:
    well: str
    gfp_reads: list[float | None]
    gfp_over_flags: list[bool]
    od600_reads: list[float | None]
    valid_gfp_reads_n: int
    valid_od600_reads_n: int
    gfp_partially_saturated: bool
    gfp_mean_rfu: float | None
    gfp_sd_rfu: float | None
    od600_mean: float | None
    od600_sd: float | None
    od600_1cm: float | None
    gfp_per_od600_1cm: float | None
    relative_to_wt: float | None
    a977_before: float | None
    a900_before: float | None
    a977_after: float | None
    a900_after: float | None


@dataclass
class PlateReaderRun:
    """What a parsed export holds. The path length fields are None for a VarioSkan export (it has no path length: OD600 is
    not put on a 1 cm basis, and GFP/OD600 is GFP over the raw OD600)."""

    wells: dict[str, WellResult]
    path_length_cm_used: float | None  # the mean over the plate's rows (the one path length when no path control is limited to rows)
    path_before_cm: float | None
    path_after_cm: float | None
    path_used_by_row_cm: dict[str, float]  # the path length each plate row's wells were divided by (rows nothing serves are left out); empty without path length
    wt_gfp_per_od600_1cm: float  # the mean over the plate's rows (the one value when there is a single, unlimited wild type)
    wt_by_row: dict[str, float]  # the wild-type GFP/OD600 each plate row was divided by
    pathlength_test_wavelength_nm: float | None
    pathlength_reference_wavelength_nm: float | None
    pathlength_correction_factor: float | None
    reads_per_well: int
    shaking_between_reads_s: float | None
    od_normalized: bool = True  # False: the export has no absorbance sheet, so the "GFP/OD600" values are the plain fluorescence (VarioSkan only)


def _find_label_row(grid: SheetGrid, label: str, *, start: int = 1) -> int:
    for row in range(start, grid.max_row + 1):
        value = grid.value(row, 1)
        if isinstance(value, str) and value.strip() == label:
            return row
    raise PlateReaderParseError(f"Could not find expected section '{label}' in sheet")


def _find_config_value(grid: SheetGrid, label: str) -> float:
    row = _find_label_row(grid, label)
    # Config values sit at the end of a mostly-empty row (column varies by
    # export, so scan the row for the first non-empty cell after column 1).
    for col in range(2, grid.max_col_in_row(row) + 1):
        value = grid.value(row, col)
        if value is not None:
            return float(value)
    raise PlateReaderParseError(f"No value found for config row '{label}'")


def _read_grid(grid: SheetGrid, header_row: int) -> dict[str, float | None]:
    """Read an 8x12 grid whose header row is `<>,1,2,...,12` and whose 8
    data rows (A..H) follow immediately."""
    result: dict[str, float | None] = {}
    for row_offset, row_name in enumerate(ROWS, start=1):
        for col_index, col_number in enumerate(COLS, start=2):
            value = grid.value(header_row + row_offset, col_index)
            result[f"{row_name}{col_number}"] = float(value) if isinstance(value, (int, float)) else None
    return result


@dataclass(frozen=True)
class _MethodConfig:
    """The method-configuration header of the export."""

    pathlength_test_wavelength_nm: float
    pathlength_reference_wavelength_nm: float
    pathlength_correction_factor: float
    reads_per_well: int
    shaking_between_reads_s: float | None


@dataclass(frozen=True)
class _WaterAbsorbances:
    """The four 8x12 absorbance grids: 977 / 900 nm, before and after the kinetic read."""

    a977_before: dict[str, float | None]
    a900_before: dict[str, float | None]
    a977_after: dict[str, float | None]
    a900_after: dict[str, float | None]


def _load_grid(file: BinaryIO) -> SheetGrid:
    try:
        workbook = openpyxl.load_workbook(file, data_only=True, read_only=True)
    except Exception as exc:  # openpyxl raises various exceptions for bad files
        raise PlateReaderParseError(f"Could not read xlsx file: {exc}") from exc
    if SHEET_NAME not in workbook.sheetnames:
        raise PlateReaderParseError(f"Expected a sheet named '{SHEET_NAME}', found: {workbook.sheetnames}")
    grid = SheetGrid(list(workbook[SHEET_NAME].iter_rows(values_only=True)))
    workbook.close()
    return grid


def _read_method_config(grid: SheetGrid) -> _MethodConfig:
    test_wavelength = _find_config_value(grid, "Pathlength test wavelength [nm]")
    reference_wavelength = _find_config_value(grid, "Pathlength reference wavelength [nm]")
    correction_factor = _find_config_value(grid, "Pathlength correction factor (Manual)")
    reads_per_well = int(_find_config_value(grid, "Kinetic cycles"))
    try:
        shaking_s = _find_config_value(grid, "Shaking (Orbital) Duration [s]")
    except PlateReaderParseError:
        shaking_s = None
    return _MethodConfig(test_wavelength, reference_wavelength, correction_factor, reads_per_well, shaking_s)


def _read_water_absorbances(grid: SheetGrid) -> _WaterAbsorbances:
    def read(label: str) -> dict[str, float | None]:
        return _read_grid(grid, _find_label_row(grid, label) + 1)

    return _WaterAbsorbances(
        a977_before=read("water 977 before"),
        a900_before=read("water 900 before"),
        a977_after=read("water 977 after"),
        a900_after=read("water 900 after"),
    )


def _read_kinetic_cycles(
    grid: SheetGrid, section_label: str, reads_per_well: int
) -> tuple[dict[str, list[float | None]], dict[str, list[bool]]]:
    """Read a kinetic-cycle block: a 'Cycle Nr. / Time [s] / Temp. / A1 / A2 / ...' header row, followed by
    `reads_per_well` data rows keyed by well name. Returns the reads per well and, per well, which reads the
    instrument flagged as OVER (these have no value)."""
    header_row = _find_label_row(grid, section_label) + 1

    well_columns: dict[str, int] = {}
    for col in range(1, grid.max_col_in_row(header_row) + 1):
        value = grid.value(header_row, col)
        if isinstance(value, str) and value in WELLS:
            well_columns[value] = col

    reads: dict[str, list[float | None]] = {}
    over_flags: dict[str, list[bool]] = {}
    for well in WELLS:
        col = well_columns.get(well)
        values: list[float | None] = []
        overs: list[bool] = []
        for read_offset in range(1, reads_per_well + 1):
            raw = grid.value(header_row + read_offset, col) if col else None
            overs.append(isinstance(raw, str) and raw.strip().upper() == "OVER")
            values.append(float(raw) if isinstance(raw, (int, float)) else None)
        reads[well] = values
        over_flags[well] = overs
    return reads, over_flags


def _mean_sd(values: list[float | None]) -> tuple[float | None, float | None, int]:
    """(mean, sample SD, number of values) of the reads that are not None."""
    finite = [v for v in values if v is not None]
    mean, sd = mean_sd(finite)
    return mean, sd, len(finite)


def _safe_ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return numerator / denominator


def _path_length_cm(a977: dict, a900: dict, well: str, correction_factor: float) -> float | None:
    if a977[well] is None or a900[well] is None:
        return None
    return (a977[well] - a900[well]) / correction_factor


# Control wells (reader positions: path controls or wild-type controls) and the plate rows each one serves; None = every row.
ControlWells = Mapping[str, Collection[str] | None]


def parse_control_rows(text: str | None) -> frozenset[str] | None:
    """The rows of plate_well.control_rows: "A, b,C" -> {"A", "B", "C"}; None or blank = every row."""
    if text is None or not text.strip():
        return None
    rows = frozenset(part.strip().upper() for part in text.split(",") if part.strip())
    if not rows:
        return None
    invalid = sorted(row for row in rows if len(row) != 1 or row not in ROWS)
    if invalid:
        raise PlateReaderParseError(
            f"Invalid plate row(s) {', '.join(invalid)} in a control well's rows (use the letters {ROWS[0]}-{ROWS[-1]}, "
            "comma-separated)"
        )
    return rows


def _as_controls(control_wells: Collection[str] | ControlWells) -> dict[str, frozenset[str] | None]:
    """A plain collection of wells means every one of them serves every row."""
    if isinstance(control_wells, Mapping):
        return {well: None if rows is None else frozenset(rows) for well, rows in control_wells.items()}
    return {well: None for well in control_wells}


def _serves(rows: frozenset[str] | None, row: str) -> bool:
    return rows is None or row in rows


def _path_length_by_row_cm(
    a977: dict,
    a900: dict,
    path_controls: dict[str, frozenset[str] | None],
    correction_factor: float,
    required_rows: frozenset[str],
) -> dict[str, float]:
    """Mean path length of each plate row at one time point: over the path-control wells (the only wells without
    culture) that serve the row. A row nothing usable serves is left out, which is an error only for a required row."""
    lengths = {well: _path_length_cm(a977, a900, well, correction_factor) for well in path_controls}
    by_row: dict[str, float] = {}
    for row in ROWS:
        usable = [length for well, length in lengths.items() if length is not None and _serves(path_controls[well], row)]
        if usable:
            by_row[row] = statistics.mean(usable)
    if not by_row:
        raise PlateReaderParseError("No usable path-control readings found (check plate's path-control well layout)")
    without = [row for row in ROWS if row in required_rows and row not in by_row]
    if without:
        raise PlateReaderParseError(
            f"No usable path-control readings for row(s) {', '.join(without)}, which have assigned constructs "
            "(check the rows of the plate's path-control wells)"
        )
    return by_row


def _well_results(
    gfp: dict[str, list[float | None]],
    gfp_over_flags: dict[str, list[bool]],
    od600: dict[str, list[float | None]],
    water: _WaterAbsorbances,
    path_used_by_row_cm: dict[str, float],
) -> dict[str, WellResult]:
    """Per-well results, without the value relative to the wild type (needs the whole plate: _normalise_to_wt)."""
    wells: dict[str, WellResult] = {}
    for well in WELLS:
        gfp_mean, gfp_sd, gfp_n = _mean_sd(gfp[well])
        od_mean, od_sd, od_n = _mean_sd(od600[well])
        od_1cm = _safe_ratio(od_mean, path_used_by_row_cm.get(well[0]))  # None for a row without path length
        wells[well] = WellResult(
            well=well,
            gfp_reads=gfp[well],
            gfp_over_flags=gfp_over_flags[well],
            od600_reads=od600[well],
            valid_gfp_reads_n=gfp_n,
            valid_od600_reads_n=od_n,
            gfp_partially_saturated=any(gfp_over_flags[well]),
            gfp_mean_rfu=gfp_mean,
            gfp_sd_rfu=gfp_sd,
            od600_mean=od_mean,
            od600_sd=od_sd,
            od600_1cm=od_1cm,
            gfp_per_od600_1cm=_safe_ratio(gfp_mean, od_1cm),
            relative_to_wt=None,
            a977_before=water.a977_before[well],
            a900_before=water.a900_before[well],
            a977_after=water.a977_after[well],
            a900_after=water.a900_after[well],
        )
    return wells


def _wt_value_by_row(
    wells: dict[str, WellResult], wt_controls: dict[str, frozenset[str] | None], required_rows: frozenset[str]
) -> dict[str, float]:
    """The wild type's GFP/OD600 for each plate row: the mean over the wild-type control wells that serve the row
    (those without a usable signal do not count). A row nothing usable serves is left out, which is an error only
    for a required row."""
    values = {well: wells[well].gfp_per_od600_1cm if well in wells else None for well in wt_controls}
    usable = {well: value for well, value in values.items() if value is not None and value > 0}
    by_row: dict[str, float] = {}
    for row in ROWS:
        serving = [value for well, value in usable.items() if _serves(wt_controls[well], row)]
        if serving:
            by_row[row] = statistics.mean(serving)
    if not by_row:
        names = ", ".join(f"'{well}'" for well in sorted(wt_controls))
        raise PlateReaderParseError(
            f"No usable GFP/OD600 signal in wild-type control well{'s' if len(wt_controls) > 1 else ''} {names}"
        )
    without = [row for row in ROWS if row in required_rows and row not in by_row]
    if without:
        raise PlateReaderParseError(
            f"No usable wild-type control signal for row(s) {', '.join(without)}, which have assigned constructs "
            "(check the rows of the plate's wt_control wells)"
        )
    return by_row


def _normalise_to_wt(wells: dict[str, WellResult], wt_by_row: dict[str, float]) -> None:
    """Set every well's activity relative to the wild type of its row (none for a row without wild type)."""
    for well, result in wells.items():
        if result.gfp_per_od600_1cm is not None and well[0] in wt_by_row:
            result.relative_to_wt = result.gfp_per_od600_1cm / wt_by_row[well[0]]


def parse_plate_reader_xlsx(
    file: BinaryIO,
    *,
    path_control_wells: Collection[str] | ControlWells,
    wt_control_wells: Collection[str] | ControlWells,
    required_rows: Collection[str] | None = None,
) -> PlateReaderRun:
    """Parse a raw plate-reader xlsx and compute per-well activity.

    `path_control_wells` and `wt_control_wells` come from the target
    plate's plate_well layout (role == 'path_control' / 'wt_control'),
    not from the file - the file has no notion of plate layout.
    Each is a collection of wells (each serves every plate row) or a mapping
    well -> the rows it serves (None = every row; plate_well.control_rows).
    `required_rows`: the plate rows that must have a path control and a wild type (the rows with
    assigned_construct wells); None = every row. Other rows without one are skipped, not an error.
    """
    grid = _load_grid(file)
    config = _read_method_config(grid)
    water = _read_water_absorbances(grid)
    gfp, gfp_over_flags = _read_kinetic_cycles(grid, "GFP", config.reads_per_well)
    od600, _ = _read_kinetic_cycles(grid, "OD600", config.reads_per_well)

    factor = config.pathlength_correction_factor
    path_controls = _as_controls(path_control_wells)
    required = frozenset(ROWS if required_rows is None else required_rows)
    before_by_row = _path_length_by_row_cm(water.a977_before, water.a900_before, path_controls, factor, required)
    after_by_row = _path_length_by_row_cm(water.a977_after, water.a900_after, path_controls, factor, required)
    rows_with_path = [row for row in ROWS if row in before_by_row and row in after_by_row]
    if not rows_with_path:
        raise PlateReaderParseError("No usable path-control readings found (check plate's path-control well layout)")
    path_before = statistics.mean(before_by_row[row] for row in rows_with_path)
    path_after = statistics.mean(after_by_row[row] for row in rows_with_path)
    path_used = statistics.mean([path_before, path_after])
    path_used_by_row = {row: statistics.mean([before_by_row[row], after_by_row[row]]) for row in rows_with_path}

    wells = _well_results(gfp, gfp_over_flags, od600, water, path_used_by_row)
    wt_by_row = _wt_value_by_row(wells, _as_controls(wt_control_wells), required)
    _normalise_to_wt(wells, wt_by_row)
    wt_value = statistics.mean(wt_by_row.values())

    return PlateReaderRun(
        wells=wells,
        path_length_cm_used=path_used,
        path_before_cm=path_before,
        path_after_cm=path_after,
        path_used_by_row_cm=path_used_by_row,
        wt_gfp_per_od600_1cm=wt_value,
        wt_by_row=wt_by_row,
        pathlength_test_wavelength_nm=config.pathlength_test_wavelength_nm,
        pathlength_reference_wavelength_nm=config.pathlength_reference_wavelength_nm,
        pathlength_correction_factor=factor,
        reads_per_well=config.reads_per_well,
        shaking_between_reads_s=config.shaking_between_reads_s,
    )


# ---------------------------------------------------------------------------
# VarioSkan (Thermo SkanIt) export
# ---------------------------------------------------------------------------
#
# One sheet per measurement, in measurement order: the first holds the absorbance (OD600), the second the fluorescence (GFP);
# a sheet named "analysis" (a SkanIt add-on that repeats the values and does not always exist) and the information sheets after
# them are not read. Each measurement sheet has a header block and then an 8x12 grid whose corner cell says what it holds
# ("Abs" / "RFU"), with the plate rows A..H below it. There is one value per well, so nothing is averaged, and no water absorbances,
# so there is no path length: OD600 stays as measured (`od600_1cm` stays empty) and GFP/OD600 is GFP over that raw OD600 (the
# value relative to the wild type does not depend on the path length when every well of a row has the same one).
#
# Some VarioSkan runs were measured without absorbance: the export then has the fluorescence as its first (and only measurement)
# sheet. Such a run is not OD normalized: the OD600 fields stay empty and the "GFP/OD600" values (and the wild type's) are the
# plain fluorescence (RFU) values, so the activity relative to the wild type is the ratio of the plain fluorescence. The parsed run has
# `od_normalized` False and the importer writes NOT_OD_NORMALIZED_NOTE into the run's notes.

NOT_OD_NORMALIZED_NOTE = (
    "Not OD normalized: the export has no absorbance sheet, so the GFP/OD600 values of this run are the plain fluorescence (RFU) values."
)

VARIOSKAN_ABSORBANCE_LABEL = "Abs"
VARIOSKAN_FLUORESCENCE_LABEL = "RFU"
VARIOSKAN_IGNORED_SHEET = "analysis"


def _has_varioskan_label(sheet: SheetGrid, label: str) -> bool:
    try:
        _find_label_row(sheet, label)
    except PlateReaderParseError:
        return False
    return True


def _load_varioskan_sheets(file: BinaryIO) -> tuple[SheetGrid | None, SheetGrid]:
    """The absorbance sheet (the first one) and the fluorescence sheet (the second one), the "analysis" sheet left out.
    An export whose first sheet is the fluorescence (its grid says 'RFU', not 'Abs') has no absorbance: (None, that sheet)."""
    try:
        workbook = openpyxl.load_workbook(file, data_only=True, read_only=True)
    except Exception as exc:  # openpyxl raises various exceptions for bad files
        raise PlateReaderParseError(f"Could not read xlsx file: {exc}") from exc
    names = [name for name in workbook.sheetnames if name.strip().lower() != VARIOSKAN_IGNORED_SHEET]
    if not names:
        workbook.close()
        raise PlateReaderParseError(f"A VarioSkan export needs a fluorescence sheet (after the absorbance sheet, if there is one), found: {workbook.sheetnames}")
    first = SheetGrid(list(workbook[names[0]].iter_rows(values_only=True)))
    if _has_varioskan_label(first, VARIOSKAN_FLUORESCENCE_LABEL) and not _has_varioskan_label(first, VARIOSKAN_ABSORBANCE_LABEL):
        if len(names) > 1 and _has_varioskan_label(SheetGrid(list(workbook[names[1]].iter_rows(values_only=True))), VARIOSKAN_ABSORBANCE_LABEL):
            workbook.close()
            raise PlateReaderParseError("The first sheet of this VarioSkan export is the fluorescence but the second one is an absorbance: the absorbance has to come first")
        workbook.close()
        return None, first
    if len(names) < 2:
        workbook.close()
        raise PlateReaderParseError(
            f"A VarioSkan export needs the absorbance as its first sheet and the fluorescence as its second (or the fluorescence alone as its first), found: {workbook.sheetnames}"
        )
    second = SheetGrid(list(workbook[names[1]].iter_rows(values_only=True)))
    workbook.close()
    return first, second


def _read_varioskan_grid(grid: SheetGrid, label: str, what: str) -> tuple[dict[str, float | None], dict[str, bool]]:
    """The 8x12 grid under the corner cell `label`: the value of every well and whether the reader flagged it as over range
    (a text such as OVER instead of a number; other text is read as no value)."""
    try:
        header_row = _find_label_row(grid, label)
    except PlateReaderParseError as exc:
        raise PlateReaderParseError(
            f"The {what} sheet of a VarioSkan export should hold a plate grid whose corner cell says '{label}' (the first sheet is "
            "the absorbance, the second the fluorescence)"
        ) from exc
    values: dict[str, float | None] = {}
    over: dict[str, bool] = {}
    for row_offset, row_name in enumerate(ROWS, start=1):
        row_label = grid.value(header_row + row_offset, 1)
        if not (isinstance(row_label, str) and row_label.strip().upper() == row_name):
            raise PlateReaderParseError(f"The {what} grid: expected plate row {row_name} under the '{label}' header, found {row_label!r}")
        for col_index, col_number in enumerate(COLS, start=2):
            raw = grid.value(header_row + row_offset, col_index)
            well = f"{row_name}{col_number}"
            values[well] = float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None
            over[well] = isinstance(raw, str) and raw.strip().upper().startswith("OV")
    return values, over


def parse_varioskan_xlsx(
    file: BinaryIO, *, wt_control_wells: Collection[str] | ControlWells, required_rows: Collection[str] | None = None
) -> PlateReaderRun:
    """Parse a VarioSkan xlsx (see above) and compute per-well activity; `wt_control_wells` and `required_rows` as for
    `parse_plate_reader_xlsx`. There are no path controls: the file has no path length. Without an absorbance sheet the run is not
    OD normalized (see above): the fluorescence is used as it is."""
    absorbance_sheet, fluorescence_sheet = _load_varioskan_sheets(file)
    od_normalized = absorbance_sheet is not None
    if absorbance_sheet is None:
        od600 = {well: None for well in WELLS}
        gfp, gfp_over = _read_varioskan_grid(fluorescence_sheet, VARIOSKAN_FLUORESCENCE_LABEL, "first (fluorescence)")
    else:
        od600, _ = _read_varioskan_grid(absorbance_sheet, VARIOSKAN_ABSORBANCE_LABEL, "first (absorbance)")
        gfp, gfp_over = _read_varioskan_grid(fluorescence_sheet, VARIOSKAN_FLUORESCENCE_LABEL, "second (fluorescence)")

    wells: dict[str, WellResult] = {}
    for well in WELLS:
        wells[well] = WellResult(
            well=well,
            gfp_reads=[gfp[well]],
            gfp_over_flags=[gfp_over[well]],
            od600_reads=[od600[well]] if od_normalized else [],
            valid_gfp_reads_n=int(gfp[well] is not None),
            valid_od600_reads_n=int(od600[well] is not None),
            gfp_partially_saturated=gfp_over[well],
            gfp_mean_rfu=gfp[well],
            gfp_sd_rfu=None,
            od600_mean=od600[well],
            od600_sd=None,
            od600_1cm=None,
            gfp_per_od600_1cm=_safe_ratio(gfp[well], od600[well]) if od_normalized else gfp[well],
            relative_to_wt=None,
            a977_before=None,
            a900_before=None,
            a977_after=None,
            a900_after=None,
        )
    required = frozenset(ROWS if required_rows is None else required_rows)
    wt_by_row = _wt_value_by_row(wells, _as_controls(wt_control_wells), required)
    _normalise_to_wt(wells, wt_by_row)
    return PlateReaderRun(
        wells=wells,
        path_length_cm_used=None,
        path_before_cm=None,
        path_after_cm=None,
        path_used_by_row_cm={},
        wt_gfp_per_od600_1cm=statistics.mean(wt_by_row.values()),
        wt_by_row=wt_by_row,
        pathlength_test_wavelength_nm=None,
        pathlength_reference_wavelength_nm=None,
        pathlength_correction_factor=None,
        reads_per_well=1,
        shaking_between_reads_s=None,
        od_normalized=od_normalized,
    )


def parse_export(
    file: BinaryIO,
    plate_reader: str,
    *,
    path_control_wells: Collection[str] | ControlWells,
    wt_control_wells: Collection[str] | ControlWells,
    required_rows: Collection[str] | None = None,
) -> PlateReaderRun:
    """Parse an export of the given plate reader (one of PLATE_READERS). `path_control_wells` is not used for a VarioSkan file."""
    if plate_reader == SPARK:
        return parse_plate_reader_xlsx(
            file, path_control_wells=path_control_wells, wt_control_wells=wt_control_wells, required_rows=required_rows
        )
    if plate_reader == VARIOSKAN:
        return parse_varioskan_xlsx(file, wt_control_wells=wt_control_wells, required_rows=required_rows)
    raise PlateReaderParseError(f"Unknown plate reader '{plate_reader}' (use one of {', '.join(PLATE_READERS)})")
