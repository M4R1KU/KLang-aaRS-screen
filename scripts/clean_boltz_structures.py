#!/usr/bin/env python3
"""Clean up the Boltz structure store and report what the database has no file for (see core/boltz/structure_store.py).

Removes the structure files (.cif / .cif.gz) in the structure store (data/boltz_structures/) that no structure of the database points to,
and the folders that are empty afterwards. Files that are not structure files are left alone and listed. The database is only read.
It then reports every prediction that has a structure without a file in the store (copy those with
``scripts/import_boltz_results.py --mode=structures-only``) and every prediction without any structure row. Refuses to remove anything when
the database holds no structures at all (wrong database?).

Usage:
    python scripts/clean_boltz_structures.py [--dry-run] [--structure-dir DIR] [--list-limit N]

--dry-run only reports what would be removed. --list-limit: lines printed per list (default 40; 0 = all). AARS_DB_PATH /
AARS_BOLTZ_STRUCTURE_DIR point the script at another database / structure store.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import _bootstrap  # noqa: F401  (puts the project root on sys.path)

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from core.boltz.structure_store import StoreReport, StructureStoreError, clean_store
from core.db import engine
from core.paths import PathError, boltz_structure_dir, data_dir, resolve_user_path


def megabytes(size: int) -> str:
    return f"{size / 1e6:,.1f} MB"


def print_limited(lines: list[str], limit: int) -> None:
    shown = lines if limit <= 0 else lines[:limit]
    for line in shown:
        print(f"  {line}")
    if len(shown) < len(lines):
        print(f"  ... and {len(lines) - len(shown)} more (--list-limit 0 lists all)")


def folder_of(relative: str) -> str:
    return relative.rsplit("/", 1)[0] if "/" in relative else "(store root)"


def print_report(report: StoreReport, *, dry_run: bool, limit: int) -> None:
    print(f"Structure store {report.store}: {report.files} structure file(s); the database has {report.structures} structure(s) of {report.predictions} prediction(s).")

    verb = "would be removed" if dry_run else "removed"
    if report.orphans:
        print(f"\n{len(report.orphans)} file(s) without a structure in the database ({megabytes(report.orphan_bytes)}), by folder:")
        per_folder = Counter(folder_of(path) for path in report.orphans)
        print_limited([f"{folder}: {count}" for folder, count in sorted(per_folder.items())], limit)
        if dry_run:
            print(f"Dry run: {len(report.orphans)} file(s) {verb}.")
        else:
            print(f"{report.removed} file(s) {verb} ({megabytes(report.bytes_freed)} freed), {report.folders_removed} empty folder(s) removed.")
        for line in report.not_removed:
            print(f"  NOT removed: {line}")
    else:
        print("\nNo file without a structure in the database.")
    if report.other_files:
        print(f"\n{len(report.other_files)} other file(s) in the store (not structure files; left alone):")
        print_limited(report.other_files, limit)

    print()
    if report.missing:
        jobs = len({(m.campaign, m.job) for m in report.missing})
        print(f"{len(report.missing)} prediction(s) in {jobs} job(s) with a structure that has no file in the store ({report.files_missing} file(s)):")
        lines = []
        for m in report.missing:
            which = "all models" if len(m.models_missing) == m.models else f"model(s) {', '.join(map(str, m.models_missing))} of {m.models}"
            lines.append(f"{m.campaign} / {m.job}, seed {m.seed}: {which}")
        print_limited(lines, limit)
        print("They can be copied from the Euler scratch folder: import_boltz_results.py --mode=structures-only.")
    else:
        print("Every structure of the database has its file in the store.")
    if report.without_structures:
        print(f"\n{len(report.without_structures)} prediction(s) without any structure in the database:")
        print_limited([f"{campaign} / {job}, seed {seed}" for campaign, job, seed in report.without_structures], limit)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="report what would be removed, remove nothing")
    parser.add_argument("--structure-dir", type=Path, default=None, help="the structure store (default: AARS_BOLTZ_STRUCTURE_DIR or data/boltz_structures)")
    parser.add_argument("--list-limit", type=int, default=40, help="lines per list (default 40; 0 = all)")
    args = parser.parse_args()

    store = resolve_user_path(str(args.structure_dir), data_dir()) if args.structure_dir else boltz_structure_dir()  # a relative folder is relative to the data folder
    with Session(engine) as session:
        try:
            report = clean_store(session, store, dry_run=args.dry_run)
        except (StructureStoreError, PathError) as exc:
            print(f"ERROR: {exc}")
            return 1
        except OperationalError as exc:  # e.g. no such table: alembic upgrade head was not run
            print(f"ERROR: {exc.orig}. Run 'alembic upgrade head' first.")
            return 1
    print_report(report, dry_run=args.dry_run, limit=args.list_limit)
    print("\nThe database was not changed.")
    return 1 if report.not_removed else 0


if __name__ == "__main__":
    sys.exit(main())
