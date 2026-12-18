"""Cache of precomputed MSAs, one file per protein sequence.

The MSA depends only on the protein sequence, not on the substrate, so it is
computed once per sequence (``scripts/cache_msas.py``) and every Boltz run for
that sequence reuses it instead of querying the public MSA server again.
Cached files are in Boltz's own MSA format (CSV with the columns key,sequence),
named after a hash of the sequence, so a changed sequence never reuses a stale MSA.

The cache folder is ``core.paths.msa_dir()`` (``AARS_MSA_DIR``).
"""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

from core.appsettings import get
from core.paths import msa_dir
from core.prediction.errors import BoltzError

PAIRING_STRATEGY = "greedy"  # Boltz's default; irrelevant for a single chain


def sequence_key(sequence: str) -> str:
    return hashlib.sha256(sequence.encode("ascii")).hexdigest()[:16]


def cached_msa_path(sequence: str) -> Path | None:
    """The cached MSA file for this (cleaned) protein sequence, if there is one."""
    path = msa_dir() / f"{sequence_key(sequence)}.csv"
    return path if path.is_file() and path.stat().st_size > 0 else None


def compute_and_cache(sequence: str, server_url: str | None = None) -> Path:
    """Fetch the MSA from the MSA server (the setting boltz.msa_server_url unless one is given; sends the sequence there) and cache it."""
    server_url = server_url or get("boltz.msa_server_url")
    from boltz.main import compute_msa  # heavy import, only needed here

    key = sequence_key(sequence)
    base = msa_dir()
    work = base / f".work-{key}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        compute_msa(
            data={key: sequence},
            target_id=key,
            msa_dir=work,
            msa_server_url=server_url,
            msa_pairing_strategy=PAIRING_STRATEGY,
        )
        produced = work / f"{key}.csv"
        if not produced.is_file() or produced.stat().st_size == 0:
            raise BoltzError("the MSA server returned no alignment")
        target = base / f"{key}.csv"
        os.replace(produced, target)
        return target
    finally:
        shutil.rmtree(work, ignore_errors=True)
