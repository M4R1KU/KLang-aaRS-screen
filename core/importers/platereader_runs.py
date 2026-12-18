"""Import plate-reader runs from the folders in inputs/platereader_outputs.

Each folder describes one run of a single plate; everything except the
measurements is read from the folder name:

    DS_MK aaRS screen Amp1_Mirrored_BocK_2xYT_20261008_102015
       ^^                ^^^^ ^^^^^^^^ ^^^^ ^^^^ ^^^^^^^^ ^^^^^^
       operator      plate  flag      ncAA media date     time

* operator: two letters straight after ``DS_``
* "aaRS screen" is ignored
* plate: ``Kan1`` / ``Kan2`` / ``Amp1``, optionally followed by ``Mirrored``
  (the plate was pipetted left-right mirrored; wells are reversed on ingest)
* concentration (optional): ``<number>mM`` between the plate (and ``Mirrored``) and the ncAA, e.g.
  ``Kan1_10mM_4-BrF`` or ``Kan1_Mirrored_10mM_4-BrF``; stored on the run (``Run.ncaa_concentration_mm``).
  Without it the run is at the 2 mM baseline.
* ncAA: substrate abbreviation, or ``no_ncAA`` for the no-substrate control
* media (optional): ``14-aa-AI``, ``2xYT`` or ``TB`` straight after the ncAA (case ignored); stored on the run (``Run.media``). Without it
  the run used the default, "14 aa AI". No other medium is accepted.
* incubation time (optional): ``<n>h`` after the ncAA (and the medium), e.g. ``Kan1_BocK_48h``: how long the cultures expressed with the ncAA; the hours fall into
  ``16-32 h`` or ``32-54 h`` (``Run.incubation_time``; 32 belongs to the second); without it the run has ``16-32 h``. Hours outside 16-54 fail the folder.
* date and time of the read (YYYYMMDD_HHMMSS)

A ncAA run is normalized against the no-ncAA run of its plate that lies in the same folder as the ncAA run: the ``no_ncAA`` folder of the
same plate, medium and incubation time with the latest date that is not after the ncAA run's (the later time on the same date). The no-ncAA folder is
imported first when it is not in the database yet; the choice is stored on the run (``Run.baseline_run_id``). A ncAA folder without such a
folder, or whose no-ncAA run another plate reader measured, fails with a message (nothing is stored for it).

The xlsx lives in ``<folder>/Export/xlsx`` and is a Spark export (stored as ``Run.plate_reader`` = "Spark"); a VarioSkan file is uploaded
with the upload form or the API, which ask for the plate reader. The xlsx is also copied to the data folder under a full name made
of what the folder name says (core.run_ingest.files, e.g. ``20261008_MK_Amp1_Mirrored_BocK_2mM_14-aa-AI_16-32h_Spark_run1.xlsx``). Re-running is safe: a run whose
plate, date and source file already exist is skipped.
"""

from __future__ import annotations

import datetime as dt
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.appsettings import get
from core.models import Plate, Run, Substrate
from core.plate_reader import SPARK
from core.run_ingest import (
    DEFAULT_INCUBATION,
    DEFAULT_MEDIA,
    NO_NCAA_LABEL,
    BaselineError,
    RunIngestError,
    check_baseline_run,
    incubation_from_hours,
    ingest_plate_reader_run,
    media_from_token,
)

NO_NCAA_TOKEN = "no_ncAA"

# Folder tokens that are not a substrate abbreviation (or one of its "/" aliases).
NCAA_TOKEN_ALIASES = {"F": "Phe"}

FOLDER_PATTERN = re.compile(
    r"^DS_(?P<operator>[A-Za-z]{2})\s+aaRS screen\s+"
    r"(?P<plate>[A-Za-z]+\d+)(?P<mods>(?:_(?:Mirrored|\d+(?:[.,]\d+)?\s?[mM]M))*)_"
    r"(?P<ncaa>.+?)(?:_(?P<media>(?i:14-aa-AI|2xYT|TB)))?(?:_(?P<hours>\d+(?:[.,]\d+)?)[hH])?_(?P<date>\d{8})_(?P<time>\d{6})$"
)


class FolderNameError(ValueError):
    """The folder name does not follow the expected pattern."""


@dataclass
class RunFolder:
    path: Path
    operator: str
    plate_token: str
    mirrored: bool
    ncaa_token: str
    run_date: str  # ISO YYYY-MM-DD
    concentration_mm: float | None = None  # from the name (e.g. 10mM); none = not given, the 2 mM baseline
    media: str = DEFAULT_MEDIA  # from the name (14-aa-AI, 2xYT or TB after the ncAA); not in the name = the default
    incubation_time: str = DEFAULT_INCUBATION  # from the name (<n>h after the ncAA / medium): the bracket of the hours; not in the name = the default

    @property
    def is_no_ncaa(self) -> bool:
        return self.ncaa_token == NO_NCAA_TOKEN

    @property
    def condition_label(self) -> str:
        return NO_NCAA_LABEL if self.is_no_ncaa else self.ncaa_token


@dataclass
class FolderImportResult:
    folder: str
    status: str  # "imported" | "skipped" | "failed"
    detail: str = ""


@dataclass
class ImportSummary:
    results: list[FolderImportResult] = field(default_factory=list)

    def count(self, status: str) -> int:
        return sum(1 for r in self.results if r.status == status)


def parse_folder_name(path: Path) -> RunFolder:
    match = FOLDER_PATTERN.match(path.name)
    if match is None:
        raise FolderNameError(f"folder name does not match 'DS_<operator> aaRS screen <plate>[_Mirrored]_<ncAA>[_<media>]_<date>_<time>'")
    try:
        run_date = dt.datetime.strptime(match["date"], "%Y%m%d").date().isoformat()
    except ValueError as exc:
        raise FolderNameError(f"invalid date '{match['date']}'") from exc
    modifiers = re.findall(r"_(Mirrored|[\d.,]+\s?[mM]M)", match["mods"])
    concentrations = [m for m in modifiers if m != "Mirrored"]
    if len(concentrations) > 1 or modifiers.count("Mirrored") > 1:
        raise FolderNameError("the plate name is followed by more than one concentration (or Mirrored flag)")
    concentration = None
    if concentrations:
        concentration = float(re.sub(r"\s?[mM]M$", "", concentrations[0]).replace(",", "."))
        if concentration <= 0:
            raise FolderNameError(f"invalid concentration '{concentrations[0]}'")
    incubation = DEFAULT_INCUBATION
    if match["hours"]:
        try:
            incubation = incubation_from_hours(float(match["hours"].replace(",", ".")))
        except ValueError as exc:
            raise FolderNameError(str(exc)) from exc
    return RunFolder(
        path=path,
        operator=match["operator"].upper(),
        plate_token=match["plate"],
        mirrored="Mirrored" in modifiers,
        ncaa_token=match["ncaa"],
        run_date=run_date,
        concentration_mm=concentration,
        media=media_from_token(match["media"]),
        incubation_time=incubation,
    )


def _plate_key(name: str) -> str:
    """'Kan plate 1' and 'Kan1' both become 'kan1'."""
    return re.sub(r"[\s_]+|plate", "", name.lower())


def _find_plate(session: Session, token: str) -> Plate:
    key = _plate_key(token)  # "Kan1" is the abbreviation of "Kan plate 1"; a plate without one is found by its name
    matches = [p for p in session.scalars(select(Plate)) if key in (_plate_key(p.abbreviation or ""), _plate_key(p.name))]
    if len(matches) != 1:
        raise RunIngestError(f"plate '{token}' matches {len(matches)} plates in the database")
    return matches[0]


def _find_substrate(session: Session, token: str) -> Substrate:
    wanted = NCAA_TOKEN_ALIASES.get(token, token).lower()

    def names(substrate: Substrate) -> set[str]:
        """The abbreviation, its "/" parts and the aliases of the substrate (substrate_alias), lower case."""
        found = {substrate.abbreviation or "", *(alias.alias for alias in substrate.aliases)}
        return {part.strip().lower() for text in found for part in text.split("/") if part.strip()}

    matches = [s for s in session.scalars(select(Substrate)) if wanted in names(s)]
    if len(matches) != 1:
        raise RunIngestError(f"ncAA '{token}' matches {len(matches)} substrates (by abbreviation or alias)")
    return matches[0]


def _find_xlsx(folder: Path) -> Path:
    files = sorted(p for p in (folder / "Export" / "xlsx").glob("*.xlsx") if not p.name.startswith("~$"))
    if len(files) != 1:
        raise RunIngestError(f"expected exactly one xlsx in Export/xlsx, found {len(files)}")
    return files[0]


def _folder_time(folder: Path) -> str:
    """The HHMMSS at the end of a run folder's name."""
    return folder.name.rsplit("_", 1)[-1]


def _find_control_folder(session: Session, folder: Path, info: RunFolder, plate: Plate) -> Path:
    """The no_ncAA folder next to `folder` that the ncAA run in it is normalized against: the same plate and medium, the latest date that is
    not after the run's (then the latest time). Raises RunIngestError when there is none."""
    found: list[tuple[str, str, Path]] = []
    for other in folder.parent.iterdir():
        if not other.is_dir() or other == folder:
            continue
        try:
            other_info = parse_folder_name(other)
            if not other_info.is_no_ncaa or other_info.media != info.media or other_info.incubation_time != info.incubation_time or other_info.run_date > info.run_date:
                continue
            if _find_plate(session, other_info.plate_token).id != plate.id:
                continue
        except (FolderNameError, RunIngestError):  # not a run folder, or one of another plate
            continue
        found.append((other_info.run_date, _folder_time(other), other))
    if not found:
        raise RunIngestError(
            f"no no_ncAA folder of {plate.name} in {info.media}, incubated {info.incubation_time}, dated on or before {info.run_date} next to this folder in {folder.parent}: "
            "a ncAA run is normalized against a no-ncAA run of the same plate, medium and incubation time, which has to be in the same folder as the ncAA runs"
        )
    return max(found)[2]


def _stored_run_id(session: Session, folder: Path, plate: Plate, run_date: str) -> int | None:
    """The id of the run stored from `folder`'s xlsx (the same plate, date and file name), or None."""
    return session.scalar(
        select(Run.id).where(Run.plate_id == plate.id, Run.run_date == run_date, Run.source_filename == _find_xlsx(folder).name)
    )


def import_run_folder(session: Session, folder: Path, *, dry_run: bool = False, allow_unusual_path: bool = False) -> FolderImportResult:
    """Import one run folder. With `dry_run`, resolve everything but store nothing (the xlsx is not read, so an unusual path length shows only
    in the real import, as a failed folder). `allow_unusual_path` stores a run whose path length is outside the usual range."""
    try:
        info = parse_folder_name(folder)
        plate = _find_plate(session, info.plate_token)
        substrate = None if info.is_no_ncaa else _find_substrate(session, info.ncaa_token)
        xlsx = _find_xlsx(folder)

        already = session.scalar(
            select(Run.id).where(
                Run.plate_id == plate.id,
                Run.run_date == info.run_date,
                Run.source_filename == xlsx.name,
            )
        )
        if already is not None:
            return FolderImportResult(folder.name, "skipped", f"already imported as run {already}")

        control_folder = None
        if substrate is not None:  # a no-ncAA run is a baseline itself
            control_folder = _find_control_folder(session, folder, info, plate)

        mirror_note = ", mirrored" if info.mirrored else ""
        concentration = None if substrate is None else (info.concentration_mm or get("runs.default_ncaa_concentration_mm"))
        stock_note = "" if substrate is None else f", {concentration:g} mM"
        control_note = "" if control_folder is None else f", normalized against {control_folder.name}"
        description = f"{plate.name}{mirror_note}, {info.condition_label}, {info.media}, {info.incubation_time}, {info.run_date}{stock_note}{control_note}"
        if dry_run:
            return FolderImportResult(folder.name, "imported", f"would import: {description}")

        baseline_run_id = None
        if control_folder is not None:
            control_info = parse_folder_name(control_folder)
            baseline_run_id = _stored_run_id(session, control_folder, plate, control_info.run_date)
            if baseline_run_id is None:  # the no-ncAA run first
                control_result = import_run_folder(session, control_folder, allow_unusual_path=allow_unusual_path)
                if control_result.status == "failed":
                    raise RunIngestError(f"its no-ncAA folder {control_folder.name} could not be imported: {control_result.detail}")
                baseline_run_id = _stored_run_id(session, control_folder, plate, control_info.run_date)
            try:
                check_baseline_run(session, plate_id=plate.id, plate_reader=SPARK, baseline_run_id=baseline_run_id)
            except BaselineError as exc:
                raise RunIngestError(f"its no-ncAA folder {control_folder.name}: {exc}") from exc

        result = ingest_plate_reader_run(
            session,
            plate_id=plate.id,
            substrate_id=substrate.id if substrate else None,
            condition_label=info.condition_label,
            run_date=info.run_date,
            operator=info.operator,
            culture_volume_ul=100,
            diluent_volume_ul=100,
            ncaa_concentration_mm=concentration,
            media=info.media,
            incubation_time=info.incubation_time,
            plate_reader=SPARK,
            filename=xlsx.name,
            file_bytes=io.BytesIO(xlsx.read_bytes()),
            layout_mirrored=info.mirrored,
            allow_unusual_path=allow_unusual_path,
            baseline_run_id=baseline_run_id,
        )
        return FolderImportResult(
            folder.name, "imported", f"run {result.run.id}: {description}, {result.wells_measured} wells"
        )
    except (FolderNameError, RunIngestError) as exc:
        session.rollback()
        return FolderImportResult(folder.name, "failed", str(exc))


def import_platereader_runs(session: Session, root: Path, *, dry_run: bool = False, allow_unusual_path: bool = False) -> ImportSummary:
    """Import every run folder directly below `root`: the no_ncAA folders first (a ncAA run needs its no-ncAA run), each group oldest first."""
    folders = sorted(
        (p for p in root.iterdir() if p.is_dir()),
        key=lambda p: (f"_{NO_NCAA_TOKEN}_" not in p.name, p.name.rsplit("_", 2)[-2:], p.name),
    )
    summary = ImportSummary()
    for folder in folders:
        summary.results.append(import_run_folder(session, folder, dry_run=dry_run, allow_unusual_path=allow_unusual_path))
    return summary
