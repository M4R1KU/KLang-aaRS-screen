"""seed_ca_rmsd: how well the predictions (seeds) of a pair agree with each other (a pair-level metric)."""

from __future__ import annotations

from itertools import combinations

import numpy as np

from core.boltz.metrics.contexts import PairContext
from core.boltz.metrics.geometry import kabsch_rmsd
from core.boltz.metrics.registry import pair_metric

MIN_PLDDT = 50.0
MIN_RESIDUES = 3


@pair_metric(
    "seed_ca_rmsd",
    description=(
        "C-alpha RMSD (protein chains, after superposition) between the predictions of a pair, one value for every two of them: "
        "how well the seeds agree. Residues with a pLDDT (B-factor) below the threshold in either structure are left out, "
        "otherwise the flexible low-confidence regions dominate"
    ),
    unit="A",
    parameters={"min_plddt": MIN_PLDDT},
)
def seed_ca_rmsd(ctx: PairContext):
    data = [ctx.context(structure).ca_data() for structure in ctx.structures]
    values = (_confident_rmsd(first, second) for first, second in combinations(data, 2))
    return [value for value in values if value is not None]


def _confident_rmsd(first: tuple[np.ndarray, np.ndarray], second: tuple[np.ndarray, np.ndarray]) -> float | None:
    """The RMSD over the residues that are confident in both structures, or None if they cannot be compared."""
    (coordinates_a, plddt_a), (coordinates_b, plddt_b) = first, second
    if len(coordinates_a) != len(coordinates_b):
        return None
    confident = (plddt_a >= MIN_PLDDT) & (plddt_b >= MIN_PLDDT)
    if confident.sum() < MIN_RESIDUES:
        return None
    return kabsch_rmsd(coordinates_a[confident], coordinates_b[confident])
