"""The filters of the dashboard: parsed from the query string, applied to the job rows read from the Boltz tables (``core.dashboard.data``).

Every filter works on the attributes of a job (a synthetase / substrate pair in one campaign, form and state); the
predictions follow their job. Empty means "no filter".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlencode

from core.appsettings import get
from core.models.catalog import SUBSTRATE_PARENTS

UNKNOWN_ORGANISM = "(unknown)"
WILDTYPE_CHOICES = {"include": "include", "exclude": "exclude", "only": "only wild-type"}
MEASURED_CHOICES = {"any": "any", "yes": "measured in the lab", "no": "not measured yet"}
# jobs whose protein sequence or tRNA no longer matches the synthetase's (boltz_job.outdated_reason)
OUTDATED_CHOICES = {"exclude": "exclude", "include": "include", "only": "only outdated"}
SCORE_CHOICES = {
    "ligand_iptm": "ligand ipTM",
    "iptm": "ipTM",
    "confidence_score": "confidence score",
    "complex_plddt": "complex pLDDT",
}


def default_score() -> str:
    """The score the pair graphs start with (the setting dashboard.default_score)."""
    return get("dashboard.default_score")


XSCALE_CHOICES = {"log": "log", "linear": "linear"}  # the x axis of the predicted-against-measured graph
# what the diagrams can be coloured by (an attribute of the pair, i.e. of its job; "none" = one colour): see core.dashboard.grouping
DEFAULT_COLOUR = "organism"
COLOUR_CHOICES = {
    "organism": "origin organism",
    "scaffold": "parent scaffold",
    "derived_from": "substrate parent amino acid",
    "wildtype": "wild type or variant",
    "measured": "measured in the lab or not",
    "substrate_form": "substrate form",
    "oligomeric_state": "oligomeric state",
    "campaign": "campaign",
    "tier": "substrate tier",
    "none": "no colouring",
}


@dataclass(frozen=True)
class Filters:
    organisms: tuple[str, ...] = ()  # the origin organism of the construct; UNKNOWN_ORGANISM for none recorded
    campaign: str = ""
    substrate_form: str = ""
    oligomeric_state: str = ""
    synthetase: str = ""  # part of the synthetase name
    substrate: str = ""  # part of the substrate abbreviation / name
    derived_from: str = ""  # the substrate's parent amino acid (SUBSTRATE_PARENTS)
    wildtype: str = "include"  # a key of WILDTYPE_CHOICES
    measured: str = "any"  # a key of MEASURED_CHOICES: whether the pair has plate-reader results
    outdated: str = "exclude"  # a key of OUTDATED_CHOICES
    complete_only: bool = False  # only jobs that have all their planned predictions
    score: str = field(default_factory=default_score)  # which score the pair graphs use (a view option, not a filter)
    xscale: str = "log"  # a key of XSCALE_CHOICES (a view option)
    colour_by: str = DEFAULT_COLOUR  # a key of COLOUR_CHOICES: what the diagrams are coloured by (a view option; the analysis page has its own "colour")

    @classmethod
    def from_query(cls, params) -> "Filters":
        """From a query string (Starlette QueryParams or any mapping with get / getlist); unknown values are ignored."""
        def text(name: str) -> str:
            return (params.get(name) or "").strip()

        def choice(name: str, allowed, default: str) -> str:
            return text(name) if text(name) in allowed else default

        return cls(
            organisms=tuple(value for value in params.getlist("organism") if value),
            campaign=text("campaign"),
            substrate_form=text("substrate_form"),
            oligomeric_state=text("oligomeric_state"),
            synthetase=text("synthetase"),
            substrate=text("substrate"),
            derived_from=choice("derived_from", SUBSTRATE_PARENTS, ""),
            wildtype=choice("wildtype", WILDTYPE_CHOICES, "include"),
            measured=choice("measured", MEASURED_CHOICES, "any"),
            outdated=choice("outdated", OUTDATED_CHOICES, "exclude"),
            complete_only=text("complete_only") in {"1", "on", "true"},
            score=choice("score", SCORE_CHOICES, default_score()),
            xscale=choice("xscale", XSCALE_CHOICES, "log"),
            colour_by=choice("colour_by", COLOUR_CHOICES, DEFAULT_COLOUR),
        )

    def query_string(self) -> str:
        """The filters as a query string (only what differs from the defaults), for the address bar."""
        pairs = [("organism", organism) for organism in self.organisms]
        for name in ("campaign", "substrate_form", "oligomeric_state", "synthetase", "substrate", "derived_from"):
            if getattr(self, name):
                pairs.append((name, getattr(self, name)))
        if self.wildtype != "include":
            pairs.append(("wildtype", self.wildtype))
        if self.measured != "any":
            pairs.append(("measured", self.measured))
        if self.outdated != "exclude":
            pairs.append(("outdated", self.outdated))
        if self.complete_only:
            pairs.append(("complete_only", "1"))
        if self.score != default_score():
            pairs.append(("score", self.score))
        if self.xscale != "log":
            pairs.append(("xscale", self.xscale))
        if self.colour_by != DEFAULT_COLOUR:
            pairs.append(("colour_by", self.colour_by))
        return urlencode(pairs)

    def matches(self, job) -> bool:
        """Whether a job row (``core.dashboard.data.JobRow``) passes the filters."""
        if self.organisms and (job.organism or UNKNOWN_ORGANISM) not in self.organisms:
            return False
        for attribute, value in (
            (job.campaign, self.campaign), (job.substrate_form, self.substrate_form), (job.oligomeric_state, self.oligomeric_state),
            (job.derived_from, self.derived_from),
        ):
            if value and attribute != value:
                return False
        if self.synthetase and self.synthetase.lower() not in job.synthetase_name.lower():
            return False
        if self.substrate and self.substrate.lower() not in job.substrate_label.lower():
            return False
        if self.outdated == "exclude" and job.outdated:
            return False
        if self.outdated == "only" and not job.outdated:
            return False
        if self.wildtype == "exclude" and job.is_wildtype:
            return False
        if self.wildtype == "only" and not job.is_wildtype:
            return False
        if self.measured == "yes" and job.measured_runs <= 0:
            return False
        if self.measured == "no" and job.measured_runs > 0:
            return False
        if self.complete_only and job.done_predictions < job.expected_predictions:
            return False
        return True

    def descriptions(self) -> list[str]:
        """The active filters in words, for the line above the graphs."""
        found = []
        if self.organisms:
            found.append("organism: " + ", ".join(self.organisms))
        for label, value in (
            ("campaign", self.campaign), ("form", self.substrate_form), ("state", self.oligomeric_state),
            ("synthetase contains", self.synthetase), ("substrate contains", self.substrate),
            ("derived from", self.derived_from.replace("_", " ")),
        ):
            if value:
                found.append(f"{label}: {value}")
        if self.wildtype != "include":
            found.append(f"wild-type: {WILDTYPE_CHOICES[self.wildtype]}")
        if self.measured != "any":
            found.append(MEASURED_CHOICES[self.measured])
        if self.outdated != "exclude":
            found.append(f"outdated jobs: {OUTDATED_CHOICES[self.outdated]}")
        if self.complete_only:
            found.append("complete jobs only")
        return found
