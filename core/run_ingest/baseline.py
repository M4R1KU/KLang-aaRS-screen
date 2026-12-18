"""Activity of a run relative to the plate's no-ncAA run: `WellMeasurement.relative_to_no_ncaa` (fold change) and
`relative_to_wt_minus_no_ncaa` (difference).

For each well of a run, the activity relative to the sfGFP WT (`relative_to_wt`) divided by (and minus) the same well's
activity in the run's baseline run: the no-ncAA run stored in `Run.baseline_run_id`. Every run with a substrate has one, and a run without a
substrate has none (the two columns are both set or both empty; only runs stored before the column existed on a plate without
a no-ncAA run have none, and the run page lets you pick one once it exists). It is set when the run is stored, from the choice made in the upload form, the folder
importer or the API; when none is given, `find_automatic_baseline_run` picks the most recent run of the same plate, medium (`Run.media`), incubation time (`Run.incubation_time`) and plate
reader without a substrate that is not dated after the run (ties on the date: the later-stored run), and storing the run is refused
when there is none. A chosen run has to be a no-ncAA run of the same plate that the same plate reader measured (`check_baseline_run`).
Both values are already normalised to the WT of their own run, so the ratio is the fold change over the background without ncAA and the difference
is what the ncAA adds, in units of the WT; run-to-run differences of the plate reader cancel in both. The values are None when the run has no
baseline, or the well has no activity in either run; the ratio is also None when the baseline activity is not positive (the difference is still defined then).

The values depend on a second run, so they are recalculated when the baseline is chosen (`set_run_baseline`); a new no-ncAA run changes no other run.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.models import Run, WellMeasurement

NO_NCAA_LABEL = "no ncAA"  # the condition label of a run without a substrate made by the importer and the upload form


class BaselineError(ValueError):
    """The run chosen as a baseline cannot be one (not found, not a no-ncAA run, another plate or another plate reader)."""


def check_baseline_run(db: Session, *, plate_id: int, plate_reader: str, baseline_run_id: int, run_id: int | None = None) -> Run:
    """The run `baseline_run_id` if it can be the baseline of a run on `plate_id` that `plate_reader` measured: a run without a
    substrate, of the same plate (the same layout wells), measured by the same plate reader (a Spark and a VarioSkan run are not
    comparable); the medium and the incubation time may differ (a chosen baseline is the user's decision; the folder importer asks for the same medium and incubation time).
    `run_id` is the run that gets it (a run is not its own baseline). Raises BaselineError."""
    baseline = db.get(Run, baseline_run_id)
    if baseline is None:
        raise BaselineError(f"Run {baseline_run_id} not found (the run to normalize against)")
    if run_id is not None and baseline.id == run_id:
        raise BaselineError("A run cannot be normalized against itself")
    where = f"Run {baseline.id} ({baseline.plate.name}, {baseline.condition_label}, {baseline.run_date})"
    if baseline.substrate_id is not None:
        raise BaselineError(f"{where} is not a no-ncAA run: it has a substrate")
    if baseline.plate_id != plate_id:
        raise BaselineError(f"{where} is on another plate than the run to normalize: the two have to be the same plate")
    if baseline.plate_reader != plate_reader:
        raise BaselineError(
            f"{where} was measured with the {baseline.plate_reader}, the run to normalize with the {plate_reader}: "
            "the two readers are not comparable, so a no-ncAA run of the same reader is needed"
        )
    return baseline


def baseline_candidates(db: Session, run: Run) -> list[Run]:
    """The runs `run` can be normalized against: the no-ncAA runs of its plate that the same plate reader measured, newest first
    (empty for a no-ncAA run)."""
    if run.substrate_id is None:
        return []
    return list(
        db.scalars(
            select(Run)
            .where(Run.plate_id == run.plate_id, Run.plate_reader == run.plate_reader, Run.substrate_id.is_(None), Run.id != run.id)
            .order_by(Run.run_date.desc(), Run.id.desc())
        )
    )


def find_baseline_run(db: Session, run: Run) -> Run | None:
    """The run `run` is normalized against (its `baseline_run_id`); None for a no-ncAA run and for a run without one."""
    if run.substrate_id is None or run.baseline_run_id is None:
        return None
    return db.get(Run, run.baseline_run_id)


def find_automatic_baseline_run(db: Session, *, plate_id: int, media: str, incubation_time: str, run_date: str, plate_reader: str) -> Run | None:
    """The no-ncAA run a new run on `plate_id` is normalized against when none is chosen: the most recent run of the plate in the same medium
    and with the same incubation time that the same plate reader measured and that is not newer than `run_date`; None when there is none."""
    return db.scalars(
        select(Run)
        .where(
            Run.plate_id == plate_id,
            Run.media == media,
            Run.incubation_time == incubation_time,
            Run.plate_reader == plate_reader,
            Run.substrate_id.is_(None),
            Run.run_date <= run_date,
        )
        .order_by(Run.run_date.desc(), Run.id.desc())
        .limit(1)
    ).first()


def relative_to_baseline(activity: float | None, baseline_activity: float | None) -> float | None:
    """Fold change of one well over the baseline run; None when either activity is missing or the baseline is not positive."""
    if activity is None or baseline_activity is None or baseline_activity <= 0:
        return None
    return activity / baseline_activity


def difference_to_baseline(activity: float | None, baseline_activity: float | None) -> float | None:
    """What one well has over the baseline run (activity minus baseline); None when either activity is missing."""
    if activity is None or baseline_activity is None:
        return None
    return activity - baseline_activity


def update_run_baseline(db: Session, run: Run) -> int:
    """Set `relative_to_no_ncaa` and `relative_to_wt_minus_no_ncaa` on every measurement of `run` (None where they cannot
    be calculated); returns how many measurements now hold a fold change. Flushes, does not commit."""
    baseline = find_baseline_run(db, run)
    baseline_activity: dict[int, float | None] = {}
    if baseline is not None:
        baseline_activity = dict(
            db.execute(
                select(WellMeasurement.plate_well_id, WellMeasurement.relative_to_wt).where(
                    WellMeasurement.run_id == baseline.id
                )
            ).all()
        )
    measurements = db.scalars(select(WellMeasurement).where(WellMeasurement.run_id == run.id)).all()
    with_value = 0
    for measurement in measurements:
        baseline_value = baseline_activity.get(measurement.plate_well_id)
        value = relative_to_baseline(measurement.relative_to_wt, baseline_value)
        measurement.relative_to_no_ncaa = value
        measurement.relative_to_wt_minus_no_ncaa = difference_to_baseline(measurement.relative_to_wt, baseline_value)
        with_value += value is not None
    db.flush()
    return with_value


def update_plate_baselines(db: Session, plate_id: int) -> int:
    """Recalculate both baseline columns for every run of a plate (for tools: a column added later, a repaired baseline measurement);
    returns how many measurements hold a value. Flushes, does not commit."""
    runs = db.scalars(select(Run).where(Run.plate_id == plate_id).order_by(Run.run_date, Run.id)).all()
    return sum(update_run_baseline(db, run) for run in runs)


def set_run_baseline(db: Session, run: Run, baseline_run_id: int) -> int:
    """Choose the no-ncAA run `run` is normalized against, after `check_baseline_run`, and recalculate the run's values; returns how many
    measurements now hold a fold change. Flushes, does not commit. Raises BaselineError (also for a no-ncAA run, which has no baseline)."""
    if run.substrate_id is None:
        raise BaselineError("A no-ncAA run is itself a baseline and is not normalized against another run")
    if baseline_run_id is None:
        raise BaselineError("A run with a substrate always has a no-ncAA run to normalize against: choose one")
    check_baseline_run(db, plate_id=run.plate_id, plate_reader=run.plate_reader, baseline_run_id=baseline_run_id, run_id=run.id)
    run.baseline_run_id = baseline_run_id
    return update_run_baseline(db, run)
