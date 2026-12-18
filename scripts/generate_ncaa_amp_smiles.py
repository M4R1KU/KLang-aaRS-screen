#!/usr/bin/env python3
"""Generate the ncAA-AMP SMILES (aminoacyl adenylate) of the substrates.

For every substrate with a SMILES, the carboxylic acid becomes the mixed anhydride with the
5'-phosphate of AMP (phosphate as a mono-anion) and the alpha amine is protonated (-NH3+);
see core.structures.ncaa_amp_smiles. The result is stored in Substrate.smiles_ncaa_amp.

By default only empty values are filled, so values that were set or edited by hand are kept.
Use --overwrite to recompute all of them (e.g. after SMILES changed).
Substrates without a SMILES, or with an ambiguous acid, are reported and left empty.

Usage:
    python scripts/generate_ncaa_amp_smiles.py [--overwrite] [--dry-run]

Use AARS_DB_PATH=<file> to work on another database.
"""

from __future__ import annotations

import argparse
import sys

import _bootstrap  # noqa: F401  (puts the project root on sys.path)

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.db import engine
from core.models import Substrate
from core.structures import NcaaAmpError, ncaa_amp_smiles


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--overwrite", action="store_true", help="recompute values that are already set")
    parser.add_argument("--dry-run", action="store_true", help="report only, change nothing")
    args = parser.parse_args()

    filled = unchanged = kept = 0
    problems: list[str] = []
    with Session(engine) as session:
        for substrate in session.scalars(select(Substrate).order_by(Substrate.id)):
            label = substrate.abbreviation or substrate.full_name
            if substrate.smiles_ncaa_amp and not args.overwrite:
                kept += 1
                continue
            try:
                value = ncaa_amp_smiles(substrate.smiles)
            except NcaaAmpError as exc:
                problems.append(f"  {label}: {exc}")
                continue
            if value == substrate.smiles_ncaa_amp:
                unchanged += 1
                continue
            filled += 1
            if not args.dry_run:
                substrate.smiles_ncaa_amp = value
        if not args.dry_run:
            session.commit()

    verb = "would be set" if args.dry_run else "set"
    print(f"{filled} value(s) {verb}, {unchanged} already up to date, {kept} kept (already set), {len(problems)} not possible.")
    if problems:
        print("Not generated:")
        print("\n".join(problems))


if __name__ == "__main__":
    main()
