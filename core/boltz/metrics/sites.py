"""The active sites of a structure: what the metrics of the ncAA-AMP (the "amp" jobs) measure.

A Boltz structure of a PylRS dimer holds two active sites, one ncAA-AMP in each protomer. Both are predictions of the same
thing, so a metric calculated from the sites gives **the mean of the two sites** as its value and the value of each site in
its ``detail`` (``{"sites": [site 0, site 1], ...}``). The older metrics (``ligand_plddt``, ``ligand_pocket_contacts``,
``posebusters_*``) look at the first site only; see docs/boltz.md.

``structure_sites(ctx)`` reads the arrays the site metrics share (the protein atoms, and for each ligand chain its coordinates and
the parts of the aminoacyl-AMP) once per structure: it is kept on the context, so all site metrics calculated in one pass over
a structure share it. The arrays must not be changed.

Two sets of atoms are kept apart: the **protein** (contacts, residue classes) and the **environment** of a ligand, which also holds
the tRNA and the Mg2+ ions (what shields a ligand atom from the solvent: burial, free space).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

import numpy as np

from core.boltz.metrics.contexts import StructureContext
from core.boltz.metrics.ligand import Moieties, ligand_atoms, ligand_smiles, moieties_of
from core.boltz.metrics.surface import radii_of

CONTACT_CUTOFF_A = 4.0  # an atom this close counts as touching (also the cutoff of ligand_pocket_contacts)
CLASH_CUTOFF_A = 2.9  # an atom this close counts as clashing

@dataclass(frozen=True, eq=False)
class ProteinAtoms:
    """All heavy atoms of the protein chains (the tRNA, the ions and the ligands are not in it), as parallel arrays."""

    coordinates: np.ndarray  # n x 3
    elements: np.ndarray  # n, upper case ("C", "N", ...)
    chain_ids: np.ndarray  # n
    residue_index: np.ndarray  # n: the index into residue_labels / residue_names of the atom's residue
    residue_labels: tuple[str, ...]  # "A:12 TYR", the format of the detail of ligand_pocket_contacts
    residue_names: tuple[str, ...]  # "TYR"
    residue_plddt: np.ndarray  # per residue: its pLDDT (0-100), the B-factor Boltz writes on every atom of the residue (the mean of its atoms)

    @cached_property
    def tree(self):
        from scipy.spatial import cKDTree

        return cKDTree(self.coordinates)

    @cached_property
    def polar_tree(self):
        """A KD-tree of the nitrogen and oxygen atoms of the protein (the partners of a hydrogen bond)."""
        from scipy.spatial import cKDTree

        return cKDTree(self.coordinates[np.isin(self.elements, ("N", "O"))])

    def atoms_near(self, coordinates: np.ndarray, cutoff: float) -> np.ndarray:
        """The sorted indices of the protein atoms within `cutoff` (inclusive) of any of the points."""
        if len(coordinates) == 0:
            return np.array([], dtype=int)
        found = self.tree.query_ball_point(coordinates, r=cutoff)
        return np.unique(np.concatenate([np.asarray(f, dtype=int) for f in found])) if any(len(f) for f in found) else np.array([], dtype=int)

    def residues_near(self, coordinates: np.ndarray, cutoff: float = CONTACT_CUTOFF_A) -> list[int]:
        """The sorted indices of the residues with an atom within `cutoff` of any of the points."""
        return sorted(set(self.residue_index[self.atoms_near(coordinates, cutoff)].tolist()))


@dataclass(frozen=True, eq=False)
class Environment:
    """Every heavy atom that is not a ligand: protein, tRNA and Mg2+ ions, as parallel arrays (what packs around a ligand)."""

    coordinates: np.ndarray  # n x 3
    elements: np.ndarray  # n, upper case

    @cached_property
    def radii(self) -> np.ndarray:
        return radii_of(self.elements)

    @cached_property
    def tree(self):
        from scipy.spatial import cKDTree

        return cKDTree(self.coordinates)

    @cached_property
    def radius_trees(self) -> tuple[tuple[float, object], ...]:
        """One KD-tree per distinct van der Waals radius, to ask "is this point inside any atom's radius + probe?" quickly."""
        from scipy.spatial import cKDTree

        return tuple((float(radius), cKDTree(self.coordinates[self.radii == radius])) for radius in np.unique(self.radii))

    def near(self, points: np.ndarray, cutoff: float) -> np.ndarray:
        """The sorted indices of the atoms within `cutoff` of any of the points."""
        found = self.tree.query_ball_point(points, r=cutoff)
        return np.unique(np.concatenate([np.asarray(f, dtype=int) for f in found])) if any(len(f) for f in found) else np.array([], dtype=int)

    def blocked(self, points: np.ndarray, probe: float) -> np.ndarray:
        """For each point: whether a probe of this radius centred there would overlap an atom (distance < atom radius + probe)."""
        blocked = np.zeros(len(points), dtype=bool)
        for radius, tree in self.radius_trees:
            blocked |= tree.query_ball_point(points, r=radius + probe, return_length=True) > 0
        return blocked


@dataclass(frozen=True, eq=False)
class Site:
    """One active site: a ligand chain, the protein chain it sits in and the parts of its ligand."""

    index: int  # 0 for the first ligand chain (protomer 0), 1 for the second
    ligand_chain: str
    protein_chain: str  # the protein chain with most atoms within the contact cutoff of the ligand
    moieties: Moieties
    coordinates: np.ndarray  # the ligand's atoms (n x 3), in the order of its SMILES
    elements: tuple[str, ...]
    smiles: str  # the SMILES of this ligand chain (the atom indices of `moieties` refer to it)

    def part_coordinates(self, part: str) -> np.ndarray:
        """The coordinates of the atoms of a part: "backbone", "side_chain" or "adenylate"."""
        return self.coordinates[list(self.moieties.part(part))]


@dataclass(frozen=True, eq=False)
class TrnaEnd:
    """The last residue of a tRNA chain (A76, the one that gets the amino acid) and the two hydroxyl oxygens that can take it."""

    chain_id: str
    residue: str  # residue name, "A"
    o2: np.ndarray | None  # coordinates of O2', None if the atom is not there
    o3: np.ndarray | None  # coordinates of O3'


@dataclass(frozen=True, eq=False)
class Sites:
    protein: ProteinAtoms
    environment: Environment
    sites: tuple[Site, ...]
    trna_ends: tuple[TrnaEnd, ...]  # one per tRNA chain
    magnesium: np.ndarray  # the Mg2+ ions (n x 3, none: 0 x 3); a Mg chain does not belong to a site by its index, so they are not assigned


def structure_sites(ctx: StructureContext) -> Sites:
    """The protein atoms and the active sites of a structure (made once per structure, shared by the site metrics)."""
    return ctx.cached("sites", lambda: _read_sites(ctx))


def _read_sites(ctx: StructureContext) -> Sites:
    protein = _read_protein(ctx)
    ligand_chains = ctx.chain_ids("substrate")
    if not ligand_chains:
        raise ValueError("the job has no substrate chain")
    environment = _read_environment(ctx, protein)
    sites = tuple(_read_site(ctx, protein, index, chain) for index, chain in enumerate(ligand_chains))
    return Sites(protein, environment, sites, _read_trna_ends(ctx), _read_magnesium(ctx))


def _read_trna_ends(ctx: StructureContext) -> tuple[TrnaEnd, ...]:
    ends = []
    for chain_id in ctx.chain_ids("trna"):
        residues = list(ctx.model[chain_id])
        if not residues:
            continue
        last = residues[-1]
        atom = lambda name: np.array(last[name].coord, dtype=float) if name in last else None
        ends.append(TrnaEnd(chain_id, last.get_resname(), atom("O2'"), atom("O3'")))
    return tuple(ends)


def _read_magnesium(ctx: StructureContext) -> np.ndarray:
    atoms = [atom.coord for chain_id in ctx.chain_ids("mg") for atom in ctx.model[chain_id].get_atoms()]
    return np.array(atoms, dtype=float).reshape(-1, 3)


def _read_environment(ctx: StructureContext, protein: ProteinAtoms) -> Environment:
    """The protein atoms plus the atoms of the tRNA chains and the Mg2+ ions."""
    coordinates, elements = [protein.coordinates], [protein.elements]
    for role in ("trna", "mg"):
        atoms = [atom for chain_id in ctx.chain_ids(role) for atom in ctx.model[chain_id].get_atoms()]
        if atoms:
            coordinates.append(np.array([atom.coord for atom in atoms], dtype=float))
            elements.append(np.array([atom.element.upper() for atom in atoms]))
    return Environment(np.vstack(coordinates), np.concatenate(elements))


def _read_protein(ctx: StructureContext) -> ProteinAtoms:
    coordinates, elements, chain_ids, residue_index = [], [], [], []
    labels, names, plddt = [], [], []
    for chain_id in ctx.chain_ids("protein"):
        for residue in ctx.model[chain_id]:
            labels.append(f"{chain_id}:{residue.id[1]} {residue.get_resname()}")
            names.append(residue.get_resname())
            plddt.append(float(np.mean([atom.get_bfactor() for atom in residue])) if len(residue) else float("nan"))
            for atom in residue:
                coordinates.append(atom.coord)
                elements.append(atom.element.upper())
                chain_ids.append(chain_id)
                residue_index.append(len(labels) - 1)
    if not coordinates:
        raise ValueError("no protein atoms found in the structure")
    return ProteinAtoms(
        np.array(coordinates, dtype=float), np.array(elements), np.array(chain_ids), np.array(residue_index, dtype=int),
        tuple(labels), tuple(names), np.array(plddt, dtype=float),
    )


def _read_site(ctx: StructureContext, protein: ProteinAtoms, index: int, chain: str) -> Site:
    atoms = ligand_atoms(ctx, chain)  # in the order of this chain's SMILES
    smiles = ligand_smiles(ctx, chain)
    moieties = moieties_of(smiles)  # of this chain's own SMILES: the two chains of a job can order their atoms differently
    if moieties.n_atoms != len(atoms):
        raise ValueError(f"the {len(atoms)} atoms of chain {chain} are not the {moieties.n_atoms} atoms of the aminoacyl-AMP")
    coordinates = np.array([atom.coord for atom in atoms], dtype=float)
    return Site(index, chain, _protein_chain_of(ctx, protein, index, coordinates), moieties, coordinates,
                tuple(atom.element.upper() for atom in atoms), smiles)


def _protein_chain_of(ctx: StructureContext, protein: ProteinAtoms, index: int, ligand: np.ndarray) -> str:
    """The protein chain the ligand sits in: the one with most atoms near it (the chain of the same protomer if it touches none)."""
    near = protein.atoms_near(ligand, CONTACT_CUTOFF_A)
    if len(near):
        chains, counts = np.unique(protein.chain_ids[near], return_counts=True)
        return str(chains[int(np.argmax(counts))])
    protein_chains = ctx.chain_ids("protein")
    return protein_chains[min(index, len(protein_chains) - 1)]


# ---------------------------------------------------------------------------
# turning the values of the sites into the value of the structure
# ---------------------------------------------------------------------------


def site_mean(per_site: list[float | None]) -> float:
    """The value of a structure: the mean over its active sites. A site without a value (None) is left out; if none has one, that is an error."""
    values = [value for value in per_site if value is not None]
    if not values:
        raise ValueError("no active site has a value")
    return float(np.mean(values))


def site_result(per_site: list[float | None], **detail) -> tuple[float, dict]:
    """(the mean over the sites, a detail with the value of each site (None for a site without one) and whatever else is given)."""
    return site_mean(per_site), {"sites": [None if value is None else _plain(value) for value in per_site], **detail}


def _plain(value: float) -> float | int:
    """A whole number as an int and anything else rounded, to keep the stored detail small."""
    return int(value) if float(value).is_integer() else round(float(value), 3)
