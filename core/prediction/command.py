"""The ``boltz predict`` flags that define the conditions of a job (the same for every machine)."""

from __future__ import annotations


def boltz_options(use_msa_server: bool) -> list[str]:
    """The ``boltz predict`` flags that define the conditions of a run (the same for every machine)."""
    options = ["--use_potentials"]
    if use_msa_server:
        options.append("--use_msa_server")
    return options
