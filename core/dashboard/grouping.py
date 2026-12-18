"""What the dashboard's diagrams are coloured by: an attribute of the pair (i.e. of its job), such as the parent scaffold.

A ``Grouping`` gives every job a group (``index_of``), every group a colour, and the page its legend. The colours do not depend on the filters: the groups
are ordered by how many jobs of the whole screen are in them, so "the scaffold with most jobs" is the same colour whatever is selected. The organisms keep the
colour they have on every other page of the app.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from core.analysis.figures import category_color
from core.dashboard.filters import COLOUR_CHOICES, UNKNOWN_ORGANISM
from core.organisms import organism_color


def job_key(job, by: str) -> str:
    """The group of a job (``core.dashboard.data.JobRow``) when the diagrams are coloured by `by` (a key of COLOUR_CHOICES)."""
    if by == "organism":
        return job.organism or UNKNOWN_ORGANISM
    if by == "scaffold":
        return job.parent_scaffold
    if by == "derived_from":
        return (job.derived_from or "no parent").replace("_", " ")
    if by == "wildtype":
        return "wild type" if job.is_wildtype else "variant"
    if by == "measured":
        return "measured in the lab" if job.measured_runs > 0 else "not measured"
    if by == "substrate_form":
        return job.substrate_form
    if by == "oligomeric_state":
        return job.oligomeric_state
    if by == "campaign":
        return job.campaign
    if by == "tier":
        return job.ordering_tier or "no tier"
    raise ValueError(f"unknown colouring {by!r}")


@dataclass
class Grouping:
    by: str
    label: str  # what it is coloured by, in words
    keys: list[str]  # every group of the screen, the biggest first
    colors: list[str]  # the colour of each group, in the same order

    def index_of(self, job) -> int:
        return self._index[job_key(job, self.by)]

    def key_of(self, index: int) -> str:
        return self.keys[index]

    def legend(self, jobs: list) -> list[dict]:
        """The groups that are in `jobs`, with their colour and the number of jobs, in the order of the groups."""
        counts = Counter(job_key(job, self.by) for job in jobs)
        return [{"label": key, "color": self.colors[i], "n": counts[key]} for i, key in enumerate(self.keys) if counts.get(key)]

    def __post_init__(self) -> None:
        self._index = {key: i for i, key in enumerate(self.keys)}


def make_grouping(by: str, all_jobs: list) -> Grouping | None:
    """The grouping for the colouring `by` ("none" or "" = no colouring), from every job of the screen so that the colours stay the same whatever is selected."""
    if not by or by == "none":
        return None
    counts = Counter(job_key(job, by) for job in all_jobs)
    keys = [key for key, _ in sorted(counts.items(), key=lambda row: (-row[1], row[0]))]
    if by == "organism":
        colors = [organism_color(None if key == UNKNOWN_ORGANISM else key) for key in keys]
    else:
        colors = [category_color(i) for i in range(len(keys))]
    return Grouping(by, COLOUR_CHOICES[by], keys, colors)
