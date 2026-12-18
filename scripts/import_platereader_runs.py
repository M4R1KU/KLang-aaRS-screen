#!/usr/bin/env python3
"""Import plate-reader runs from inputs/platereader_outputs/ into data/klang_aaRS_screen.db.

Run metadata (operator, plate, mirrored flag, ncAA, date) comes from each
folder name; see core/importers/platereader_runs.py. Re-running skips runs
that are already in the database.

Usage:
    python scripts/import_platereader_runs.py [--runs-dir PATH] [--dry-run] [--allow-unusual-path]

Use AARS_DB_PATH=<file> to import into a scratch database instead.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import _bootstrap  # noqa: F401  (puts the project root on sys.path)

from sqlalchemy.orm import Session

from core.db import engine
from core.importers.platereader_runs import import_platereader_runs

DEFAULT_RUNS_DIR = Path(__file__).resolve().parent.parent / "inputs" / "platereader_outputs"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR)
    parser.add_argument("--dry-run", action="store_true", help="resolve every folder but store nothing (the xlsx files are not read)")
    parser.add_argument(
        "--allow-unusual-path", action="store_true",
        help="store runs whose path length is outside 0.25-1 cm (96-well plates) as measured; without it they fail (the path-control wells held no water)",
    )
    args = parser.parse_args()

    with Session(engine) as session:
        summary = import_platereader_runs(session, args.runs_dir, dry_run=args.dry_run, allow_unusual_path=args.allow_unusual_path)

    if args.dry_run:
        print("Dry run: nothing is stored.\n")
    for r in summary.results:
        label = "would import" if args.dry_run and r.status == "imported" else r.status
        print(f"[{label:12}] {r.folder}  {r.detail}")
    print(
        f"\n{summary.count('imported')} {'would be imported' if args.dry_run else 'imported'}, "
        f"{summary.count('skipped')} skipped, {summary.count('failed')} failed."
    )
    if summary.count("failed"):
        sys.exit(1)


if __name__ == "__main__":
    main()
