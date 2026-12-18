#!/usr/bin/env python3
"""ESMC embeddings of the synthetases, for the atlas page (see core/esmc_embeddings.py).

For every synthetase with a stored sequence: the mean over its residues of the last layer of ESMC-6B (biohub/ESMC-6B, 2560 numbers). They are written to
embeddings/ESMC-6B_mean.csv in the data folder (about 17 MB for 619 synthetases). A rerun only does the synthetases that are new or whose sequence changed.

The model needs a computer with a big GPU (about 12 GB of memory in bfloat16). Its weights (25 GB) are downloaded on the first run to models/ in the
USER folder (not the shared data folder); an interrupted download continues where it stopped. Run it on the computer with the GPU, with the data
folder set to the shared one (the settings file or AARS_DATA_DIR).

Usage:
    python scripts/compute_esmc_embeddings.py [--dry-run] [--download-only] [--recompute] [--synthetase NAME ...] [--limit N]
                                              [--batch-size 8] [--device cuda] [--dtype bfloat16] [--model biohub/ESMC-6B]

    --dry-run        say what would be done (and whether the model is on this computer), download nothing, write nothing
    --download-only  fetch the weights and stop
    --recompute      embed every synthetase again, not only the missing ones
    --synthetase     only this synthetase (by name; repeat for more); the others already in the file are kept
    --limit N        only the first N missing synthetases (to try it out)

A Hugging Face token (HF_TOKEN) is only needed if the repository asks for one. Use AARS_DB_PATH=<file> to read another database, AARS_EMBEDDINGS_DIR / AARS_MODELS_DIR
to move the two folders.
"""

from __future__ import annotations

import argparse
import sys
import time

import _bootstrap  # noqa: F401  (puts the project root on sys.path)

import warnings

warnings.filterwarnings("ignore", message=".*flash-attn is not installed.*")  # the fallback (plain PyTorch attention) is what is wanted on Windows

from sqlalchemy.orm import Session

from core import esmc_embeddings as ee
from core.db import engine


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default=ee.MODEL_REPO, help=f"Hugging Face repository of the model (default {ee.MODEL_REPO})")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--download-only", action="store_true")
    parser.add_argument("--recompute", action="store_true")
    parser.add_argument("--synthetase", action="append", default=[], metavar="NAME")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--device", default=None, help="cuda, cpu ... (default: cuda if there is one)")
    parser.add_argument("--dtype", default="bfloat16", choices=["bfloat16", "float16", "float32"])
    args = parser.parse_args()

    import os

    token = os.environ.get("HF_TOKEN") or None
    target_file = ee.embeddings_path(args.model)

    if args.download_only:
        if args.dry_run:
            print(f"model {args.model}: {'on this computer in ' + str(ee.model_dir(args.model)) if ee.model_is_downloaded(args.model) else 'not downloaded yet (would go to ' + str(ee.model_dir(args.model)) + ')'}")
            return 0
        folder = ee.download_model(args.model, token=token, log=lambda m: print(m, flush=True))
        print(f"model {args.model} is in {folder}")
        return 0

    with Session(engine) as session:
        wanted = ee.targets(session)
    if args.synthetase:
        names = set(args.synthetase)
        unknown = names - {t.name for t in wanted}
        if unknown:
            print(f"ERROR: no synthetase with a sequence is called {', '.join(sorted(unknown))}")
            return 1
        selected = [t for t in wanted if t.name in names]
    else:
        selected = wanted

    have = ee.read_embeddings(target_file)
    todo = ee.missing_rows(selected, have, args.model, args.recompute)
    if args.limit is not None:
        todo = todo[: args.limit]
    print(f"{len(wanted)} synthetases with a sequence; {0 if have is None else len(have)} embedded in {target_file}; {len(todo)} to do")
    too_long = [t.name for t in todo if len(t.sequence) > ee.MAX_RESIDUES]
    if too_long:
        print(f"ERROR: longer than the {ee.MAX_RESIDUES} residues the model takes: {', '.join(too_long)}")
        return 1
    print(f"model {args.model}: {'on this computer in ' + str(ee.model_dir(args.model)) if ee.model_is_downloaded(args.model) else 'not downloaded yet (would go to ' + str(ee.model_dir(args.model)) + ('; ESMC-6B is about 25 GB' if args.model == ee.MODEL_REPO else '') + ')'}")
    if args.dry_run or not todo:
        if not todo:
            print("nothing to do")
        return 0

    network, tokenizer = ee.load_model(args.model, device=args.device, dtype=args.dtype, token=token, log=lambda m: print(m, flush=True))
    todo.sort(key=lambda t: len(t.sequence))  # similar lengths in a batch: little padding
    produced: list[tuple[ee.Target, object]] = []
    started = time.time()
    try:
        for start in range(0, len(todo), args.batch_size):
            batch = todo[start : start + args.batch_size]
            for target, vector in zip(batch, ee.embed(network, tokenizer, batch)):
                produced.append((target, vector))
            done = len(produced)
            if done % 50 < args.batch_size or done == len(todo):
                print(f"  {done}/{len(todo)} ({time.time() - started:.0f} s)", flush=True)
    finally:
        if produced:  # what is done is kept, also after an error or Ctrl+C
            merged = ee.merge(have, produced, wanted, args.model)
            ee.write_embeddings(target_file, merged)
            print(f"wrote {len(merged)} embeddings ({merged.dimension} numbers each) to {target_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
