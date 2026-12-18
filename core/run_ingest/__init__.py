"""Storing plate-reader uploads as runs.

    ingest.py    ingest_plate_reader_run: parse the export (of the Spark or the VarioSkan, core/plate_reader.py), store the run and its well measurements
    baseline.py  the activity of a run relative to its stored no-ncAA run (Run.baseline_run_id; WellMeasurement.relative_to_no_ncaa)
    incubation.py the incubation time of a run (two brackets, "16-32 h" by default, "32-54 h")
    files.py     the copy of a run's xlsx in the data folder under a full name (Run.stored_filename)
    media.py     the growth media a run can have ("14 aa AI" by default, "2xYT", "TB") and their spelling in folder names
"""

from core.plate_reader import DEFAULT_PLATE_READER, PLATE_READERS
from core.run_ingest.baseline import (
    NO_NCAA_LABEL,
    BaselineError,
    baseline_candidates,
    check_baseline_run,
    find_automatic_baseline_run,
    find_baseline_run,
    set_run_baseline,
    update_plate_baselines,
    update_run_baseline,
)
from core.run_ingest.ingest import RunIngestError, RunIngestResult, ingest_plate_reader_run, mirror_well
from core.run_ingest.incubation import DEFAULT_INCUBATION, INCUBATION_TIMES, incubation_from_hours
from core.run_ingest.media import DEFAULT_MEDIA, MEDIA, media_from_token

__all__ = [
    "DEFAULT_INCUBATION",
    "DEFAULT_MEDIA",
    "DEFAULT_PLATE_READER",
    "INCUBATION_TIMES",
    "MEDIA",
    "NO_NCAA_LABEL",
    "PLATE_READERS",
    "BaselineError",
    "RunIngestError",
    "RunIngestResult",
    "baseline_candidates",
    "check_baseline_run",
    "find_automatic_baseline_run",
    "find_baseline_run",
    "ingest_plate_reader_run",
    "incubation_from_hours",
    "media_from_token",
    "mirror_well",
    "set_run_baseline",
    "update_plate_baselines",
    "update_run_baseline",
]
