"""PoseBusters checks of the predicted ligand (the ncAA-AMP) in a Boltz structure: two closely linked metrics.

PoseBusters (Buttenschoen et al., Chem. Sci. 2024; the ``posebusters`` package) tests whether a ligand pose is physically
plausible: valid chemistry, bond lengths and angles within the bounds of its topology, no internal clash, flat aromatic rings
and double bonds, an internal energy not far above that of relaxed conformers, and, against the protein, no clash and no volume
overlap.

The Boltz .cif has no bond information for the ligand, but its atoms come in the order of the SMILES the job was run with
(``ligand_smiles_by_chain``), so the molecule is built from that SMILES and the coordinates are put on it atom by atom (the
order is checked). The protein for the intermolecular checks is the protein chains plus the Mg2+ ions of the structure
(PoseBusters sorts them by residue type); the tRNA and the second active site's ligand are left out.
"""

from __future__ import annotations

import io

import numpy as np

from core.boltz.metrics.contexts import StructureContext
from core.boltz.metrics.ligand import ligand_atoms, ligand_template
from core.boltz.metrics.registry import structure_metric

CONFIG = "dock"
# The checks that count (PoseBusters "dock" config, no reference ligand). Left out: the loading flags, and the checks against
# waters and organic cofactors: the structure has none, so they pass trivially and would only dilute the result.
COUNTED_CHECKS = (
    "sanitization",
    "inchi_convertible",
    "all_atoms_connected",
    "no_radicals",
    "bond_lengths",
    "bond_angles",
    "internal_steric_clash",
    "aromatic_ring_flatness",
    "non-aromatic_ring_non-flatness",
    "double_bond_flatness",
    "internal_energy",
    "protein-ligand_maximum_distance",
    "minimum_distance_to_protein",
    "minimum_distance_to_inorganic_cofactors",
    "volume_overlap_with_protein",
    "volume_overlap_with_inorganic_cofactors",
)
_METRIC_PARAMETERS = {"config": CONFIG, "checks": list(COUNTED_CHECKS)}


# ---------------------------------------------------------------------------
# the two metrics
# ---------------------------------------------------------------------------


@structure_metric(
    "posebusters_passed_fraction",
    description=(
        "Fraction of the PoseBusters checks (dock config: chemistry, bond lengths and angles, internal clash, flatness, internal "
        "energy, distance to and volume overlap with the protein and the Mg2+ ions) that the ncAA-AMP in the first active site "
        "passes; the result of each check is in the detail"
    ),
    unit="fraction of checks",
    parameters=_METRIC_PARAMETERS,
    forms=("amp",),
)
def posebusters_passed_fraction(ctx: StructureContext):
    checks = posebusters_checks(ctx)
    failed = _failed(checks)
    return (len(checks) - len(failed)) / len(checks), {"chain": ctx.binder_chain, "checks": checks, "failed": failed}


@structure_metric(
    "posebusters_all_passed",
    description=(
        "1 if the ncAA-AMP in the first active site passes all PoseBusters checks, else 0; the mean over the predictions of a pair "
        "is the fraction of its predictions with a valid pose"
    ),
    unit="0 / 1",
    parameters=_METRIC_PARAMETERS,
    forms=("amp",),
)
def posebusters_all_passed(ctx: StructureContext):
    failed = _failed(posebusters_checks(ctx))
    return (0.0 if failed else 1.0), {"chain": ctx.binder_chain, "failed": failed}


def _failed(checks: dict[str, bool]) -> list[str]:
    return [name for name, passed in checks.items() if not passed]


# ---------------------------------------------------------------------------
# running PoseBusters on a structure
# ---------------------------------------------------------------------------

_buster = None


def posebusters_checks(ctx: StructureContext) -> dict[str, bool]:
    """The counted PoseBusters checks of the ligand of a structure (calculated once per structure and kept on `ctx`)."""
    return ctx.cached("posebusters", lambda: _run_checks(ctx))


def _run_checks(ctx: StructureContext) -> dict[str, bool]:
    table = _get_buster().bust(ligand_mol(ctx), None, protein_mol(ctx))
    row = table.iloc[0]
    missing = [name for name in COUNTED_CHECKS if name not in row.index]
    if missing:
        raise ValueError(f"PoseBusters returned no result for: {', '.join(missing)}")
    return {name: bool(np.asarray(row[name]).item()) for name in COUNTED_CHECKS}


def _get_buster():
    global _buster
    if _buster is None:
        from posebusters import PoseBusters  # imported here: only needed when this metric is calculated

        _buster = PoseBusters(config=CONFIG)
    return _buster


# ---------------------------------------------------------------------------
# the two molecules PoseBusters needs
# ---------------------------------------------------------------------------


def ligand_mol(ctx: StructureContext):
    """The substrate in the first active site as an RDKit molecule with hydrogens and the structure's coordinates."""
    from rdkit import Chem

    chain = ctx.binder_chain
    template = ligand_template(ctx, chain)
    atoms = ligand_atoms(ctx, chain)
    template.AddConformer(_conformer(atoms), assignId=True)
    return Chem.AddHs(template, addCoords=True)


def _conformer(atoms: list):
    from rdkit import Chem

    conformer = Chem.Conformer(len(atoms))
    for index, atom in enumerate(atoms):
        conformer.SetAtomPosition(index, tuple(float(x) for x in atom.coord))
    return conformer


def protein_mol(ctx: StructureContext):
    """The protein chains and the Mg2+ ions of the structure as an RDKit molecule with PDB residue information."""
    from rdkit import Chem

    block = _pdb_block(ctx, set(ctx.chain_ids("protein")) | set(ctx.chain_ids("mg")))
    mol = Chem.MolFromPDBBlock(block, sanitize=False, removeHs=False, proximityBonding=False)
    if mol is None or mol.GetNumAtoms() == 0:
        raise ValueError("no protein atoms found in the structure")
    return mol


def _pdb_block(ctx: StructureContext, chain_ids: set[str]) -> str:
    """The given chains of the structure as PDB text."""
    from Bio.PDB import PDBIO, Select

    class OnlyChains(Select):
        def accept_chain(self, chain):
            return chain.id in chain_ids

    writer = PDBIO()
    writer.set_structure(ctx.model.get_parent())
    buffer = io.StringIO()
    writer.save(buffer, OnlyChains())
    return buffer.getvalue()
