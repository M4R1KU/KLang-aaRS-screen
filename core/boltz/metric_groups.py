"""The categories of the structure metrics, for the lists the user filters or reads them in (the feature chooser of the analysis page, the
histograms of the dashboard). Plain names only, so the web pages do not import the metric code (RDKit, PLIP).

A metric belongs to a category by its name. At present there is one extra category: the PLIP interactions (``plip_*``), the protein-ligand
interactions that PLIP finds in the active sites (``core/boltz/metrics/plip_runner.py``); every other structure metric is a "structure metric".
"""

from __future__ import annotations

PLIP_PREFIX = "plip_"
PLIP_GROUP = "plip"

# the interaction types PLIP reports, in the order they are listed: name part -> label
PLIP_TYPES = {
    "hbonds": "H-bonds",
    "hydrophobic": "hydrophobic contacts",
    "pi_stacking": "π-stacking",
    "pi_cation": "π-cation",
    "salt_bridges": "salt bridges",
    "halogen_bonds": "halogen bonds",
}


def is_plip_metric(name: str) -> bool:
    return name.startswith(PLIP_PREFIX)


def plip_label(name: str) -> str:
    """A readable label of a PLIP metric ("plip_sidechain_hbonds" -> "side chain H-bonds"); other names are returned with spaces."""
    if not is_plip_metric(name):
        return name.replace("_", " ")
    rest = name[len(PLIP_PREFIX):]
    side_chain = rest.startswith("sidechain_")
    rest = rest.removeprefix("sidechain_")
    base = {**PLIP_TYPES, "interactions": "interactions (all types)", "interacting_residues": "interacting residues"}.get(rest)
    if base is None:
        return name.replace("_", " ")
    return f"side chain {base}" if side_chain else base


def structure_metric_order(name: str) -> tuple:
    """Sort key of the structure metrics: the PLIP metrics of the whole ligand before those of the side chain, in the order of PLIP_TYPES; the others by name."""
    if is_plip_metric(name):
        rest = name.removeprefix(PLIP_PREFIX).removeprefix("sidechain_")
        types = list(PLIP_TYPES)
        return (name.startswith(PLIP_PREFIX + "sidechain_"), types.index(rest) if rest in types else len(types), name)
    return (False, 0, name)
