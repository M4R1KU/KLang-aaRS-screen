"""Pocket contacts of the parts of the ncAA-AMP: the side chain (the ncAA, the part that differs between substrates) and the adenylate.

The same contact as ``ligand_pocket_contacts`` (a residue touches when any of its atoms is within 4 A of an atom), but counted
separately for the parts of the ligand, so the adenylate, which is the same in every pair, does not hide how the pocket holds the
side chain. Also here: the number of atom pairs of the side chain with the protein, and the contacting residues counted in four
classes. All are the mean over the two active sites of the structure (see ``core/boltz/metrics/sites.py``).
"""

from __future__ import annotations

from core.boltz.metrics.contexts import StructureContext
from core.boltz.metrics.registry import structure_metric
from core.boltz.metrics.sites import CONTACT_CUTOFF_A, CLASH_CUTOFF_A, site_result, structure_sites

_PARAMETERS_A = {"cutoff_a": CONTACT_CUTOFF_A, "sites": "mean of the two active sites"}
_PARAMETERS_CLASH = {"clash_cutoff_a": CLASH_CUTOFF_A, "sites": "mean of the two active sites"}


@structure_metric(
    "sidechain_pocket_contacts",
    description=(
        "Number of protein residues with an atom within the cutoff of an atom of the ncAA side chain (the aminoacyl group without "
        "its alpha carbon, alpha amine and carbonyl), mean over the two active sites; the residues of each site are in the detail"
    ),
    unit="residues",
    parameters=_PARAMETERS_A,
    forms=("amp",),
)
def sidechain_pocket_contacts(ctx: StructureContext):
    residues = _residues_in_contact_by_site(ctx, "side_chain")
    labels = structure_sites(ctx).protein.residue_labels
    return site_result([len(r) for r in residues], residues=[[labels[i] for i in r] for r in residues])


@structure_metric(
    "sidechain_pocket_clashes",
    description=(
        f"Number of protein residues with an atom within the clash cutoff ({CLASH_CUTOFF_A} A) of an atom of the ncAA side chain (the aminoacyl group "
        "without its alpha carbon, alpha amine and carbonyl), mean over the two active sites; the residues of each site are in the detail. "
        "The closest contacts: steric overlaps, and also hydrogen-bond partners"
    ),
    unit="residues",
    parameters=_PARAMETERS_CLASH,
    forms=("amp",),
)
def sidechain_pocket_clashes(ctx: StructureContext):
    residues = _residues_in_contact_by_site(ctx, "side_chain", CLASH_CUTOFF_A)
    labels = structure_sites(ctx).protein.residue_labels
    return site_result([len(r) for r in residues], residues=[[labels[i] for i in r] for r in residues])


@structure_metric(
    "adenylate_pocket_contacts",
    description=(
        "Number of protein residues with an atom within the cutoff of an atom of the adenylate part of the ncAA-AMP (phosphate, ribose, "
        "adenine), mean over the two active sites: how well the constant anchor sits in the pocket"
    ),
    unit="residues",
    parameters=_PARAMETERS_A,
    forms=("amp",),
)
def adenylate_pocket_contacts(ctx: StructureContext):
    return site_result([len(r) for r in _residues_in_contact_by_site(ctx, "adenylate")])


def _residues_in_contact_by_site(ctx: StructureContext, part: str, cutoff = CONTACT_CUTOFF_A) -> list[list[int]]:
    """For each active site: the indices of the protein residues near the atoms of a part of its ligand."""
    sites = structure_sites(ctx)
    return [sites.protein.residues_near(site.part_coordinates(part), cutoff) for site in sites.sites]


# ---------------------------------------------------------------------------
# atom pairs
# ---------------------------------------------------------------------------


@structure_metric(
    "sidechain_atom_contacts",
    description=(
        "Number of pairs of a heavy atom of the ncAA side chain and a heavy atom of the protein within the cutoff (how tightly the pocket "
        "packs around the side chain), mean over the two active sites; the closest distance of each site is in the detail"
    ),
    unit="atom pairs",
    parameters=_PARAMETERS_A,
    forms=("amp",),
)
def sidechain_atom_contacts(ctx: StructureContext):
    sites = structure_sites(ctx)
    counts, closest = [], []
    for site in sites.sites:
        side_chain = site.part_coordinates("side_chain")
        counts.append(int(sum(sites.protein.tree.query_ball_point(side_chain, r=CONTACT_CUTOFF_A, return_length=True))))
        closest.append(round(float(sites.protein.tree.query(side_chain)[0].min()), 2))
    return site_result(counts, closest=closest)


# ---------------------------------------------------------------------------
# the contacting residues in four classes (they add up to sidechain_pocket_contacts)
# ---------------------------------------------------------------------------

RESIDUE_CLASSES = {
    "aromatic": ("PHE", "TRP", "TYR", "HIS"),
    "aliphatic": ("ALA", "VAL", "LEU", "ILE", "MET", "PRO", "GLY", "CYS"),
    "polar": ("SER", "THR", "ASN", "GLN"),
    "charged": ("ASP", "GLU", "LYS", "ARG"),
}
_CLASS_OF = {residue: name for name, residues in RESIDUE_CLASSES.items() for residue in residues}


def _class_counts(ctx: StructureContext) -> list[dict[str, int]]:
    """For each site: how many of the residues near the side chain are in each class."""
    return ctx.cached("sidechain_residue_classes", lambda: [_count_classes(structure_sites(ctx), r) for r in _residues_in_contact_by_site(ctx, "side_chain")])


def _count_classes(sites, residues: list[int]) -> dict[str, int]:
    counts = dict.fromkeys(RESIDUE_CLASSES, 0)
    for index in residues:
        name = sites.protein.residue_names[index]
        if name not in _CLASS_OF:
            raise ValueError(f"residue {sites.protein.residue_labels[index]} is not one of the 20 standard amino acids, so it is in none of the classes")
        counts[_CLASS_OF[name]] += 1
    return counts


def _register_class_metric(name: str, residues: tuple[str, ...]) -> None:
    @structure_metric(
        f"sidechain_contacts_{name}",
        description=(
            f"Number of {name} protein residues ({', '.join(residues)}) with an atom within the cutoff of an atom of the ncAA side chain, "
            "mean over the two active sites; the four classes add up to sidechain_pocket_contacts"
        ),
        unit="residues",
        parameters={**_PARAMETERS_A, "residues": list(residues)},
        forms=("amp",),
    )
    def metric(ctx: StructureContext):
        return site_result([counts[name] for counts in _class_counts(ctx)])

    metric.__name__ = f"sidechain_contacts_{name}"


for _name, _residues in RESIDUE_CLASSES.items():
    _register_class_metric(_name, _residues)
