#!/usr/bin/env python3
"""Import Boltz-2 predictions into the boltz_* tables of data/klang_aaRS_screen.db.

The source is the Euler scratch folder (see core/importers/boltz_results.py):

  Euler campaign   --scratch-dir  the Euler scratch folder as mapped on this computer, i.e. what is
                                  $SCRATCH/aaRS_screen on the cluster (read only)
                   --campaign     the campaign in the database (default "euler"). The jobs are registered in it when
                                  scripts/create_euler_jobs.py makes them (campaign, MSA, job and chain rows, with the
                                  planned seeds); this import adds the predictions to them. The seeds of a prediction
                                  must be among the registered seeds of its job.
                   --jobs-dir     only needed for jobs that were never registered (made before the creator did that):
                                  their configurations (manifest.json, <job>/run.json, <job>.yaml), outputs/euler of the user folder or the
                                  mapped $HOME/aaRS_screen. Used when it exists; ignored for registered jobs.

Only finished predictions are imported; the structures are copied (gzipped) to --structure-dir.
After an import the per-pair summary (boltz_pair_summary, shown on the substrate and synthetase pages) is rebuilt;
--summary-only rebuilds it without importing.
Predictions already in the database are skipped, so the import can be repeated. Relative paths are
relative to the project folder.

Usage:
    python scripts/import_boltz_results.py --scratch-dir /path/to/scratch/aaRS_screen [--jobs-dir DIR] [--dry-run]
    python scripts/import_boltz_results.py --summary-only        # only rebuild the per-pair summary
    python scripts/import_boltz_results.py --scratch-dir /path/to/scratch/aaRS_screen --structures-only [--dry-run]
        # only copy the structure files of the jobs in the database that this computer does not have yet; writes nothing
        # to the database; lists the job folders in scratch that the database does not know

Use AARS_DB_PATH=<file> to import into a scratch database instead.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import _bootstrap  # noqa: F401  (puts the project root on sys.path)

from sqlalchemy.orm import Session

from core.boltz.summary import rebuild_pair_summary
from core.db import engine
from core.importers.boltz_results import (
    default_campaign,
    BoltzImportError,
    describe_skips,
    import_boltz_results,
    import_structures_only,
)
from core.paths import PROJECT_ROOT, PathError, boltz_structure_dir, campaign_out_dir, data_dir, resolve_user_path
from core.paths import msa_dir as default_msa_dir


def project_path(text: str) -> Path:
    path = Path(text).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch-dir", help="the Euler scratch folder as mapped on this computer ($SCRATCH/aaRS_screen)")
    parser.add_argument("--jobs-dir", help="configurations of jobs not registered yet (default: outputs/<campaign> of the user folder if it has a manifest.json)")
    parser.add_argument("--campaign", default=default_campaign(), help=f"campaign name for the Euler jobs (default {default_campaign()}, the setting boltz.default_campaign)")
    parser.add_argument("--msa-dir", help="the MSA cache (default: AARS_MSA_DIR or msa/ of the data folder)")
    parser.add_argument("--structure-dir", help="where the structures are copied to (default: AARS_BOLTZ_STRUCTURE_DIR or data/boltz_structures)")
    parser.add_argument("--structures-only", action="store_true", help="only copy the structure files of the jobs in the database that are missing on this computer (from --scratch-dir, only if the scratch file is the one the database describes); writes nothing to the database and creates no job, prediction or structure; lists the job folders in scratch that the database does not know")
    parser.add_argument("--mode", choices=("import", "replace-existing", "structures-only"), default="import", help="the same as --replace-existing / --structures-only in one option (what the admin page uses); default import")
    parser.add_argument("--replace-existing", action="store_true", help="replace stored predictions of current jobs by a later finished run of the same seed in scratch (the old prediction, its structure file and metrics are deleted; then rebuild the metrics and the dashboard)")
    parser.add_argument("--summary-only", action="store_true", help="only rebuild the per-pair summary, import nothing")
    parser.add_argument("--dry-run", action="store_true", help="list what would be imported; writes nothing (neither database nor structures)")
    args = parser.parse_args()

    args.replace_existing |= args.mode == "replace-existing"
    args.structures_only |= args.mode == "structures-only"
    if args.structures_only and (args.replace_existing or args.summary_only):
        parser.error("--structures-only cannot be combined with --replace-existing or --summary-only")

    if args.summary_only:
        with Session(engine) as session:
            print(f"Per-pair summary rebuilt: {rebuild_pair_summary(session)} row(s).")
        return

    scratch_dir = project_path(args.scratch_dir) if args.scratch_dir else None
    if args.structures_only:
        structure_dir = resolve_user_path(args.structure_dir, data_dir()) if args.structure_dir else boltz_structure_dir()
        if args.dry_run:
            print("Dry run: nothing is stored.\n")
        try:
            with Session(engine) as session:
                found = import_structures_only(
                    session, scratch_dir=scratch_dir, campaign=args.campaign, structure_dir=structure_dir,
                    dry_run=args.dry_run, log=lambda message: print(message, flush=True),
                )
        except (BoltzImportError, PathError) as exc:
            print(f"ERROR: {exc}")
            sys.exit(1)
        verb = "would be " if args.dry_run else ""
        print(
            f"\nStructure files {verb}copied: {found.files_copied} of {found.files_missing} that were missing "
            f"({found.bytes_stored / 1e6:.1f} MB uncompressed) into {structure_dir}, for {found.jobs_with_missing} job(s). The database was not changed."
        )
        def list_jobs(counts: dict[str, int], limit: int = 15) -> None:
            for job, n in list(counts.items())[:limit]:
                print(f"  {job}: {n} structure(s)")
            if len(counts) > limit:
                print(f"  ... and {len(counts) - limit} more job(s)")

        if found.different_run:
            print(
                f"SKIPPED: {sum(found.different_run.values())} structure(s) of {len(found.different_run)} job(s) were NOT copied: the file in scratch is another run "
                "than the one in the database (the seed was run again later; use --replace-existing to take the newer run instead):"
            )
            list_jobs(found.different_run)
        if found.not_in_scratch:
            print(
                f"SKIPPED: {sum(found.not_in_scratch.values())} structure(s) of {len(found.not_in_scratch)} job(s) were NOT copied: scratch has no file for them "
                "(no folder for the seed or the model, or it could not be read; a read error is in the log above):"
            )
            list_jobs(found.not_in_scratch)
        if found.unregistered:
            shown = ", ".join(found.unregistered[:10]) + (f", ... and {len(found.unregistered) - 10} more" if len(found.unregistered) > 10 else "")
            print(
                f"NOTE: {len(found.unregistered)} job folder(s) in scratch are not in the database yet: {shown}. "
                "Register them with scripts/create_euler_jobs.py (or give the job configurations to the normal import) and import them."
            )
        else:
            print("Every job folder in scratch is in the database.")
        return

    jobs_dir = None
    if scratch_dir:
        jobs_dir = project_path(args.jobs_dir) if args.jobs_dir else campaign_out_dir(args.campaign)
        if not args.jobs_dir and not (jobs_dir / "manifest.json").is_file():
            jobs_dir = None  # nothing to fall back on: only jobs that are registered in the database can be imported
        elif not args.jobs_dir:
            print(f"Using the job configurations in {jobs_dir} for jobs that are not registered in the database.")
    if args.dry_run:
        print("Dry run: nothing is stored.\n")
    try:
        with Session(engine) as session:
            report = import_boltz_results(
                session,
                scratch_dir=scratch_dir,
                jobs_dir=jobs_dir,
                campaign=args.campaign,
                msa_dir=project_path(args.msa_dir) if args.msa_dir else default_msa_dir(),
                structure_dir=resolve_user_path(args.structure_dir, data_dir()) if args.structure_dir else None,
                dry_run=args.dry_run,
                log=lambda message: print(message, flush=True),
                replace_existing=args.replace_existing,
            )
            if not args.dry_run:
                summary_rows = rebuild_pair_summary(session)
    except (BoltzImportError, PathError) as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)

    verb = "would be " if args.dry_run else ""
    print(
        f"\nJobs {verb}created: {report.jobs_created} ({report.jobs_existing} already in the database)."
        f"\nPredictions {verb}imported: {report.predictions_new} ({report.predictions_existing} already in the database), "
        f"{report.structures_new} structure(s), {report.affinities_new} affinity result(s), {report.msas_new} new MSA row(s)."
    )
    if args.replace_existing:
        print(f"Predictions {verb}replaced by a later run of the same seed: {report.predictions_replaced} ({report.replace_not_newer} stored ones left as they are: the scratch run is not later or not finished).")
        if report.predictions_replaced and not args.dry_run:
            print("Next: scripts/compute_boltz_metrics.py (the deleted structures' metrics).")
    if report.campaigns:
        print(f"New campaign(s): {', '.join(report.campaigns)}")
    if not args.dry_run and report.bytes_stored:
        print(f"Structures stored: {report.bytes_stored / 1e6:.1f} MB (uncompressed) in {args.structure_dir or boltz_structure_dir()}")
    if not args.dry_run:
        print(f"Per-pair summary rebuilt: {summary_rows} row(s).")
    if report.msas_filled:
        print(f"MSA rows completed from the local cache: {report.msas_filled}")
    if report.superseded_jobs:
        print(f"{report.superseded_jobs} outdated job(s) were replaced by a regenerated job of the same name (they keep their predictions as '<name>~<id of the job that replaced it>').")
    if report.older_seeds:
        print(f"{report.older_seeds} prediction folder(s) belong to an outdated job that was replaced; they were imported with that job.")
    if report.skips:  # everything that was left out, one block per reason, each item with its own reason
        print("\nLeft out, and why:")
        for line in describe_skips(report.skips):
            print(line)
    if report.skipped:
        sys.exit(1)


if __name__ == "__main__":
    main()
