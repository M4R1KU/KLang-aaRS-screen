#!/usr/bin/env python3
"""ONE-OFF: copy the plate-reader xlsx of the runs stored before the copies existed into platereader_files/ of the data folder under their full names.

A run stored now gets its copy (and ``Run.stored_filename``) when it is stored (core/run_ingest/files.py); the runs before have the name the plate reader gave the file
(``Run.source_filename``) and nothing else. For every run without a ``stored_filename`` this finds the file by that name in the source folders, copies it to
``platereader_files/<full name>`` (checked byte for byte) and stores the name. Where the files are is not in the database, so the source folders are given:

    python scripts/backfill_platereader_files.py [--source DIR ...] [--mirrored-run ID ...] [--report CSV] [--apply] [--no-backup]

* ``--source DIR`` (repeatable; default ``inputs/`` of the project): searched recursively, in the order given; a run takes its file from the first folder that has one of that
  name. Several copies of the name in that folder are fine when they are the same bytes (the plate reader's ``VarioSkanLux Data`` and a hand-made copy of it); copies that differ
  are ambiguous and the run is left alone. Typical: ``--source inputs --source /path/to/Platereaders``.
* ``Mirrored`` (the plate was pipetted left-right mirrored) is not stored on a run. It is read from the name of the run folder the file was found in
  (``.../DS_MK aaRS screen Amp1_Mirrored_BocK_.../Export/xlsx/file.xlsx``). A file that is not in such a folder gives no answer: the run is named as not mirrored and listed
  at the end, and ``--mirrored-run ID`` (repeatable) says which of those were mirrored.
* Without ``--apply`` nothing is copied or written (a dry run that lists what would happen). With ``--apply`` the database is first copied to ``backups/`` of the user folder
  (``--no-backup`` to skip), the files are copied, and the names are stored in one transaction. Re-running is safe: runs that have a name are skipped, and a file that is
  already in place with the same bytes is not copied again; a different file under the name of a run is a conflict and is left alone.
* ``--report CSV`` writes one line per run without a name: the run, the file found, the new name, how ``Mirrored`` was decided, what happened.

The data folder is the one of the settings (``AARS_DATA_DIR``; ``AARS_DB_PATH`` / ``AARS_PLATEREADER_FILES_DIR`` move the database / the copies).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import _bootstrap  # noqa: F401  (puts the project root on sys.path)

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from core.db import engine
from core.importers.platereader_runs import FolderNameError, parse_folder_name
from core.models import Run
from core.paths import PROJECT_ROOT, backups_dir, db_path, platereader_files_dir, safe_join
from core.run_ingest.files import name_of_run

PREFERRED_FOLDER = "VarioSkanLux Data"  # the plate reader's own folder: which of several identical copies is named in the report


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def index_folder(root: Path) -> dict[str, list[Path]]:
    """Every file below `root` by lower-cased name."""
    found: dict[str, list[Path]] = {}
    for folder, _dirs, files in os.walk(root):
        for name in files:
            found.setdefault(name.lower(), []).append(Path(folder) / name)
    return found


def folder_mirrored(path: Path) -> bool | None:
    """Whether the run folder above `path` (named like the importer's folders) says Mirrored; None when no folder above it is a run folder."""
    for parent in path.parents:
        try:
            return parse_folder_name(parent).mirrored
        except FolderNameError:
            continue
    return None


@dataclass
class Row:
    run: Run
    source: Path | None = None
    new_name: str = ""
    mirrored: bool = False
    basis: str = ""  # how Mirrored was decided: "run folder", "--mirrored-run" or "unknown (not mirrored)"
    status: str = ""  # "copied" | "in place" | "would copy" | "would store" | "no file" | "ambiguous" | "conflict"
    detail: str = ""


@dataclass
class Plan:
    rows: list[Row] = field(default_factory=list)

    def of(self, *states: str) -> list[Row]:
        return [r for r in self.rows if r.status in states]


def plan(session: Session, sources: list[Path], mirrored_runs: set[int]) -> Plan:
    indexes = [(source, index_folder(source)) for source in sources]
    result = Plan()
    target_dir = platereader_files_dir()
    for run in session.scalars(select(Run).where(Run.stored_filename.is_(None)).order_by(Run.id)):
        row = Row(run)
        result.rows.append(row)
        if not run.source_filename:
            row.status, row.detail = "no file", "the run has no source_filename"
            continue
        key = os.path.basename(run.source_filename).lower()
        hits: list[Path] = []
        for _source, index in indexes:
            hits = index.get(key, [])
            if hits:
                break
        if not hits:
            row.status, row.detail = "no file", f"'{run.source_filename}' is in none of the source folders"
            continue
        hits = sorted(hits, key=lambda p: (PREFERRED_FOLDER not in p.parts, str(p)))
        digests = {sha256(p) for p in hits}
        if len(digests) > 1:
            row.status, row.detail = "ambiguous", f"{len(hits)} files of that name with different contents: " + "; ".join(str(p) for p in hits)
            continue
        row.source = hits[0]
        known = next((m for m in (folder_mirrored(p) for p in hits) if m is not None), None)
        if run.id in mirrored_runs:
            row.mirrored, row.basis = True, "--mirrored-run"
        elif known is not None:
            row.mirrored, row.basis = known, "run folder"
        else:
            row.mirrored, row.basis = False, "unknown (not mirrored)"
        row.new_name = name_of_run(run, run.plate, run.substrate, row.mirrored)
        target = safe_join(target_dir, row.new_name, what="plate-reader file")
        if target.exists() and sha256(target) != next(iter(digests)):
            row.status, row.detail = "conflict", f"{target} exists with other contents"
        elif target.exists():
            row.status = "would store"  # the copy is in place already: only the name is missing in the database
        else:
            row.status = "would copy"
    return result


def apply(result: Plan) -> None:
    """Copy the files (each checked against its source); the caller commits the names."""
    target_dir = platereader_files_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    for row in result.of("would copy", "would store"):
        target = safe_join(target_dir, row.new_name, what="plate-reader file")
        if row.status == "would copy":
            partial = target.with_name(target.name + ".part")
            shutil.copyfile(row.source, partial)
            if sha256(partial) != sha256(row.source):
                partial.unlink(missing_ok=True)
                raise OSError(f"the copy of {row.source} to {target} differs from the source")
            os.replace(partial, target)
            row.status = "copied"
        else:
            row.status = "in place"
        row.run.stored_filename = row.new_name


def write_report(path: Path, result: Plan) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["run_id", "source_filename", "source_path", "stored_filename", "mirrored", "mirrored_basis", "status", "detail"])
        for r in result.rows:
            writer.writerow([r.run.id, r.run.source_filename, r.source or "", r.new_name, "yes" if r.mirrored else "no", r.basis, r.status, r.detail])


def alembic_head() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(Config(str(PROJECT_ROOT / "alembic.ini"))).get_current_head()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", action="append", type=Path, help="a folder to search for the files (repeatable, in order of preference; default inputs/ of the project)")
    parser.add_argument("--mirrored-run", action="append", type=int, default=[], metavar="ID", help="a run whose plate was mirrored but whose file is not in a run folder (repeatable)")
    parser.add_argument("--report", type=Path, help="write a CSV with one line per run")
    parser.add_argument("--apply", action="store_true", help="copy the files and store the names (without it: a dry run)")
    parser.add_argument("--no-backup", action="store_true", help="with --apply: do not copy the database to backups/ of the user folder first")
    args = parser.parse_args()

    sources = args.source or [PROJECT_ROOT / "inputs"]
    for source in sources:
        if not source.is_dir():
            sys.exit(f"error: the source folder {source} does not exist")
    path = db_path()
    print(f"Database: {path}\nCopies:   {platereader_files_dir()}\nSources:  {', '.join(str(s) for s in sources)}")
    print("Mode:     " + ("APPLY" if args.apply else "dry run (nothing is copied or written)") + "\n")

    con = sqlite3.connect(path)
    try:
        current = con.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    finally:
        con.close()
    if current != alembic_head() or "stored_filename" not in {c["name"] for c in inspect(engine).get_columns("run")}:
        sys.exit(f"error: the database is at revision {current}, the code expects {alembic_head()} (run.stored_filename): run 'alembic upgrade head' first (after a backup)")

    with Session(engine) as session:
        result = plan(session, sources, set(args.mirrored_run))
        if not result.rows:
            print("Every run has a stored_filename already: nothing to do.")
            return
        if args.apply:
            if not args.no_backup:
                backup = backups_dir() / f"{path.stem}-before-platereader-files-{datetime.now():%Y%m%d-%H%M%S}.db"
                backup.parent.mkdir(parents=True, exist_ok=True)
                source_con, target_con = sqlite3.connect(path), sqlite3.connect(backup)
                source_con.backup(target_con)
                source_con.close(), target_con.close()
                print(f"Backup:   {backup} ({backup.stat().st_size / 1e6:.0f} MB)\n")
            try:
                apply(result)
                session.commit()
            except Exception:
                session.rollback()  # the files already copied stay (harmless: a re-run finds them in place)
                raise
        counts: dict[str, int] = {}
        for r in result.rows:
            counts[r.status] = counts.get(r.status, 0) + 1
        print(f"{len(result.rows)} runs without a stored_filename: " + ", ".join(f"{n} {status}" for status, n in sorted(counts.items())))
        for r in result.of("no file", "ambiguous", "conflict"):
            print(f"  run {r.run.id:>4}  {r.status}: {r.detail}")
        unknown = [r for r in result.rows if r.basis.startswith("unknown")]
        if unknown:
            print(f"\nMirrored is not known for {len(unknown)} runs (their file is not in a run folder); they are named as not mirrored. If any of them were mirrored, "
                  "give their ids with --mirrored-run:\n  " + ", ".join(str(r.run.id) for r in unknown))
        if args.report:
            write_report(args.report, result)
            print(f"\nReport:   {args.report}")
        if not args.apply:
            print("\nDry run: nothing was copied or written. Run again with --apply to do it.")


if __name__ == "__main__":
    main()
