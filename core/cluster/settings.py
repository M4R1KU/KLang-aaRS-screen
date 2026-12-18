"""What the job creator is asked to do."""

from __future__ import annotations

from dataclasses import dataclass, field

from core.appsettings import get

from core.cluster.pair_filter import PairFilter
from core.cluster.selection import DEFAULT_SELECTOR, PAIR_SELECTORS
from core.prediction.errors import BoltzError

MISSING_MSA_POLICIES = ("require", "skip", "server", "single")


@dataclass
class Settings:
    selector: str = DEFAULT_SELECTOR  # a fixed selector of selection.py ...
    pair_filter: PairFilter | None = None  # ... or a composable filter (pair_filter.py), which then decides the pairs and `selector` is not used
    predictions_per_pair: int = field(default_factory=lambda: get("boltz.predictions_per_pair"))  # independent Boltz predictions (random seeds) per pair
    sampling_steps: int = field(default_factory=lambda: get("boltz.sampling_steps"))  # Boltz default is 200
    # Boltz's --recycling_steps (its default is 3). None = leave the flag out, so the job is the same as before the option existed. A number makes the jobs
    # their own jobs (name suffix "__recN", part of the job's identity) that belong in a campaign of their own
    recycling_steps: int | None = None
    oligomeric_state: str | None = None  # None = the synthetase's recorded state
    substrate_form: str = "free"
    # no cached MSA for a synthetase in the local cache: "require" it anyway (the job refers to
    # msa/<hash>.csv, which has to be copied to the cluster; the runner marks the job failed if the file
    # is not there), "skip" its pairs, use the public MSA "server", or run "single"-sequence
    missing_msa: str = field(default_factory=lambda: get("boltz.missing_msa"))


def check_settings(settings: Settings) -> None:
    """Raise BoltzError for a setting the job creator cannot work with."""
    if settings.pair_filter is None and settings.selector not in PAIR_SELECTORS:
        raise BoltzError(f"unknown pair selector '{settings.selector}' (choose from {', '.join(PAIR_SELECTORS)})")
    if settings.missing_msa not in MISSING_MSA_POLICIES:
        raise BoltzError(f"unknown policy '{settings.missing_msa}' for missing MSAs")
    if settings.predictions_per_pair < 1 or settings.sampling_steps < 1:
        raise BoltzError("predictions per pair and sampling steps must be at least 1")
    if settings.recycling_steps is not None and settings.recycling_steps < 1:
        raise BoltzError("recycling steps must be at least 1 (leave them out for the Boltz default)")
