"""PLIP (Protein-Ligand Interaction Profiler) on the active sites of a structure: the interactions of each ncAA-AMP with the protein.

PLIP reads a PDB file, adds hydrogens with Open Babel, and finds hydrogen bonds, hydrophobic contacts, pi-stacking, pi-cation
interactions, salt bridges and halogen bonds by distances and angles. What is handed to it here:

* **the receptor**: the protein chains of the structure. The tRNA is left out on purpose: PLIP would treat each tRNA chain
  as a 1,500-atom ligand and take minutes per structure (0.1 s without it); so the interactions of the ncAA-AMP with the tRNA are not counted.
* **one ligand at a time**: the ncAA-AMP of one active site, written as residue ``LIG``; the second site's ligand is left out of that run, so the
  two sites do not influence each other.
* **no water**: Boltz writes none, so there are no water bridges (they are not a metric).

Open Babel perceives the bonds, bond orders and charges of the ligand from its geometry (the .cif has no bonds), so aromatic rings and
charged groups come from the coordinates, not from the SMILES.

Each interaction is attributed to the ligand atoms it involves, so it can be counted for the whole ligand and for the ncAA **side chain** alone
(an interaction counts for the side chain when at least one of its ligand atoms is a side-chain atom). The atoms are found through the serial numbers
of the PDB lines written here (the ligand atoms follow the receptor, in the order of the SMILES, like in the .cif).

The result of a structure is made once and kept on the context, so the 16 PLIP metrics share one PLIP run per site.
"""

from __future__ import annotations

from dataclasses import dataclass
from numbers import Integral

from core.boltz.metrics.contexts import StructureContext
from core.boltz.metrics.sites import Site, structure_sites

LIGAND_RESIDUE = "LIG"  # the 3-letter residue name PDB lines allow (Boltz writes LIG1)

# our interaction types -> the PLIP result lists that make them up (no water bridges: there is no water; no metal complexes: PLIP only looks for
# protein atoms that coordinate a metal that belongs to the ligand, which is not the Mg2+ - ncAA-AMP contact)
PLIP_LISTS = {
    "hbonds": ("hbonds_ldon", "hbonds_pdon"),
    "hydrophobic": ("hydrophobic_contacts",),
    "pi_stacking": ("pistacking",),
    "pi_cation": ("pication_laro", "pication_paro"),
    "salt_bridges": ("saltbridge_lneg", "saltbridge_pneg"),
    "halogen_bonds": ("halogen_bonds",),
}
TYPES = tuple(PLIP_LISTS)


@dataclass(frozen=True)
class SiteInteractions:
    """What PLIP found for one active site."""

    counts: dict[str, int]  # type -> number of interactions of the ligand
    side_counts: dict[str, int]  # type -> number that involve at least one side-chain atom
    residues: frozenset[str]  # the protein residues in any interaction ("A:297 GLU")
    side_residues: frozenset[str]  # ... in an interaction of the side chain

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    @property
    def side_total(self) -> int:
        return sum(self.side_counts.values())


def site_interactions(ctx: StructureContext) -> tuple[SiteInteractions, ...]:
    """The PLIP interactions of each active site of a structure (calculated once per structure)."""
    return ctx.cached("plip", lambda: _run(ctx))


# ---------------------------------------------------------------------------
# PLIP itself
# ---------------------------------------------------------------------------

_ready = False


def _prepare_plip() -> None:
    """Import PLIP and make it usable here (once per process)."""
    global _ready
    if _ready:
        return
    from openbabel import pybel

    # PLIP stores the InChIKey of every ligand. The Open Babel build that comes with PLIP has no InChI support and fails on it, so the key is left empty.
    original_write = pybel.Molecule.write

    def write(self, format="smi", filename=None, overwrite=False, opt=None):
        return "" if format == "inchikey" else original_write(self, format, filename, overwrite, opt)

    pybel.Molecule.write = write
    from plip.basic import config

    config.QUIET = True
    config.NOFIX = True  # no repair of the PDB (it would need more packages and files)
    _ready = True


def _receptor_lines(ctx: StructureContext) -> tuple[list[str], int]:
    """The PDB lines of the protein chains, and the number of atoms written (the serial numbers go 1..n)."""

    def make():
        lines, serial = [], 0
        for chain_id in ctx.chain_ids("protein"):
            for residue in ctx.model[chain_id]:
                record = "HETATM" if residue.id[0].strip() else "ATOM"
                for atom in residue:
                    serial += 1
                    lines.append(_pdb_line(record, serial, atom.get_name(), residue.get_resname(), chain_id, residue.id[1], atom.coord, atom.get_bfactor(), atom.element))
        return lines, serial

    return ctx.cached("plip_receptor", make)


def _pdb_line(record: str, serial: int, name: str, resname: str, chain: str, resseq: int, xyz, bfactor: float, element: str) -> str:
    atom_name = f" {name:<3}" if len(element) == 1 and len(name) < 4 else f"{name:<4}"
    return (f"{record:<6}{serial:>5} {atom_name} {resname:>3} {chain}{resseq:>4}    {xyz[0]:8.3f}{xyz[1]:8.3f}{xyz[2]:8.3f}"
            f"{1.0:6.2f}{bfactor:6.2f}          {element.upper():>2}")


def _run(ctx: StructureContext) -> tuple[SiteInteractions, ...]:
    _prepare_plip()
    sites = structure_sites(ctx)
    receptor, n_receptor = _receptor_lines(ctx)
    return tuple(_run_site(ctx, receptor, n_receptor, site) for site in sites.sites)


def _run_site(ctx: StructureContext, receptor: list[str], n_receptor: int, site: Site) -> SiteInteractions:
    from plip.structure.preparation import PDBComplex

    ligand = [
        _pdb_line("HETATM", n_receptor + i + 1, atom.get_name(), LIGAND_RESIDUE, site.ligand_chain, 1, atom.coord, atom.get_bfactor(), atom.element)
        for i, atom in enumerate(ctx.model[site.ligand_chain].get_atoms())
    ]
    complex_ = PDBComplex()
    complex_.load_pdb("\n".join([*receptor, *ligand, "END"]) + "\n", as_string=True)
    found = [ligand_ for ligand_ in complex_.ligands if ligand_.hetid == LIGAND_RESIDUE]
    if len(found) != 1:
        raise ValueError(f"PLIP found {len(found)} ligands named {LIGAND_RESIDUE} in the site of chain {site.ligand_chain}, expected one")
    complex_.characterize_complex(found[0])
    interaction_set = next(iter(complex_.interaction_sets.values()))
    first = n_receptor + 1
    side_chain = {first + index for index in site.moieties.side_chain}
    return _summarise(interaction_set, range(first, first + len(ligand)), side_chain)


def _summarise(interaction_set, ligand_serials, side_chain_serials: set[int]) -> SiteInteractions:
    counts = dict.fromkeys(TYPES, 0)
    side_counts = dict.fromkeys(TYPES, 0)
    residues, side_residues = set(), set()
    ligand = set(ligand_serials)
    for kind, list_names in PLIP_LISTS.items():
        for list_name in list_names:
            for interaction in getattr(interaction_set, list_name):
                atoms = ligand_atoms(interaction, ligand)
                if not atoms:
                    continue
                counts[kind] += 1
                label = _residue_label(interaction)
                if label:
                    residues.add(label)
                if atoms & side_chain_serials:
                    side_counts[kind] += 1
                    if label:
                        side_residues.add(label)
    return SiteInteractions(counts, side_counts, frozenset(residues), frozenset(side_residues))


def ligand_atoms(interaction, ligand_serials: set[int]) -> set[int]:
    """The serial numbers of the ligand atoms an interaction involves: every ``*_orig_idx`` field of the interaction, and the ``atoms_orig_idx``
    of its rings and charged groups, that is the serial number of a ligand atom (the protein's atoms have other numbers)."""
    fields = interaction._asdict() if hasattr(interaction, "_asdict") else vars(interaction)
    serials: set[int] = set()
    for key, value in fields.items():
        if key.endswith("_orig_idx") and isinstance(value, Integral):
            serials.add(int(value))
        elif hasattr(value, "atoms_orig_idx"):
            serials.update(int(i) for i in value.atoms_orig_idx)
    return serials & ligand_serials


def _residue_label(interaction) -> str | None:
    """"A:297 GLU": the protein residue of an interaction (None for one without, such as a metal complex)."""
    chain, number, name = getattr(interaction, "reschain", None), getattr(interaction, "resnr", None), getattr(interaction, "restype", None)
    if chain is None or number is None or name is None:
        return None
    return f"{chain}:{number} {name}"
