from pathlib import Path

import yaml
from rdkit import Chem
from rdkit.Chem import AllChem, Descriptors

from _helpers import check, finish  # noqa: E402 (also puts the project root on sys.path)
from sqlalchemy import select

from core.db import SessionLocal
from core.models import Substrate, Synthetase
from core.prediction.errors import BoltzError
from core.prediction.input_yaml import alternative_spellings, chain_layout, render_input_yaml, substrate_smiles_by_chain
from core.prediction.spec import build_spec



# 1. the monomer input is exactly what it was before (one copy: nothing is rewritten)
chains1 = chain_layout(1)
y1 = render_input_yaml("MKKAA", "CC(N)C(=O)O", False, chains1, "GGCC")
check("monomer: substrate keeps the stored SMILES", '      smiles: "CC(N)C(=O)O"' in y1 and y1.count("smiles") == 1)

# 2. dimer / tetramer: distinct strings, same molecule, first chain unchanged
smiles = "C[C@H](N)C(=O)NCCCC[C@H](N)C(=O)O"
for copies in (2, 3, 4):
    chains = chain_layout(copies) if copies < 4 else {"substrate": list("KLMN")}  # chain_layout runs out of letters for 4
    by_chain = substrate_smiles_by_chain(smiles, chains["substrate"])
    values = list(by_chain.values())
    canon = {Chem.MolToSmiles(Chem.MolFromSmiles(s)) for s in values}
    check(f"{copies} copies: first is the stored SMILES, all strings differ, one molecule",
          values[0] == smiles and len(set(values)) == copies and len(canon) == 1 and list(by_chain) == chains["substrate"])
check("deterministic", substrate_smiles_by_chain(smiles, ["K", "L"]) == substrate_smiles_by_chain(smiles, ["K", "L"]))
doc = yaml.safe_load(render_input_yaml("MKKAA", smiles, False, chain_layout(2), "GGCC"))
subs = [e["ligand"]["smiles"] for e in doc["sequences"] if "ligand" in e and "smiles" in e["ligand"]]
check("dimer YAML: two substrate entries with different SMILES, binder = first", len(subs) == 2 and subs[0] != subs[1] and doc["properties"][0]["affinity"]["binder"] == "K")
try:
    alternative_spellings("[Na+]", 1)
    check("a molecule that cannot be rewritten raises BoltzError", False)
except BoltzError:
    check("a molecule that cannot be rewritten raises BoltzError", True)

# 3. every substrate in the database (free and AMP form) can be written for up to 4 copies
if not hasattr(AllChem, "Descriptors"):
    AllChem.Descriptors = Descriptors  # RDKit/Boltz mismatch in this environment, only for this check
problems = []
n = 0
with SessionLocal() as session:
    for sub in session.scalars(select(Substrate)):
        for field in ("smiles", "smiles_ncaa_amp"):
            value = getattr(sub, field)
            if not value:
                continue
            n += 1
            try:
                by = substrate_smiles_by_chain(value, ["A", "B", "C", "D"])
                assert len({Chem.MolToSmiles(Chem.MolFromSmiles(s)) for s in by.values()}) == 1
            except Exception as exc:  # noqa: BLE001
                problems.append((sub.full_name, field, str(exc)[:80]))
    check(f"all {n} stored SMILES (free + AMP) can be written 4 different ways", not problems, str(problems[:3]))

    # 4. a real dimer pair through build_spec and Boltz's own parser
    from boltz.data.mol import load_canonicals
    from boltz.data.parse.schema import parse_boltz_schema

    mol_dir = Path.home() / ".boltz" / "mols"
    canonicals = load_canonicals(mol_dir)
    synthetase = session.scalars(select(Synthetase).where(Synthetase.name == "S0066")).first() or session.scalars(select(Synthetase)).first()
    sub = session.scalars(select(Substrate).where(Substrate.smiles_ncaa_amp.is_not(None))).first()
    for form in ("free", "amp"):
        spec = build_spec(session, synthetase.id, sub.id, substrate_form=form)
        meta = spec.meta()
        check(f"{form}: run.json meta has ligand_smiles_by_chain for {len(spec.chains['substrate'])} chains",
              list(meta["ligand_smiles_by_chain"]) == spec.chains["substrate"] and meta["ligand_smiles_by_chain"][spec.chains["substrate"][0]] == spec.ligand_smiles)
        text = render_input_yaml(spec.sequence, spec.ligand_smiles, False, spec.chains, spec.trna_clean)
        try:
            target = parse_boltz_schema("t", yaml.safe_load(text), canonicals, mol_dir, boltz_2=True)
            check(f"{form}: Boltz parser accepts the {spec.state} input with affinity", target.record.affinity is not None, "")
        except Exception as exc:  # noqa: BLE001
            check(f"{form}: Boltz parser accepts the {spec.state} input with affinity", False, f"{type(exc).__name__}: {exc}")

finish()
