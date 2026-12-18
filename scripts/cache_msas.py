#!/usr/bin/env python3
"""Precompute and cache the MSA of every synthetase (Boltz MSA cache).

The MSA depends only on the protein sequence, so it is computed once per unique
primary protein sequence and stored in the msa/ folder of the data folder (data/msa/ by default; or AARS_MSA_DIR). Boltz
runs prepared afterwards use the cached file instead of querying the public MSA
server. Already cached sequences are skipped, so the script can be re-run or
interrupted freely.

NOTE: this sends the protein sequences to the public ColabFold MSA server.

Usage:
    python scripts/cache_msas.py                          # all synthetases
    python scripts/cache_msas.py --synthetase NAME1 --synthetase NAME2
    python scripts/cache_msas.py --dry-run                # only list what would be computed
    python scripts/cache_msas.py --force                  # recompute even if cached
    python scripts/cache_msas.py --delay 30               # seconds to wait between sequences (default 10)

Use AARS_DB_PATH=<file> to read synthetases from another database.
"""

from __future__ import annotations

import argparse
import sys
import time

import _bootstrap  # noqa: F401  (puts the project root on sys.path)

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.db import engine
from core.models import Synthetase, SynthetaseSequence
from core.paths import msa_dir
from core.prediction.errors import BoltzError
from core.prediction.lookup import resolve_synthetase
from core.appsettings import get
from core.prediction.msa import cached_msa_path, compute_and_cache, sequence_key
from core.prediction.sequences import protein_for_prediction


def collect_sequences(session: Session, synthetase_ids: list[int] | None) -> dict[str, list[str]]:
    """Unique protein sequence as a job runs with it (cleaned, without C-terminal tags) -> names of the synthetases."""
    stmt = (
        select(Synthetase.name, SynthetaseSequence.sequence)
        .join(SynthetaseSequence, SynthetaseSequence.synthetase_id == Synthetase.id)
        .order_by(Synthetase.name)
    )
    if synthetase_ids is not None:
        stmt = stmt.where(Synthetase.id.in_(synthetase_ids))
    sequences: dict[str, list[str]] = {}
    for name, raw in session.execute(stmt):
        try:
            sequences.setdefault(protein_for_prediction(raw), []).append(name)  # the sequence the jobs run with
        except BoltzError as exc:
            print(f"skipping {name}: {exc}")
    return sequences


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--synthetase", action="append", help="name or id; repeatable (default: all)")
    parser.add_argument("--force", action="store_true", help="recompute even if already cached")
    parser.add_argument("--dry-run", action="store_true", help="list what would be computed, contact nothing")
    parser.add_argument("--delay", type=float, default=10.0, help="seconds to wait between sequences, to go easy on the server (default 10)")
    parser.add_argument("--server-url", default=get("boltz.msa_server_url"), help="the MSA server (default: the setting boltz.msa_server_url)")
    args = parser.parse_args()

    try:
        with Session(engine) as session:
            ids = [resolve_synthetase(session, text).id for text in args.synthetase] if args.synthetase else None
            sequences = collect_sequences(session, ids)
    except BoltzError as exc:
        sys.exit(f"error: {exc}")

    todo = {s: n for s, n in sequences.items() if args.force or cached_msa_path(s) is None}
    print(f"{len(sequences)} unique protein sequence(s); {len(sequences) - len(todo)} already cached; {len(todo)} to compute")
    print(f"cache folder: {msa_dir()}")
    if args.dry_run:
        for sequence, names in todo.items():
            print(f"  {sequence_key(sequence)}  {len(sequence)} aa  {', '.join(names)}")
        return
    if not todo:
        return

    failures = 0
    for number, (sequence, names) in enumerate(todo.items(), start=1):
        label = ", ".join(names[:4]) + (f" (+{len(names) - 4})" if len(names) > 4 else "")
        print(f"[{number}/{len(todo)}] {label} - {len(sequence)} aa ...", flush=True)
        started = time.monotonic()
        try:
            path = compute_and_cache(sequence, args.server_url)
        except Exception as exc:  # network errors, server errors, ...: keep going with the rest
            failures += 1
            print(f"    FAILED: {exc}", flush=True)
        else:
            rows = max(0, len(path.read_text().splitlines()) - 1)
            print(f"    done in {time.monotonic() - started:.0f} s: {rows} sequences -> {path.name}", flush=True)
        if number < len(todo):
            time.sleep(args.delay)

    print(f"\nFinished: {len(todo) - failures} computed, {failures} failed.")
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
