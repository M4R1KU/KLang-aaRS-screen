"""Storing a plate-reader upload as a run: shared by the JSON API, the HTML upload form and the folder importer, so
they don't drift out of sync.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sqlalchemy.orm import Session

from core.appsettings import get
from core.models import Plate, PlateWell, Run, Substrate, WellMeasurement, WellRead
from core.plate_reader import (
    DEFAULT_PLATE_READER,
    PLATE_READERS,
    NOT_OD_NORMALIZED_NOTE,
    VARIOSKAN,
    ControlWells,
    PlateReaderParseError,
    PlateReaderRun,
    WellResult,
    parse_control_rows,
    parse_export,
)
from core.run_ingest.baseline import BaselineError, check_baseline_run, find_automatic_baseline_run, update_run_baseline
from core.run_ingest.files import store_run_file
from core.run_ingest.incubation import DEFAULT_INCUBATION, INCUBATION_TIMES
from core.run_ingest.media import DEFAULT_MEDIA, MEDIA


class RunIngestError(ValueError):
    """A user-facing problem with the upload (bad plate, bad file, ...)."""



@dataclass
class RunIngestResult:
    run: Run
    wells_measured: int
    path_before_cm: float | None  # no path length (None, and no rows) for a VarioSkan export
    path_after_cm: float | None
    path_used_by_row_cm: dict[str, float]  # the path length per plate row (all equal unless path controls are limited to rows)
    wt_by_row: dict[str, float]  # the wild-type GFP/OD600 per plate row (all equal unless wt controls are limited to rows)


def mirror_well(well: str) -> str:
    """Left-right mirror of a 96-well position: A1 <-> A12, B3 <-> B10, ..."""
    return f"{well[0]}{13 - int(well[1:])}"


def ingest_plate_reader_run(
    db: Session,
    *,
    plate_id: int,
    substrate_id: int | None,
    condition_label: str,
    run_date: str,
    operator: str | None,
    culture_volume_ul: float | None,
    diluent_volume_ul: float | None,
    filename: str | None,
    file_bytes,
    layout_mirrored: bool = False,
    ncaa_concentration_mm: float | None = None,
    media: str = DEFAULT_MEDIA,
    incubation_time: str = DEFAULT_INCUBATION,
    include_in_analysis: bool = True,
    allow_unusual_path: bool = False,
    plate_reader: str = DEFAULT_PLATE_READER,
    baseline_run_id: int | None = None,
    commit: bool = True,
) -> RunIngestResult:
    """Parse a plate-reader export and store it against the plate's layout.

    `plate_reader`: the reader that made the file, "Spark" (the default: the Tecan "Result sheet" export) or "VarioSkan" (SkanIt
    export, first sheet absorbance, second fluorescence; see core/plate_reader.py); anything else is refused. It is stored on
    the run. A VarioSkan export has one value per well and no path length: the plate's path-control wells are not used (and
    need not exist), the path length of the run stays empty, and GFP/OD600 is GFP over the raw OD600. A VarioSkan export whose
    first sheet is the fluorescence has no absorbance: the run is not OD normalized (the plain fluorescence is used where GFP/OD600
    would be) and its notes say so (NOT_OD_NORMALIZED_NOTE).

    `layout_mirrored`: the physical plate was pipetted left-right mirrored
    relative to the layout (reader well A12 holds layout well A1, ...).
    The WT and path-control wells are then read from their mirrored reader
    positions, and every reader well is stored on its mirrored layout well,
    so measurements always line up with the layout's synthetase assignments.
    The flag only steers this mapping; it is not stored on the run.

    `include_in_analysis`: whether the run's assigned_construct measurements (with valid GFP reads) start with the
    in_analysis_set flag set; it can be changed per run or per well afterwards.

    `ncaa_concentration_mm`: stored on the run as given (not checked, not used for any calculation here); runs without
    a substrate store none.

    `media`: the growth medium, "14 aa AI" (the default), "2xYT" or "TB"; anything else is refused. It applies to every run,
    with or without a substrate.

    `incubation_time`: how long the cultures expressed in the presence of the ncAA, "16-32 h" (the default) or "32-54 h"; anything else is refused. It applies to every
    run, with or without a substrate (a no-ncAA run's cultures were incubated too), and the automatic baseline has the same one.

    `allow_unusual_path`: a path length outside the range of the settings runs.path_length_min_cm / _max_cm (0.25-1 cm by default; 96-well plates; each row, and the before / after
    mean) is refused before anything is stored, because the path-control wells then held no water and OD600/1 cm and GFP/OD600
    of the run would be wrong (the activity relative to the WT would not). True stores the run as measured.

    Each measurement also gets `relative_to_no_ncaa` (core/run_ingest/baseline.py): its activity relative to the same
    well in the run's baseline, which is always stored on the run (`Run.baseline_run_id`): the no-ncAA run `baseline_run_id` (checked: a run
    without a substrate, of the same plate, measured by the same plate reader; refused otherwise), or, when none is given, the plate's most
    recent no-ncAA run of the same medium and plate reader that is not newer than the run; no such run is an error. A run without a
    substrate has no baseline (giving one is an error) and changes no other run.

    A copy of the xlsx goes to the data folder under a name made of the run's details (core/run_ingest/files.py); the name is stored in `Run.stored_filename`.
    `layout_mirrored` is part of that name (the run itself does not keep it). The copy is removed again when the transaction is rolled back.

    `commit`: False only flushes, so that a caller can store several runs (a no-ncAA run and the run that is normalized against it)
    in one transaction and commit or roll back all of them; the caller commits.
    """
    if media not in MEDIA:
        raise RunIngestError(f"media must be one of {', '.join(MEDIA)} (got '{media}')")
    if incubation_time not in INCUBATION_TIMES:
        raise RunIngestError(f"incubation_time must be one of {', '.join(INCUBATION_TIMES)} (got '{incubation_time}')")
    if plate_reader not in PLATE_READERS:
        raise RunIngestError(f"plate_reader must be one of {', '.join(PLATE_READERS)} (got '{plate_reader}')")
    plate = _load_plate(db, plate_id)
    substrate = _load_substrate(db, substrate_id)
    if substrate is None and baseline_run_id is not None:
        raise RunIngestError("A run without a substrate is a baseline itself: it cannot be normalized against another run")
    if substrate is not None:  # the baseline is stored explicitly: the chosen one, else the plate's most recent no-ncAA run
        if baseline_run_id is None:
            automatic = find_automatic_baseline_run(db, plate_id=plate_id, media=media, incubation_time=incubation_time, run_date=run_date, plate_reader=plate_reader)
            if automatic is None:
                raise RunIngestError(
                    f"Plate '{plate.name}' has no no-ncAA run in {media} incubated {incubation_time} measured with the {plate_reader} on or before {run_date} to normalize "
                    "against: store one first (upload form: 'Upload a no-ncAA run now'), or choose another one"
                )
            baseline_run_id = automatic.id
        try:
            check_baseline_run(db, plate_id=plate_id, plate_reader=plate_reader, baseline_run_id=baseline_run_id)
        except BaselineError as exc:
            raise RunIngestError(str(exc)) from exc
    contents = _contents(file_bytes)  # kept for the copy in the data folder (the parser reads file_bytes)
    path_controls, wt_controls = _control_wells(plate, need_path_controls=plate_reader != VARIOSKAN)
    # only rows with constructs to measure need a path control and a wild type (the mirror keeps the rows)
    required_rows = {w.well[0] for w in plate.wells if w.role == "assigned_construct"}
    to_reader_well = _reader_well_mapping(plate, layout_mirrored)  # the mirror is its own inverse: also reader -> layout
    # the mirror swaps columns only, so the rows a control well serves are the same in the layout and on the reader
    parsed = _parse_export(
        file_bytes,
        plate_reader,
        {to_reader_well(well): rows for well, rows in path_controls.items()},
        {to_reader_well(well): rows for well, rows in wt_controls.items()},
        required_rows,
    )
    if not allow_unusual_path and parsed.path_length_cm_used is not None:  # a VarioSkan export has no path length to check
        _check_path_length(plate, parsed)

    run = _new_run(
        parsed,
        plate_id=plate_id,
        substrate=substrate,
        condition_label=condition_label,
        run_date=run_date,
        operator=operator,
        filename=filename,
        culture_volume_ul=culture_volume_ul,
        diluent_volume_ul=diluent_volume_ul,
        ncaa_concentration_mm=ncaa_concentration_mm,
        media=media,
        incubation_time=incubation_time,
        plate_reader=plate_reader,
        baseline_run_id=baseline_run_id,
    )
    db.add(run)
    db.flush()

    wells_measured = _store_measurements(
        db, run, plate, parsed, to_layout_well=to_reader_well, include_in_analysis=include_in_analysis
    )
    update_run_baseline(db, run)  # nothing for a run without a substrate; no other run changes with a new baseline
    store_run_file(db, run, plate, substrate, layout_mirrored, contents)  # last: removed again if the transaction is rolled back

    if commit:
        db.commit()
        db.refresh(run)
    else:
        db.flush()
    return RunIngestResult(
        run=run,
        wells_measured=wells_measured,
        path_before_cm=parsed.path_before_cm,
        path_after_cm=parsed.path_after_cm,
        path_used_by_row_cm=parsed.path_used_by_row_cm,
        wt_by_row=parsed.wt_by_row,
    )


# ---------------------------------------------------------------------------
# what the upload refers to
# ---------------------------------------------------------------------------


def _contents(file_bytes) -> bytes:
    """The bytes of an uploaded file (a BytesIO or any seekable file object), leaving its position as it was."""
    if hasattr(file_bytes, "getvalue"):
        return file_bytes.getvalue()
    position = file_bytes.tell()
    file_bytes.seek(0)
    try:
        return file_bytes.read()
    finally:
        file_bytes.seek(position)


def _load_plate(db: Session, plate_id: int) -> Plate:
    plate = db.get(Plate, plate_id)
    if plate is None:
        raise RunIngestError(f"Plate {plate_id} not found")
    return plate


def _load_substrate(db: Session, substrate_id: int | None) -> Substrate | None:
    if substrate_id is None:
        return None
    substrate = db.get(Substrate, substrate_id)
    if substrate is None:
        raise RunIngestError(f"Substrate {substrate_id} not found")
    return substrate


def _control_wells(plate: Plate, *, need_path_controls: bool = True) -> tuple[ControlWells, ControlWells]:
    """The plate's path-control wells and its wild-type control wells (layout positions), each with the plate rows
    it serves (None = every row). A plate without path-control wells is an error only when they are needed (not for a VarioSkan export)."""
    controls: dict[str, dict[str, frozenset[str] | None]] = {"path_control": {}, "wt_control": {}}
    for well in plate.wells:
        if well.role not in controls:
            continue
        try:
            controls[well.role][well.well] = parse_control_rows(well.control_rows)
        except PlateReaderParseError as exc:
            raise RunIngestError(f"Plate '{plate.name}', well {well.well}: {exc}") from exc
    if need_path_controls and not controls["path_control"]:
        raise RunIngestError(f"Plate '{plate.name}' has no path-control wells defined")
    if not controls["wt_control"]:
        raise RunIngestError(f"Plate '{plate.name}' has no wt_control well defined")
    return controls["path_control"], controls["wt_control"]


def _reader_well_mapping(plate: Plate, layout_mirrored: bool) -> Callable[[str], str]:
    if layout_mirrored and plate.format != 96:
        raise RunIngestError("Mirrored layouts are only supported for 96-well plates")
    return mirror_well if layout_mirrored else (lambda well: well)


def _parse_export(
    file_bytes, plate_reader: str, path_control_wells: ControlWells, wt_control_wells: ControlWells, required_rows: set[str]
) -> PlateReaderRun:
    try:
        return parse_export(
            file_bytes,
            plate_reader,
            path_control_wells=path_control_wells,
            wt_control_wells=wt_control_wells,
            required_rows=required_rows,
        )
    except PlateReaderParseError as exc:
        raise RunIngestError(str(exc)) from exc


def _check_path_length(plate: Plate, parsed: PlateReaderRun) -> None:
    """Refuse an export whose path length (from the path-control wells) is not what a 96-well plate gives."""
    if plate.format != 96:
        return
    # what a 96-well plate with about 200 ul per well measures: the runs stored so far 0.41-0.57 cm, a path-control row without water 0.016-0.020 cm
    low, high = get("runs.path_length_min_cm"), get("runs.path_length_max_cm")
    lengths = {"before the run": parsed.path_before_cm, "after the run": parsed.path_after_cm}
    lengths.update({f"row {row}": length for row, length in parsed.path_used_by_row_cm.items()})
    unusual = {label: length for label, length in lengths.items() if not low <= length <= high}
    if not unusual:
        return
    shown = ", ".join(f"{label} {length:.3f} cm" for label, length in list(unusual.items())[:4])
    raise RunIngestError(
        f"The path length measured with the path-control wells of '{plate.name}' is outside {low:g}-{high:g} cm ({shown}); a 96-well "
        "plate with about 200 ul per well gives 0.4-0.6 cm. The path-control wells probably held no water (A977 - A900 close to 0), so "
        "the OD600/1 cm and GFP/OD600 values of this run would be wrong (the activity relative to the WT would not). Check what was in "
        "the wells and the plate's path-control wells; to store the run as measured anyway, allow an unusual path length "
        "(upload form: the checkbox; API: allow_unusual_path; folder importer: --allow-unusual-path)."
    )


# ---------------------------------------------------------------------------
# what is stored
# ---------------------------------------------------------------------------


def _new_run(
    parsed: PlateReaderRun,
    *,
    plate_id: int,
    substrate: Substrate | None,
    condition_label: str,
    run_date: str,
    operator: str | None,
    filename: str | None,
    culture_volume_ul: float | None,
    diluent_volume_ul: float | None,
    ncaa_concentration_mm: float | None,
    media: str,
    incubation_time: str,
    plate_reader: str,
    baseline_run_id: int | None = None,
) -> Run:
    return Run(
        plate_id=plate_id,
        substrate_id=substrate.id if substrate is not None else None,
        condition_label=condition_label,
        run_date=run_date,
        operator=operator or None,
        source_filename=filename,
        path_length_cm_used=parsed.path_length_cm_used,
        wt_gfp_per_od600_1cm=parsed.wt_gfp_per_od600_1cm,
        culture_volume_ul=culture_volume_ul,
        diluent_volume_ul=diluent_volume_ul,
        dilution_factor=_dilution_factor(culture_volume_ul, diluent_volume_ul),
        ncaa_concentration_mm=ncaa_concentration_mm if substrate is not None else None,
        media=media,
        incubation_time=incubation_time,
        plate_reader=plate_reader,
        baseline_run_id=baseline_run_id,
        shaking_between_reads_s=(
            int(parsed.shaking_between_reads_s) if parsed.shaking_between_reads_s is not None else None
        ),
        planned_repeated_reads_n=parsed.reads_per_well,
        notes=None if parsed.od_normalized else NOT_OD_NORMALIZED_NOTE,
    )


def _dilution_factor(culture_volume_ul: float | None, diluent_volume_ul: float | None) -> float | None:
    if culture_volume_ul is None or diluent_volume_ul is None or culture_volume_ul <= 0:
        return None
    return (culture_volume_ul + diluent_volume_ul) / culture_volume_ul


def _store_measurements(
    db: Session, run: Run, plate: Plate, parsed: PlateReaderRun, to_layout_well: Callable[[str], str],
    include_in_analysis: bool = True,
) -> int:
    """One measurement per reader well that has a layout well; returns how many were stored."""
    plate_wells = {w.well: w for w in plate.wells}
    stored = 0
    for reader_well, result in parsed.wells.items():
        plate_well = plate_wells.get(to_layout_well(reader_well))
        if plate_well is None:
            continue
        db.add(_measurement(run, plate_well, result, include_in_analysis))
        stored += 1
    return stored


def _measurement(run: Run, plate_well: PlateWell, result: WellResult, include_in_analysis: bool) -> WellMeasurement:
    measurement = WellMeasurement(
        run_id=run.id,
        plate_well_id=plate_well.id,
        valid_gfp_reads_n=result.valid_gfp_reads_n,
        valid_od600_reads_n=result.valid_od600_reads_n,
        gfp_partially_saturated=1 if result.gfp_partially_saturated else 0,
        gfp_mean_rfu=result.gfp_mean_rfu,
        gfp_sd_rfu=result.gfp_sd_rfu,
        od600_mean=result.od600_mean,
        od600_sd=result.od600_sd,
        od600_1cm=result.od600_1cm,
        gfp_per_od600_1cm=result.gfp_per_od600_1cm,
        relative_to_wt=result.relative_to_wt,
        a977_before=result.a977_before,
        a900_before=result.a900_before,
        a977_after=result.a977_after,
        a900_after=result.a900_after,
        in_analysis_set=(
            1 if include_in_analysis and plate_well.role == "assigned_construct" and result.valid_gfp_reads_n > 0 else 0
        ),
    )
    measurement.reads.append(WellRead(read_kind="gfp", values=result.gfp_reads, over_flags=result.gfp_over_flags))
    if result.od600_reads:  # none for a run without absorbance
        measurement.reads.append(
            WellRead(read_kind="od600", values=result.od600_reads, over_flags=[False] * len(result.od600_reads))
        )
    return measurement
