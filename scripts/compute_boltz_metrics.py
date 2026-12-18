#!/usr/bin/env python3
"""Calculate metrics from the imported Boltz structures and store them (see core/boltz/metrics/).

Each metric is a function registered in core/boltz/metrics/. For structure metrics, one value is stored per
structure (the top-ranked model of each prediction) and the mean / SD / min / max over the predictions of each
synthetase / substrate pair is stored too; pair metrics are calculated for the predictions of a pair together.
Only what is missing or out of date is calculated (a new metric, new structures, a pair with new predictions, a metric
whose `version` was raised), so the script can be run again after every import. Values are committed in batches: an
interrupted run continues where it stopped.

The calculating is spread over worker processes (--workers, default: all cores but one, at most 8; 1 = no extra processes). The
workers only calculate; this process alone reads and writes the database.

Usage:
    python scripts/compute_boltz_metrics.py [--metric NAME[,NAME...]] [--campaign NAME] [--dry-run] [--recompute] [--limit N] [--workers N]
    python scripts/compute_boltz_metrics.py --list

--campaign limits the calculation to one Boltz campaign (default: all of them); the values of the other campaigns are left
alone, also by --recompute. Only a raised metric `version` drops the values of every campaign.

Use AARS_DB_PATH=<file> to work on another database.
"""

from __future__ import annotations

import argparse
import sys

import _bootstrap  # noqa: F401  (puts the project root on sys.path)

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.boltz.metrics import REGISTRY, MetricError, compute_metrics, default_workers
from core.db import engine
from core.models import BoltzMetric, BoltzPairMetric, BoltzStructureMetric


def list_metrics(session: Session) -> None:
    stored = {m.name: m for m in session.scalars(select(BoltzMetric))}
    print(f"{len(REGISTRY)} metric(s) in core/boltz/metrics/:\n")
    for spec in REGISTRY.values():
        row = stored.get(spec.name)
        if row is None:
            state = "not calculated yet"
        else:
            values = session.scalar(select(func.count()).select_from(BoltzStructureMetric).where(BoltzStructureMetric.metric_id == row.id))
            pairs = session.scalar(select(func.count()).select_from(BoltzPairMetric).where(BoltzPairMetric.metric_id == row.id))
            outdated = " (OUTDATED: will be recomputed)" if row.version != spec.version else ""
            amount = f"{values} structure value(s)" if spec.level == "structure" else f"{pairs} pair value(s)"
            state = f"version {row.version}{outdated}: {amount}"
        print(f"  {spec.name}  [{spec.level}, version {spec.version}, {spec.unit or 'no unit'}]\n      {spec.description}\n      {state}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--metric", help="only these metrics (comma separated); default: all registered ones")
    parser.add_argument("--campaign", help="only the structures and pairs of this Boltz campaign (e.g. euler, local); default: all campaigns")
    parser.add_argument("--list", action="store_true", help="list the metrics and what is stored for them, then exit")
    parser.add_argument("--dry-run", action="store_true", help="report what would be calculated, write nothing")
    parser.add_argument("--recompute", action="store_true", help="throw the stored values of the selected metrics away and calculate them again")
    parser.add_argument("--limit", type=int, help="at most N structures (or pairs) per metric, to try things out")
    parser.add_argument("--workers", type=int, help=f"worker processes that calculate (default {default_workers()} here; 1 = in this process)")
    args = parser.parse_args()

    with Session(engine) as session:
        if args.list:
            list_metrics(session)
            return
        names = [n.strip() for n in args.metric.split(",") if n.strip()] if args.metric else None
        if args.dry_run:
            print("Dry run: nothing is stored.\n")
        try:
            report = compute_metrics(
                session, names, dry_run=args.dry_run, recompute=args.recompute, limit=args.limit,
                workers=args.workers or default_workers(), campaign=args.campaign or None,
                log=lambda message: print(message, flush=True),
            )
        except MetricError as exc:
            print(f"ERROR: {exc}")
            sys.exit(1)

    for what, reason in list(report.failures.items())[:20]:
        print(f"FAILED {what}: {reason}")
    if len(report.failures) > 20:
        print(f"... and {len(report.failures) - 20} more failures")
    if report.failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
