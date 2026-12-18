#!/usr/bin/env python3
"""Remove the outdated Boltz jobs and their structure files (see core/boltz/outdated_jobs.py).

A job is outdated when its protein sequence, tRNA or ligand no longer matches the synthetase / substrate (boltz_job.outdated_reason). This
deletes those jobs from the database with their chains, predictions, structures, affinities, structure metrics and dashboard rows, the pair
metrics calculated from their structures, and their structure files in data/boltz_structures/ (and the folders that are empty afterwards);
the per-pair summary is rebuilt. The campaigns, MSAs, input sequences and job configurations stay. It cannot be undone: back up
data/klang_aaRS_screen.db and the structure folder first.

By default an outdated job is only removed when its pair (synthetase, substrate, substrate form, oligomeric state) has a current job in the same campaign with
finished predictions; the others are listed and kept (--unreplaced delete removes them too).

Usage:
    python scripts/remove_outdated_jobs.py [--dry-run] [--campaign NAME] [--reason TEXT] [--unreplaced keep|delete] [--structure-dir DIR] [--list-limit N]

--dry-run only reports what would be removed. AARS_DB_PATH / AARS_BOLTZ_STRUCTURE_DIR point the script at another database / structure store.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import _bootstrap  # noqa: F401  (puts the project root on sys.path)

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from core.boltz.outdated_jobs import UNREPLACED_CHOICES, OutdatedJobsError, RemovalReport, remove_outdated_jobs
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


def print_report(report: RemovalReport, *, limit: int) -> None:
    verb = "would be removed" if report.dry_run else "removed"
    print(f"{report.outdated_jobs} outdated job(s) match; {report.jobs} {verb}.")
    if report.kept_unreplaced:
        print(f"\n{len(report.kept_unreplaced)} outdated job(s) kept because their pair has no current job with predictions (--unreplaced delete removes them too):")
        print_limited([f"{campaign} / {job}: {reason}" for campaign, job, reason in report.kept_unreplaced], limit)
    if not report.jobs:
        print("\nNothing to remove.")
        return
    print("\nBy reason:")
    for reason, count in report.reasons.most_common():
        print(f"  {count:>6}  {reason}")
    print("By campaign: " + ", ".join(f"{name} {count}" for name, count in sorted(report.campaigns.items())))
    print(f"\nRows {verb} with them: {report.predictions} prediction(s), {report.structures} structure(s) (with their affinities), "
          f"{report.structure_metrics} structure metric value(s), {report.pair_metrics} pair-level metric row(s).")
    print(f"Structure files in {report.store}: {report.files} found ({megabytes(report.file_bytes)}), {report.files_missing} not in the store, "
          f"{report.files_shared} kept because a remaining structure points to the same file.")
    if report.dry_run:
        print("\nDry run: nothing was changed.")
        return
    print(f"\n{report.jobs} job(s) deleted; per-pair summary rebuilt ({report.summary_rows} row(s)).")
    print(f"{report.files_removed} file(s) removed ({megabytes(report.bytes_freed)} freed), {report.folders_removed} empty folder(s) removed.")
    for line in report.not_removed:
        print(f"  NOT removed: {line}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="report what would be removed, remove nothing")
    parser.add_argument("--campaign", default=None, help="only the jobs of this campaign")
    parser.add_argument("--reason", default=None, help="only the jobs whose outdated reason contains this text (case ignored)")
    parser.add_argument("--unreplaced", choices=UNREPLACED_CHOICES, default="keep",
                        help="keep (default): leave the outdated jobs whose pair has no current job with predictions; delete: remove them too")
    parser.add_argument("--structure-dir", type=Path, default=None, help="the structure store (default: AARS_BOLTZ_STRUCTURE_DIR or data/boltz_structures)")
    parser.add_argument("--list-limit", type=int, default=40, help="lines per list (default 40; 0 = all)")
    args = parser.parse_args()

    store = resolve_user_path(str(args.structure_dir), data_dir()) if args.structure_dir else boltz_structure_dir()  # a relative folder is relative to the data folder
    with Session(engine) as session:
        try:
            report = remove_outdated_jobs(
                session, store, dry_run=args.dry_run, campaign=args.campaign or None, reason=args.reason or None,
                unreplaced=args.unreplaced, log=lambda message: print(message, flush=True),
            )
        except (OutdatedJobsError, PathError) as exc:
            session.rollback()
            print(f"ERROR: {exc}")
            return 1
        except OperationalError as exc:  # e.g. no such table: alembic upgrade head was not run
            session.rollback()
            print(f"ERROR: {exc.orig}. Run 'alembic upgrade head' first.")
            return 1
    print_report(report, limit=args.list_limit)
    return 1 if report.not_removed else 0


if __name__ == "__main__":
    sys.exit(main())
