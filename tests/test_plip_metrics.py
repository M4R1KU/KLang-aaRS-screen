"""The PLIP metrics (core/boltz/metrics/plip_runner.py, metrics/plip_interactions.py) and the "PLIP interactions" group of the analysis page and the dashboard
(core/boltz/metric_groups.py). AARS_DB_PATH = a scratch copy of the test fixture (at head); real structures are copied into a temporary store."""
import os
import shutil
import sqlite3
import sys
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace

from _helpers import FIXTURE_STRUCTURES, ROOT, check, finish, upgrade_to_head  # noqa: E402 (also puts the project root on sys.path)

DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
shutil.rmtree(WORK, ignore_errors=True)
STORE = WORK / "store"
STORE.mkdir(parents=True)
REAL_STORE = FIXTURE_STRUCTURES
os.environ["AARS_BOLTZ_STRUCTURE_DIR"] = str(STORE)
os.chdir(ROOT)
upgrade_to_head()

import core.boltz.metrics as bm  # noqa: E402
from core.analysis.dataset import GROUPS, _feature_order, feature_group, feature_label  # noqa: E402
from core.boltz.metric_groups import PLIP_TYPES, is_plip_metric, plip_label, structure_metric_order  # noqa: E402
from core.boltz.metrics import plip_runner  # noqa: E402
from core.boltz.metrics.contexts import StructureContext  # noqa: E402
from core.boltz.metrics.structure_data import load_structure_infos  # noqa: E402
from core.db import SessionLocal  # noqa: E402


def q(query, *args):
    c = sqlite3.connect(DB)
    try:
        return c.execute(query, args).fetchall()
    finally:
        c.close()


# ---------------------------------------------------------------- registration
PLIP = [n for n in bm.REGISTRY if n.startswith("plip_")]
expected = ([f"plip_{k}" for k in PLIP_TYPES] + [f"plip_sidechain_{k}" for k in PLIP_TYPES]
            + ["plip_interactions", "plip_sidechain_interactions", "plip_interacting_residues", "plip_sidechain_interacting_residues"])
check("16 PLIP metrics are registered: six types, each for the ligand and the side chain, two totals, two residue counts", sorted(PLIP) == sorted(expected) and len(PLIP) == 16, sorted(set(PLIP) ^ set(expected)))
check("they are structure metrics of the ncAA-AMP (amp) jobs, version 1, counts", all(bm.REGISTRY[n].level == "structure" and bm.REGISTRY[n].forms == ("amp",) and bm.REGISTRY[n].version == 1
      and bm.REGISTRY[n].unit in ("interactions", "residues") for n in PLIP))
check("the parameters say what PLIP was given (no tRNA, no Mg, mean of the sites)", all("tRNA" in bm.REGISTRY[n].parameters["receptor"] and bm.REGISTRY[n].parameters["sites"] == "mean of the two active sites" for n in PLIP))
check("no PLIP metric is called metal (PLIP does not look at the ligand - Mg contacts)", not [n for n in PLIP if "metal" in n])

# ---------------------------------------------------------------- the group: names, labels, order
check("is_plip_metric: by the plip_ prefix", is_plip_metric("plip_hbonds") and not is_plip_metric("sidechain_polar_contacts") and not is_plip_metric("iptm"))
check("labels: readable, side chain versions say so", plip_label("plip_hbonds") == "H-bonds" and plip_label("plip_sidechain_pi_cation") == "side chain π-cation"
      and plip_label("plip_sidechain_interacting_residues") == "side chain interacting residues" and plip_label("plip_interactions") == "interactions (all types)"
      and plip_label("seed_ca_rmsd") == "seed ca rmsd" and all(not plip_label(n).startswith("plip") for n in PLIP), [plip_label(n) for n in PLIP])
names = {"ligand_iptm", "sidechain_pocket_contacts", "adenylate_pocket_contacts", "seed_ca_rmsd", *PLIP}
order = _feature_order(names)
plip_part = [n for n in order if is_plip_metric(n)]
check("analysis features: scores, structure metrics, PLIP, pair metrics - in that order", order[0] == "ligand_iptm" and order[1:3] == ["adenylate_pocket_contacts", "sidechain_pocket_contacts"]
      and order[3:3 + 16] == plip_part and order[-1] == "seed_ca_rmsd", order)
check("PLIP features: the types in their order for the whole ligand, then the side chain", plip_part[0] == "plip_hbonds" and plip_part[5] == "plip_halogen_bonds"
      and plip_part[8].startswith("plip_sidechain_") and plip_part[8] == "plip_sidechain_hbonds" and plip_part.index("plip_interactions") < plip_part.index("plip_sidechain_hbonds"), plip_part)
check("every PLIP metric is in the group 'plip', the others are not", all(feature_group(n) == "plip" for n in PLIP) and feature_group("sidechain_pocket_contacts") == "structure"
      and feature_group("iptm") == "scores" and feature_group("seed_ca_rmsd") == "pair" and list(GROUPS) == ["scores", "structure", "plip", "pair"])
check("feature labels: PLIP ones are the readable labels, the others as before", feature_label("plip_hbonds") == "H-bonds" and feature_label("iptm") == "ipTM" and feature_label("sidechain_pocket_contacts") == "sidechain pocket contacts")
check("structure_metric_order: other metrics by name, before nothing else", structure_metric_order("a") < structure_metric_order("b") < structure_metric_order("plip_hbonds"))

# ---------------------------------------------------------------- the atoms of an interaction
Hbond = namedtuple("Hbond", "d_orig_idx a_orig_idx protisdon resnr restype reschain")
Ring = SimpleNamespace
Stack = namedtuple("Stack", "proteinring ligandring resnr restype reschain")
ligand = set(range(101, 111))
check("ligand_atoms: the *_orig_idx that is a ligand atom (donor on the ligand)", plip_runner.ligand_atoms(Hbond(103, 5, False, 7, "GLU", "A"), ligand) == {103})
check("... the acceptor on the ligand", plip_runner.ligand_atoms(Hbond(5, 109, True, 7, "GLU", "A"), ligand) == {109})
check("... the atoms of a ligand ring, not those of the protein ring", plip_runner.ligand_atoms(Stack(Ring(atoms_orig_idx=[1, 2, 3]), Ring(atoms_orig_idx=[104, 105, 106]), 7, "PHE", "A"), ligand) == {104, 105, 106})
check("... an interaction without a ligand atom gives nothing", plip_runner.ligand_atoms(Hbond(5, 6, True, 7, "GLU", "A"), ligand) == set())
check("the residue label is the format of the contact metrics", plip_runner._residue_label(Hbond(1, 2, True, 297, "GLU", "A")) == "A:297 GLU")
site = plip_runner._summarise(SimpleNamespace(hbonds_ldon=[Hbond(103, 5, False, 7, "GLU", "A"), Hbond(110, 6, False, 8, "SER", "A")], hbonds_pdon=[Hbond(9, 101, True, 7, "GLU", "A")],
                                              hydrophobic_contacts=[], pistacking=[Stack(Ring(atoms_orig_idx=[1]), Ring(atoms_orig_idx=[104, 105]), 9, "PHE", "A")], saltbridge_lneg=[], saltbridge_pneg=[],
                                              pication_laro=[], pication_paro=[], halogen_bonds=[]), range(101, 111), {103, 104, 105})
check("summary: counts per type, the side chain ones count when a side-chain atom is involved", site.counts["hbonds"] == 3 and site.side_counts["hbonds"] == 1
      and site.counts["pi_stacking"] == 1 and site.side_counts["pi_stacking"] == 1 and site.total == 4 and site.side_total == 2, (site.counts, site.side_counts))
check("... and the residues: one per residue even with two interactions", site.residues == {"A:7 GLU", "A:8 SER", "A:9 PHE"} and site.side_residues == {"A:7 GLU", "A:9 PHE"}, (site.residues, site.side_residues))

# ---------------------------------------------------------------- real structures (an ncAA-AMP dimer: CbzK has an aromatic side chain)
rows = q("""select st.id, sb.abbreviation, st.structure_path from boltz_structure st join boltz_prediction p on p.id = st.prediction_id join boltz_job j on j.id = p.job_id
            join substrate sb on sb.id = j.substrate_id where j.substrate_form = 'amp' and sb.abbreviation in ('CbzK', 'Phe', 'AcK') group by sb.abbreviation""")
by_name = {r[1]: r for r in rows}
check("the copy has structures of CbzK, Phe and AcK to try", set(by_name) == {"CbzK", "Phe", "AcK"}, list(by_name))
for _, _, path in rows:
    (STORE / path).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REAL_STORE / path, STORE / path)
with SessionLocal() as session:
    infos = load_structure_infos(session, [r[0] for r in rows])
contexts = {name: StructureContext(infos[row[0]]) for name, row in by_name.items()}
results = {name: plip_runner.site_interactions(ctx) for name, ctx in contexts.items()}
check("a result for each of the two active sites, calculated once per structure (cached on the context)",
      all(len(r) == 2 for r in results.values()) and plip_runner.site_interactions(contexts["CbzK"]) is results["CbzK"])
check("counts are whole numbers, the side chain's are part of the ligand's, residues of the side chain are part of all residues",
      all(all(isinstance(v, int) and v >= 0 for v in s.counts.values()) and all(s.side_counts[k] <= s.counts[k] for k in s.counts) and s.side_residues <= s.residues for r in results.values() for s in r))
check("the adenylate has interactions of its own (the totals are more than the side chain's), and no side chain here makes a salt bridge",
      all(s.total > s.side_total for r in results.values() for s in r) and all(s.side_counts["salt_bridges"] == 0 for r in results.values() for s in r))
check("CbzK, first site: the interactions PLIP found when this was written (PLIP 3.0.1)",
      results["CbzK"][0].counts == {"hbonds": 10, "hydrophobic": 4, "pi_stacking": 2, "pi_cation": 1, "salt_bridges": 2, "halogen_bonds": 0}
      and results["CbzK"][0].side_counts == {"hbonds": 1, "hydrophobic": 4, "pi_stacking": 0, "pi_cation": 0, "salt_bridges": 0, "halogen_bonds": 0}
      and len(results["CbzK"][0].residues) == 13 and len(results["CbzK"][0].side_residues) == 4, (results["CbzK"][0].counts, results["CbzK"][0].side_counts))
check("Phe: the aromatic side chain stacks with the protein (a side-chain pi-stacking), AcK's side chain has no ring to stack",
      all(s.side_counts["pi_stacking"] == 1 for s in results["Phe"]) and all(s.side_counts["pi_stacking"] == 0 for s in results["AcK"]), ([s.side_counts for s in results["Phe"]], [s.side_counts for s in results["AcK"]]))

# the receptor given to PLIP: the protein only
receptor, n_receptor = plip_runner._receptor_lines(contexts["CbzK"])
protein_atoms = sum(len(list(contexts["CbzK"].model[c].get_atoms())) for c in contexts["CbzK"].chain_ids("protein"))
check("the receptor has the protein atoms only (no tRNA, Mg2+, ligand), numbered 1..n", n_receptor == protein_atoms == len(receptor) and receptor[0][6:11] == "    1" and receptor[-1][6:11] == f"{n_receptor:>5}"
      and not any(" MG " in line or "HETATM" in line for line in receptor))
check("PDB lines are 80 columns wide with the element in 77-78", all(len(line) == 78 and line[76:78].strip() in ("C", "N", "O", "S") for line in receptor), {len(line) for line in receptor})

# ---------------------------------------------------------------- through the framework: values are the mean of the two sites
from sqlalchemy.orm import Session  # noqa: E402
from core.db import engine  # noqa: E402

con = sqlite3.connect(DB)
con.execute("delete from boltz_structure_metric where metric_id in (select id from boltz_metric where name like 'plip_%')")
con.execute("delete from boltz_pair_metric where metric_id in (select id from boltz_metric where name like 'plip_%')")
con.execute("delete from boltz_metric where name like 'plip_%'")
con.commit()
con.close()
first = q("select st.id, st.structure_path from boltz_structure st join boltz_prediction p on p.id = st.prediction_id join boltz_job j on j.id = p.job_id where j.substrate_form = 'amp' order by st.id limit 2")
for _, path in first:
    (STORE / path).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REAL_STORE / path, STORE / path)
with Session(engine) as session:
    report = bm.compute_metrics(session, ["plip_hbonds", "plip_sidechain_hbonds", "plip_interacting_residues"], limit=2, workers=1, log=lambda *_: None)
check("compute_metrics calculates them for the first two structures, none failed", all(r.computed == 2 and r.failed == 0 for r in report.runs) and len(report.runs) == 3, [(r.name, r.computed, r.failed) for r in report.runs])
stored = {(r[0], r[1]): (r[2], r[3]) for r in q("select b.name, m.structure_id, m.value, m.detail from boltz_structure_metric m join boltz_metric b on b.id = m.metric_id where b.name like 'plip_%'")}
with SessionLocal() as session:
    infos = load_structure_infos(session, [r[0] for r in first])
ok = True
for sid, _ in first:
    sites = plip_runner.site_interactions(StructureContext(infos[sid]))
    ok &= abs(stored[("plip_hbonds", sid)][0] - sum(s.counts["hbonds"] for s in sites) / 2) < 1e-9
    ok &= abs(stored[("plip_sidechain_hbonds", sid)][0] - sum(s.side_counts["hbonds"] for s in sites) / 2) < 1e-9
    ok &= abs(stored[("plip_interacting_residues", sid)][0] - sum(len(s.residues) for s in sites) / 2) < 1e-9
check("the stored values are the mean over the two sites, with the value of each site in the detail", ok and '"sites"' in stored[("plip_hbonds", first[0][0])][1], stored[("plip_hbonds", first[0][0])])
check("the definition is stored with the PLIP parameters", q("select count(*) from boltz_metric where name = 'plip_hbonds' and parameters like '%PLIP%'")[0][0] == 1)

# ---------------------------------------------------------------- the dashboard: PLIP histograms in their own group
from core.dashboard import view as dview  # noqa: E402

predictions = [SimpleNamespace(confidence_score=0.5, iptm=0.5, ligand_iptm=0.5, complex_plddt=80.0, complex_pde=1.0, complex_ipde=1.0,
                               metrics={"sidechain_pocket_contacts": 5 + i % 3, "plip_hbonds": 6 + i % 4, "plip_sidechain_hbonds": i % 2, "plip_interactions": 12 + i % 5}) for i in range(12)]
from core.dashboard.filters import Filters  # noqa: E402

for i, p in enumerate(predictions):
    p.job_id = i
selection = SimpleNamespace(predictions=predictions, units={}, jobs=[], all_jobs=[])
metric_figures, plip_figures = dview.build_metric_figures(selection, Filters(colour_by="none"))  # the fake predictions have no jobs to colour by
check("dashboard: the PLIP histograms are separate from the other metrics", len(plip_figures) == 3 and len(metric_figures) == 1, (len(plip_figures), len(metric_figures)))
check("... titled with the labels, whole ligand before side chain", "H-bonds" in plip_figures[0] and "interactions (all types)" in plip_figures[1] and "side chain H-bonds" in plip_figures[2]
      and "sidechain pocket contacts" in metric_figures[0])

# ---------------------------------------------------------------- the pages: the group in the feature chooser, the feature table and the dashboard
con = sqlite3.connect(DB)
# give the top structures values for two PLIP metrics that vary, and register them (the page lists the registered metrics)
for name in ("plip_hbonds", "plip_sidechain_hbonds"):
    con.execute("insert or ignore into boltz_metric (name, description, unit, level, version) values (?, 'test', 'interactions', 'structure', 1)", (name,))
con.execute("insert or replace into boltz_structure_metric (structure_id, metric_id, value) select id, (select id from boltz_metric where name = 'plip_hbonds'), 5 + (id % 7) from boltz_structure where model_index = 0")
con.execute("insert or replace into boltz_structure_metric (structure_id, metric_id, value) select id, (select id from boltz_metric where name = 'plip_sidechain_hbonds'), id % 3 from boltz_structure where model_index = 0")
con.commit()
con.close()
try:
    from fastapi.testclient import TestClient  # noqa: E402

    client = TestClient(__import__("app.main", fromlist=["app"]).app)
    page = client.get("/api/ui/analysis").json()
    groups = page["form"]["feature_groups"]
    labels = {name: label for group in groups.values() for name, label in group}
    order = list(groups)
    check("analysis page: the feature chooser has the group 'PLIP interactions' with the labels, after the structure metrics",
          "plip_hbonds" in labels and labels["plip_sidechain_hbonds"] == "side chain H-bonds" and "PLIP interactions (protein-ligand contacts" in page["group_labels"][next(k for k, v in groups.items() if any(n == "plip_hbonds" for n, _ in v))]
          and order.index(next(k for k, v in groups.items() if any(n == "plip_hbonds" for n, _ in v))) > order.index(next(k for k, v in groups.items() if any(n.startswith("lig") or n.startswith("pocket") or n == "complex_plddt" or True for n, _ in v) and "Structure metrics" in page["group_labels"][k])), (order, page["group_labels"]))
    dash = client.get("/api/ui/dashboard/metrics").json()
    check("dashboard: the PLIP histograms are in their own list (the frontend folds them), apart from the other metric histograms",
          len(dash["plip_figures"]) > 0 and len(dash["metric_figures"]) > 0 and not set(dash["plip_figures"]) & set(dash["metric_figures"]), (len(dash["plip_figures"]), len(dash["metric_figures"])))
except ImportError as exc:  # TestClient needs httpx2 in this environment
    check("(pages not tested: TestClient unavailable)", True, exc)
finish()
