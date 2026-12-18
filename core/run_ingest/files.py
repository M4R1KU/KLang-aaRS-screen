"""The copy of a run's plate-reader xlsx in the data folder, under a name that says what the run is.

The plate reader names its exports after the run folder (Spark: ``DS aaRS screen (Modified)_<date>_<time>.xlsx``) or after whatever the user typed (VarioSkan); that
name stays in ``Run.source_filename``. The copy is made when the run is stored, by the upload form, the API and the folder importer alike (they all go through
``ingest_plate_reader_run``), in ``platereader_files/`` of the data folder (``core.paths.platereader_files_dir``), and its name is stored in ``Run.stored_filename``:

    <date>_<operator>_<plate>[_Mirrored]_<ncAA | no_ncAA>[_<n>mM]_<medium>_<incubation>_<plate reader>_run<id>.xlsx

    20261008_MK_Amp1_Mirrored_BocK_2mM_14-aa-AI_16-32h_Spark_run1.xlsx

The date leads so that a folder listing is in time order; the operator is left out when none is known, the concentration when there is no ncAA; ``Mirrored`` is
written when the plate was pipetted left-right mirrored (the run itself does not store that: the folder name or the upload form is where it is known); the run id
makes every name unique. The medium is spelled as in a run folder name (``14-aa-AI``, ``2xYT``, ``TB``), the incubation time without its space.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.orm import Session

from core.models import Plate, Run, Substrate
from core.paths import platereader_files_dir, safe_join
from core.run_ingest.media import FILENAME_TOKENS

NO_NCAA_NAME = "no_ncAA"  # the ncAA of a run without a substrate, as in a run folder name
_MEDIA_TOKEN = {media: token for token, media in FILENAME_TOKENS.items()}
_PENDING = "pending_run_files"  # Session.info: the files written in the open transaction


def _token(text: str) -> str:
    """`text` as one part of a file name: letters, digits and . _ + - stay, every other run of characters (space, '/', ...) becomes one '-'."""
    return re.sub(r"-{2,}", "-", re.sub(r"[^A-Za-z0-9._+-]", "-", text.strip())).strip("-.")


def run_file_name(
    *,
    run_id: int,
    run_date: str,
    operator: str | None,
    plate: str,
    mirrored: bool,
    ncaa: str | None,
    concentration_mm: float | None,
    media: str,
    incubation_time: str,
    plate_reader: str,
) -> str:
    """The name of a run's xlsx copy (see the module's docstring). `plate` is the plate's abbreviation or name, `ncaa` the substrate's abbreviation (None = no substrate)."""
    parts = [
        run_date.replace("-", ""),
        _token(operator) if operator else None,
        _token(plate),
        "Mirrored" if mirrored else None,
        _token(ncaa) if ncaa else NO_NCAA_NAME,
        f"{concentration_mm:g}mM" if ncaa and concentration_mm else None,
        _MEDIA_TOKEN.get(media) or _token(media),
        _token(incubation_time.replace(" ", "")),
        _token(plate_reader),
        f"run{run_id}",
    ]
    return "_".join(p for p in parts if p) + ".xlsx"


def name_of_run(run: Run, plate: Plate, substrate: Substrate | None, mirrored: bool) -> str:
    """`run_file_name` for a stored run (its id has to be set: flush first)."""
    return run_file_name(
        run_id=run.id,
        run_date=run.run_date,
        operator=run.operator,
        plate=plate.abbreviation or plate.name,
        mirrored=mirrored,
        ncaa=substrate.label if substrate is not None else None,  # the abbreviation, else the full name
        concentration_mm=run.ncaa_concentration_mm,
        media=run.media,
        incubation_time=run.incubation_time,
        plate_reader=run.plate_reader,
    )


def store_run_file(db: Session, run: Run, plate: Plate, substrate: Substrate | None, mirrored: bool, contents: bytes) -> Path:
    """Write the xlsx copy of `run` (flushed: it has its id) and set `Run.stored_filename`. The file is written now, so a data folder that cannot be written fails before
    the commit; if the transaction is rolled back instead, the file is removed again."""
    name = name_of_run(run, plate, substrate, mirrored)
    folder = platereader_files_dir()
    path = safe_join(folder, name, what="plate-reader file")
    folder.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    partial.write_bytes(contents)
    os.replace(partial, path)
    run.stored_filename = name
    if _PENDING not in db.info:
        db.info[_PENDING] = []
        event.listen(db, "after_commit", _forget_files)
        event.listen(db, "after_rollback", _remove_files)
    db.info[_PENDING].append(path)
    return path


def _forget_files(db: Session) -> None:
    db.info[_PENDING] = []


def _remove_files(db: Session) -> None:
    for path in db.info.get(_PENDING, []):
        try:
            path.unlink(missing_ok=True)
        except OSError:  # a copy that stays is harmless: the next run with this id writes over it
            pass
    db.info[_PENDING] = []
