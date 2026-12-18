#!/usr/bin/env python3
"""Create the Boltz job configurations for the Euler cluster in outputs/<campaign>/ of the user folder (outputs/euler/ for the default campaign; see core/paths.py).

For every selected synthetase / substrate pair, one job folder with the Boltz input and a
run.json that records the exact conditions. A job consists of independent Boltz predictions,
by default 5, each with its own random seed (stored in run.json) and a single diffusion
sample. Existing job folders are left untouched (seeds stay fixed); only missing ones are
created, so the script can be re-run after the database changed. The runner (cluster/runner.py)
and its Slurm script are copied into the folder. See README.txt in the output folder for how to use
it on the cluster.

Which pairs are used is decided by a selector (core/cluster/selection.py):
    tested   pairs with at least one plate-reader measurement (default)
    all      every synthetase with every substrate
    without_jobs  the pairs of `all` that have no Boltz job in the database yet (any campaign, form or state)
    tested_without_jobs  the pairs of `tested` that have no Boltz job in the database yet
    outdated_jobs        the pairs that have an outdated job in the campaign --campaign (protein sequence, tRNA or ligand structure changed) and no current job in that
                         campaign (same substrate form and oligomeric state; a job of another campaign does not replace it), made again in the form and
                         oligomeric state of the outdated job; write them to a fresh --out folder: an existing job folder is never replaced
    literature_activity  every pair with a literature call (active / inactive) in synthetase_substrate_activity
    no_substrate         one job per synthetase WITHOUT ANY SUBSTRATE: the protein chains and the tRNA only (no ncAA, no ATP, no Mg2+, no affinity); the job gets the
                         substrate form "none" (the --substrate-form setting does not apply)
    no_substrate_scaffolds  `no_substrate` for the parent scaffolds only: the wild-type synthetases (no mutation, no loop swap, with a sequence)
    no_substrate_without_jobs  the synthetases of `no_substrate` that have no job without a substrate in the database yet (any campaign or oligomeric state)
    missing_predictions  the jobs that exist in the database (campaign --campaign) but have seeds without a prediction: their
                         registered configuration is written again (same name, input and seeds; the manifest lists only the
                         missing seeds). No new job, no new seeds; the other options (--predictions, ...) do not apply

Instead of a fixed selector, --select takes a composable filter on three levels (core/cluster/pair_filter.py), as JSON; every key that is left out lets everything through:
    synthetase  organisms, scaffolds (lists of names), wildtype (any|only|exclude), synthetase (name contains)
    substrate   substrate (with|without|either: pairs with a substrate, jobs without any substrate, or both), derived_from (list of parent amino acids), substrate_name (contains)
    pair        lab (any|tested|untested), literature (any|called|active|inactive|none), jobs (any|none|has|outdated|missing: no Boltz job yet, has one, outdated or
                predictions missing in --campaign, which write those jobs again)
    e.g.  --select '{"lab": "tested", "wildtype": "exclude", "jobs": "none"}'
A pair that has a job in the campaign already is not left out by the filter (the job folder is simply there); the matching pairs that cannot be made (no protein sequence,
tRNA or SMILES) are counted apart. The fixed selectors are the presets of the admin page's filter (PRESETS in pair_filter.py).

Usage:
    python scripts/create_euler_jobs.py [--dry-run] [--select JSON | --pairs tested|all|without_jobs|tested_without_jobs|missing_predictions|outdated_jobs|literature_activity|no_substrate|no_substrate_without_jobs|no_substrate_scaffolds] [--predictions 5]
        [--sampling-steps 250] [--recycling-steps N] [--oligomer dimer] [--substrate-form free|amp]
        [--missing-msa require|skip|server|single] [--out <folder>] [--campaign euler] [--limit N]

--recycling-steps N passes --recycling_steps N to every `boltz predict` (Boltz default: 3; the flag is left out without this option). Jobs with their own
recycling steps are their own jobs (name suffix __recN, also for a pair that has a job already, with seeds of their own); the option does not change the output folder or the
campaign: they are written to the same folder and registered in the same campaign as the others (a campaign can hold jobs with different recycling steps).

Cached MSAs (scripts/cache_msas.py) are used: they are copied into the folder's msa/ (the
inputs refer to msa/<hash>.csv, the same file names as in the cache, so copying the cache
folder to $HOME/aaRS_screen/msa works too). The runner never asks the MSA server for a job
that refers to an MSA file: if the file is missing on the cluster, the job is skipped before
it starts and marked failed. --missing-msa says what to do with a synthetase that has no MSA
in the local cache: require (default; the job still refers to the expected file, so the
file can be added to the cluster later), skip (leave the pair out), server (the job asks the
public MSA server, needs internet on the compute nodes) or single (no MSA).

Use AARS_DB_PATH=<file> to read from another database.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import _bootstrap  # noqa: F401  (puts the project root on sys.path)

from sqlalchemy.orm import Session

from core.appsettings import get
from core.boltz.jobs import default_campaign
from core.cluster import (
    DEFAULT_SELECTOR,
    MISSING_MSA_POLICIES,
    PAIR_SELECTORS,
    PairFilter,
    Settings,
    create_jobs,
)
from core.db import engine
from core.models import OLIGOMERIC_STATES
from core.paths import PathError, campaign_out_dir, outputs_dir, resolve_user_path
from core.prediction.errors import BoltzError
from core.prediction.spec import NO_SUBSTRATE, SUBSTRATE_FORMS


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=None, help="output folder (default: outputs/<campaign> in the user folder, e.g. outputs/euler; a relative path is relative to that outputs folder; it has to be inside the user folder or the data folder)")
    parser.add_argument("--pairs", choices=list(PAIR_SELECTORS), default=None, help=f"a fixed selector (default {DEFAULT_SELECTOR} when neither --pairs nor --select is given)")
    parser.add_argument("--select", metavar="JSON", default=None, help="a composable pair filter as JSON (keys: organisms, scaffolds, wildtype, synthetase, substrate, derived_from, substrate_name, lab, literature, jobs; "
                        "see core/cluster/pair_filter.py); instead of --pairs. The admin page builds it")
    parser.add_argument("--predictions", type=int, default=get("boltz.predictions_per_pair"), help="independent Boltz predictions (random seeds) per pair (default: the setting boltz.predictions_per_pair)")
    parser.add_argument("--sampling-steps", type=int, default=get("boltz.sampling_steps"), help="Boltz sampling steps (Boltz default: 200; default: the setting boltz.sampling_steps)")
    parser.add_argument("--recycling-steps", type=int, default=None, help="Boltz recycling steps (Boltz default: 3; the flag is left out without this option)")
    parser.add_argument("--oligomer", choices=list(OLIGOMERIC_STATES), help="default: the synthetase's recorded state")
    parser.add_argument("--substrate-form", choices=[form for form in SUBSTRATE_FORMS if form != NO_SUBSTRATE], default="free",
                        help="free: the ncAA plus ATP; amp: the ncAA-AMP instead. Jobs without any substrate come from --pairs no_substrate (their form is 'none')")
    parser.add_argument("--missing-msa", choices=list(MISSING_MSA_POLICIES), default=get("boltz.missing_msa"))
    parser.add_argument("--limit", type=int, help="only the first N pairs (to try things out)")
    parser.add_argument("--campaign", default=None, help=f"campaign the jobs are registered in in the database (default {default_campaign()})")
    parser.add_argument("--no-register", action="store_true", help="only write the files, do not register the jobs in the database")
    parser.add_argument("--dry-run", action="store_true", help="report what would be created, write nothing")
    args = parser.parse_args()
    if args.pairs is not None and args.select is not None:
        sys.exit("error: give --pairs or --select, not both")
    try:
        pair_filter = PairFilter.from_json(args.select) if args.select is not None else None
    except BoltzError as exc:
        sys.exit(f"error: {exc}")
    args.pairs = args.pairs or DEFAULT_SELECTOR
    if args.campaign is None:
        args.campaign = default_campaign()
    try:
        # <user folder>/outputs/<campaign>, or the folder given (a relative one is relative to the outputs folder); create_jobs refuses any that is not inside the user or data folder
        args.out = campaign_out_dir(args.campaign) if args.out is None else resolve_user_path(str(args.out), outputs_dir())
    except PathError as exc:
        sys.exit(f"error: {exc}")

    settings = Settings(
        selector=args.pairs,
        pair_filter=pair_filter,
        predictions_per_pair=args.predictions,
        sampling_steps=args.sampling_steps,
        recycling_steps=args.recycling_steps,
        oligomeric_state=args.oligomer,
        substrate_form=args.substrate_form,
        missing_msa=args.missing_msa,
    )
    try:
        with Session(engine) as session:
            report = create_jobs(
                session, args.out, settings, dry_run=args.dry_run, limit=args.limit,
                campaign=None if args.no_register else args.campaign,
            )
    except (BoltzError, PathError) as exc:
        sys.exit(f"error: {exc}")

    prefix = "would be " if args.dry_run else ""
    selected_by = f"filter: {pair_filter.describe()}" if pair_filter is not None else f"'{args.pairs}'"
    print(f"{report.pairs} pair(s) selected ({selected_by}), {args.predictions} independent prediction(s) each, {args.sampling_steps} sampling steps"
          + (f", {args.recycling_steps} recycling steps (Boltz default: 3)" if args.recycling_steps is not None else "") + f"; output folder {args.out}, campaign '{args.campaign}'")
    if report.left_out:
        print(f"  {sum(report.left_out.values())} more matching pair(s) cannot be made and are left out: " + ", ".join(f"{n} x {reason}" for reason, n in report.left_out.items()))
    if args.pairs == "missing_predictions" or (pair_filter is not None and pair_filter.jobs == "missing"):
        print(f"  (jobs that exist in campaign '{args.campaign}' with missing predictions: their registered configuration is written again; --predictions and the other job settings do not apply)")
        print(f"  jobs {prefix}recreated: {len(report.recreated)}" + (" (only the missing seeds are in the manifest)" if report.recreated else ""))
        for job in report.recreated[:10]:
            print(f"    {job}")
        if len(report.recreated) > 10:
            print(f"    ... and {len(report.recreated) - 10} more")
    else:
        print(f"  jobs {prefix}created: {len(report.created)}")
    print(f"  jobs already there:  {len(report.existing)} (left untouched)")
    if report.outdated:
        print(f"  jobs OUTDATED:       {len(report.outdated)} (the database or MSA changed since; left untouched,")
        print("                       delete a job folder to have it created again; a regenerated job replaces the outdated one in the database)")
        for job in report.outdated[:10]:
            print(f"    {job}")
        if len(report.outdated) > 10:
            print(f"    ... and {len(report.outdated) - 10} more")
    print(f"  pairs skipped:       {len(report.skipped)}")
    reasons: dict[str, list[str]] = {}
    for pair, reason in report.skipped.items():
        reasons.setdefault(reason, []).append(pair)
    for reason, pairs in reasons.items():
        print(f"    {len(pairs):4} x {reason}: {', '.join(pairs[:4])}{' ...' if len(pairs) > 4 else ''}")
    if report.ligand_order:
        print(f"  NOTE: for {len(report.ligand_order)} substrate(s) Boltz will write the atoms of the affinity ligand in another order than their SMILES: "
              f"{', '.join(sorted(report.ligand_order))}.")
        print("        Boltz standardizes that SMILES and orders the atoms canonically (RDKit); the metrics map the atoms back, but any other tool that reads the structure's atoms")
        print("        by position has to do so too. A SMILES in RDKit's canonical order avoids it (scripts/generate_ncaa_amp_smiles.py writes that form; its --overwrite recomputes every substrate, so look at its --dry-run first).")
    print(f"  MSAs {prefix}copied:   {report.msa_copied}")
    if report.server_jobs:
        print(f"  jobs that will use the MSA server (no cached MSA): {len(report.server_jobs)}")
    if report.missing_msa_files:
        print(f"  jobs needing an MSA that is not in the local cache: {len(report.missing_msa_jobs)} "
              f"({len(report.missing_msa_files)} different files, e.g. {sorted(report.missing_msa_files)[0]})")
        print("    copy these to $HOME/aaRS_screen/msa on the cluster; the runner marks a job whose MSA is missing as failed")
    if report.changed_msa_jobs:
        print(f"  WARNING: {len(report.changed_msa_jobs)} recreated job(s) refer to {len(report.changed_msa_files)} MSA file(s) whose copy in the local cache is NOT the one they were made with, so it was not copied "
              f"(e.g. {sorted(report.changed_msa_files)[0]}). The original file must still be in $HOME/aaRS_screen/msa on the cluster; otherwise the runner marks the job failed (a different MSA would make "
              "the missing predictions with another input than the ones that exist).")
    registration = report.registration
    if report.registration_error:
        print(f"  DATABASE: the jobs could not be registered ({report.registration_error}). Run 'alembic upgrade head' and this script again (job folders that exist are only registered, not changed).")
    elif registration is not None:
        if args.dry_run:
            would = len(report.created) + registration.jobs_created
            print(f"  database, campaign '{args.campaign}': {would} job(s) would be registered ({len(report.created)} new, {registration.jobs_created} existing folders not registered yet), {registration.jobs_existing} already registered")
        else:
            print(f"  database, campaign '{args.campaign}'{' (new)' if registration.campaign_created else ''}: {registration.jobs_created} job(s) registered, {registration.jobs_existing} already registered, {registration.msas_created} new MSA row(s)")
        for job in registration.superseded[:10]:
            print(f"    REPLACES an outdated job: {job} (the outdated job keeps its predictions as '{job}~<id of the new job>')")
        if len(registration.superseded) > 10:
            print(f"    ... and {len(registration.superseded) - 10} more outdated jobs replaced")
        for job, what in list(registration.conflicts.items())[:10]:
            print(f"    CONFLICT {job}: the job folder differs from the registered job ({what}); the database row was kept")
        if registration.conflicts:
            print(f"  {len(registration.conflicts)} conflict(s): job folders were regenerated or edited after they were registered. Results are imported against the registered seeds; use another --campaign for a new set.")
        for job, reason in list(registration.skipped.items())[:10]:
            print(f"    NOT REGISTERED {job}: {reason}")
    if not args.dry_run:
        print(f"\n{report.total_jobs} job(s) in {args.out} (manifest.json). Next steps: {args.out / 'README.txt'}")


if __name__ == "__main__":
    main()
