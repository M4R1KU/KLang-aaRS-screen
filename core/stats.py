"""Mean and standard deviation of a few values, as the Boltz summaries and metrics report them."""

from __future__ import annotations

import statistics
from typing import NamedTuple


class Statistics(NamedTuple):
    n: int
    mean: float
    sd: float | None  # sample SD; empty for a single value
    minimum: float
    maximum: float


def mean_sd(values: list[float]) -> tuple[float | None, float | None]:
    """(mean, sample SD) of the values; the SD is None for a single value, both are None for no values."""
    if not values:
        return None, None
    return statistics.fmean(values), (statistics.stdev(values) if len(values) > 1 else None)


def describe(values: list[float]) -> Statistics:
    """Count, mean, SD, minimum and maximum of at least one value."""
    mean, sd = mean_sd(values)
    return Statistics(len(values), mean, sd, min(values), max(values))
