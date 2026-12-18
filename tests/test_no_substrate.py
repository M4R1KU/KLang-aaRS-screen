"""Boltz jobs without any substrate (substrate form "none"): the protein and its tRNA only, no ncAA, no ATP, no Mg2+.
The run spec and the input YAML, the selectors, the job folders and their registration, the import of results, the per-pair summary, the
metric keys, the outdated-job handling, the dashboard reads and the synthetase page.
AARS_DB_PATH = scratch copy of a database of the current schema. Usage: test_no_substrate.py <work dir>"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

from _helpers import ROOT, check, check_schema_matches_models, finish  # noqa: E402 (also puts the project root on sys.path)

DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)
os.environ["AARS_MSA_DIR"] = str(WORK / "nomsa")  # no cached MSAs: the jobs are still made ("require" policy)
os.environ["AARS_BOLTZ_STRUCTURE_DIR"] = str(WORK / "structs")

import yaml  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.main import app  # noqa: E402
from core.boltz.metrics import REGISTRY  # noqa: E402
from core.boltz.metrics.pair_groups import group_structures  # noqa: E402
from core.boltz.metrics.values import add_pair_metric, delete_pair_metric  # noqa: E402
from core.boltz.outdated_jobs import remove_outdated_jobs  # noqa: E402
from core.boltz.summary import pair_summaries, rebuild_pair_summary  # noqa: E402
from core.cluster import PAIR_SELECTORS, Settings, create_jobs  # noqa: E402
from core.cluster.selection import all_pairs, no_substrate_pairs, no_substrate_scaffolds, outdated_jobs  # noqa: E402
from core.dashboard.data import load_selection, read_jobs, read_predictions  # noqa: E402
from core.dashboard.filters import Filters  # noqa: E402
from core.dashboard.view import build_view  # noqa: E402
from core.db import engine  # noqa: E402
from core.models import BoltzJob, BoltzMetric, BoltzPrediction, Substrate, Synthetase  # noqa: E402
from core.prediction.errors import BoltzError  # noqa: E402
from core.prediction.input_yaml import chain_layout, render_input_yaml  # noqa: E402
from core.prediction.spec import NO_SUBSTRATE, build_spec  # noqa: E402
from core.prediction.trna import synthetases_with_trna  # noqa: E402


def one(sql, *args):
    con = sqlite3.connect(DB)
    try:
        return con.execute(sql, args).fetchone()[0]
    finally:
        con.close()


check_schema_matches_models()
with Session(engine) as s:
    sub = s.scalars(select(Substrate).where(Substrate.smiles.is_not(None), Substrate.smiles_ncaa_amp.is_not(None))).first()
    eligible = [p for p in all_pairs(s) if p.substrate_id == sub.id]  # the synthetases a job can be built for
    syn = s.get(Synthetase, eligible[0].synthetase_id)
    sub_id = sub.id

    # ---------------------------------------------------------------- chains, input YAML, run spec
    layout = chain_layout(2, with_substrate=False)
    check("chain layout without a substrate: the protein chains and the tRNA only", layout == {"protein": ["A", "B"], "atp": [], "mg": [], "substrate": [], "trna": ["C", "D"]}, layout)
    spec = build_spec(s, syn.id, None, substrate_form=NO_SUBSTRATE, oligomeric_state="dimer")
    check("spec: no substrate, no SMILES, no ligand chains, the label says so",
          spec.substrate is None and spec.ligand_smiles is None and spec.ligand_smiles_by_chain == {} and spec.label == "no substrate"
          and spec.chains["atp"] == [] and spec.chains["mg"] == [] and spec.chains["substrate"] == [] and spec.chains["protein"] == ["A", "B"], spec.chains)
    check("spec: the run name is <synthetase>__nosub__<state>", spec.pair_stem.endswith("__nosub__dimer"), spec.pair_stem)
    meta = spec.meta()
    check("run.json fields: substrate_id / name / SMILES are None, the form is none",
          meta["substrate_id"] is None and meta["substrate_name"] is None and meta["smiles"] is None and meta["ligand_smiles"] is None and meta["substrate_form"] == "none", meta)
    text = render_input_yaml(spec.sequence, spec.ligand_smiles, False, spec.chains, spec.trna_clean)
    document = yaml.safe_load(text)
    kinds = [next(iter(entity)) for entity in document["sequences"]]
    check("input YAML: the protein (both copies) and two tRNAs; no ligand, no ATP, no Mg, no affinity",
          kinds == ["protein", "rna", "rna"] and document["sequences"][0]["protein"]["id"] == ["A", "B"] and "properties" not in document
          and "ligand" not in text and "ccd:" not in text, text[:300])  # (not "ATP" / "MG": those letters are amino acids in the sequence)
    try:
        from boltz.data.mol import load_canonicals
        from boltz.data.parse.schema import parse_boltz_schema

        mol_dir = Path.home() / ".boltz" / "mols"
        target = parse_boltz_schema("t", document, load_canonicals(mol_dir), mol_dir, boltz_2=True)
        check("Boltz's own parser accepts the input, and asks for no affinity", target.record.affinity is None, "")
    except Exception as exc:  # noqa: BLE001
        check("Boltz's own parser accepts the input, and asks for no affinity", False, f"{type(exc).__name__}: {exc}")
    for form, substrate_id, fragment in (("none", sub.id, "without any substrate"), ("free", None, "needs a substrate"), ("amp", None, "needs a substrate")):
        try:
            build_spec(s, syn.id, substrate_id, substrate_form=form)
            check(f"form {form} with substrate {substrate_id}: refused", False)
        except BoltzError as exc:
            check(f"form {form} with substrate {substrate_id}: refused", fragment in str(exc), exc)
    free = build_spec(s, syn.id, sub.id, substrate_form="free")
    check("a job with a substrate is unchanged: ATP, Mg, substrate chains and the affinity", len(free.chains["atp"]) >= 1 and free.chains["substrate"] and "affinity" in render_input_yaml(free.sequence, free.ligand_smiles, False, free.chains, free.trna_clean))

    # ---------------------------------------------------------------- the schema rule
    base = s.scalars(select(BoltzJob)).first()
    check("the fixture has jobs", base is not None)
    for label, changes in (("a form other than none without a substrate", {"substrate_id": None}),
                           ("the form none with a substrate", {"substrate_form": "none"})):
        try:
            values = dict(campaign_id=base.campaign_id, job_name="schema-probe", synthetase_id=base.synthetase_id, substrate_id=base.substrate_id,
                          protein_sequence_id=base.protein_sequence_id, trna_sequence_id=base.trna_sequence_id, substrate_form=base.substrate_form,
                          oligomeric_state=base.oligomeric_state, ligand_smiles=base.ligand_smiles, msa_mode=base.msa_mode, use_potentials=0)
            values.update(changes)
            s.execute(BoltzJob.__table__.insert().values(**values))
            s.flush()
            check(f"the database refuses {label}", False)
        except IntegrityError:
            check(f"the database refuses {label}", True)
        s.rollback()

    # ---------------------------------------------------------------- the selectors
    with_trna = synthetases_with_trna(s)
    picked = no_substrate_pairs(s)
    check("no_substrate: one entry per synthetase that has a sequence and a tRNA, all without a substrate, form none",
          picked and all(p.substrate_id is None and p.substrate_form == NO_SUBSTRATE and p.substrate_label == "no substrate" for p in picked)
          and {p.synthetase_id for p in picked} == {p.synthetase_id for p in all_pairs(s)} and len({p.synthetase_id for p in picked}) == len(picked)
          and {p.synthetase_id for p in picked} <= with_trna, len(picked))
    wild = {x.id for x in s.scalars(select(Synthetase)) if x.is_wildtype}
    scaffolds = no_substrate_scaffolds(s)
    check("no_substrate_scaffolds: the no_substrate entries of the wild-type synthetases only, none left out, without a substrate",
          scaffolds and {p.synthetase_id for p in scaffolds} == {p.synthetase_id for p in picked} & wild and len(scaffolds) < len(picked)
          and all(p.substrate_id is None and p.substrate_form == NO_SUBSTRATE and "parent scaffold" in p.reason for p in scaffolds), (len(scaffolds), len(picked)))
    scaffold_report = create_jobs(s, WORK / "jobs_scaffolds", Settings(selector="no_substrate_scaffolds"), dry_run=True)
    check("create_jobs with it: one job per wild-type synthetase", len(scaffold_report.created) == len(scaffolds) and not scaffold_report.skipped, (len(scaffold_report.created), scaffold_report.skipped))
    check("... and it is a registered selector, with the without_jobs variant", "no_substrate" in PAIR_SELECTORS and "no_substrate_without_jobs" in PAIR_SELECTORS)
    check("no_substrate_without_jobs: every synthetase to begin with (the fixture has no such job)", len(PAIR_SELECTORS["no_substrate_without_jobs"](s)) == len(picked))

    # ---------------------------------------------------------------- creating the jobs
    out = WORK / "jobs"
    report = create_jobs(s, out, Settings(selector="no_substrate", substrate_form="amp"), limit=3, campaign="nosub")  # the form setting does not apply
    check("create_jobs: 3 jobs made, none skipped, registered", len(report.created) == 3 and not report.skipped and report.registration.jobs_created == 3, (report.created, report.skipped))
    check("... named <synthetase>__nosub__<state>", all("__nosub__" in name for name in report.created), report.created)
    run_json = json.loads((out / report.created[0] / "run.json").read_text())
    check("run.json: form none, no substrate, no SMILES, only protein and tRNA chains", run_json["substrate_form"] == "none" and run_json["substrate_id"] is None
          and run_json["ligand_smiles"] is None and run_json["chains"]["substrate"] == [] and run_json["chains"]["atp"] == [])
    manifest = json.loads((out / "manifest.json").read_text())
    check("manifest: the jobs have no substrate id", len(manifest["jobs"]) == 3 and all(j["substrate_id"] is None for j in manifest["jobs"]))
    jobs = list(s.scalars(select(BoltzJob).where(BoltzJob.job_name.in_(report.created))))
    check("database: substrate NULL, form none, no ligand SMILES, no ligand per chain", len(jobs) == 3 and all(
        j.substrate_id is None and j.substrate_form == "none" and j.ligand_smiles is None and not j.ligand_smiles_by_chain for j in jobs))
    roles = {c.role for j in jobs for c in j.chains}
    check("... chains: protein and tRNA only", roles == {"protein", "trna"}, roles)
    check("... the input YAML on record has no ligand", all("ligand" not in (j.input_yaml or "") and "properties" not in (j.input_yaml or "") for j in jobs))
    again = create_jobs(s, out, Settings(selector="no_substrate"), limit=3, campaign="nosub")
    check("the same run again: nothing new, the jobs are there and registered", not again.created and len(again.existing) == 3 and again.registration.jobs_created == 0 and again.registration.jobs_existing == 3, (again.created, again.existing))
    check("no_substrate_without_jobs now leaves those 3 synthetases out", len(PAIR_SELECTORS["no_substrate_without_jobs"](s)) == len(picked) - 3)
    check("a second no_substrate_without_jobs run takes the next ones", not set(create_jobs(s, WORK / "jobs2", Settings(selector="no_substrate_without_jobs"), limit=2, dry_run=True).created) & set(report.created))
    wrong = create_jobs(s, WORK / "jobs3", Settings(selector="tested", substrate_form="none"), limit=2, dry_run=True)
    check("a pair with a substrate asked for the form none is skipped with the reason, not made", not wrong.created and len(wrong.skipped) == 2 and all("without any substrate" in r for r in wrong.skipped.values()), wrong.skipped)

    # ---------------------------------------------------------------- results come in
    nosub_before = (len(read_jobs(s)), len(read_predictions(s)))
    job = jobs[0]
    seeds = job.seeds[:2]
    scratch = WORK / "scratch"
    for seed in seeds:
        pred = scratch / job.job_name / f"seed-{seed}" / f"boltz_results_{job.job_name}" / "predictions" / job.job_name
        pred.mkdir(parents=True)
        (pred / f"{job.job_name}_model_0.cif").write_text(f"data_x\nseed {seed}\n")
        (pred / f"confidence_{job.job_name}_model_0.json").write_text(json.dumps({"confidence_score": 0.8, "ptm": 0.8, "iptm": 0.0, "complex_plddt": 0.75, "chains_ptm": {"0": 0.8}}))
    runs = {str(seed): {"seed": seed, "attempt": 1, "slurm": {"SLURM_JOB_ID": "1", "host": "h"}, "msa": "cached", "started_at": "2026-12-16T10:00:00",
                        "finished_at": "2026-12-16T10:05:00", "duration_s": 300.0, "command": ["boltz", "predict"], "status": "finished"} for seed in seeds}
    (scratch / job.job_name / "result.json").write_text(json.dumps({"id": job.job_name, "runs": runs, "claims": []}))
    job_id, synthetase_id, job_name = job.id, job.synthetase_id, job.job_name
    s.rollback()

result = subprocess.run([sys.executable, str(ROOT / "scripts" / "import_boltz_results.py"), "--scratch-dir", str(scratch), "--campaign", "nosub", "--structure-dir", str(WORK / "structs")],
                        env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
check("the importer imports the 2 predictions of the job without a substrate", result.returncode == 0 and "Predictions imported: 2" in result.stdout, result.stdout[-600:])
check("... 2 predictions, 2 structures, no affinity",
      one("select count(*) from boltz_prediction where job_id = ?", job_id) == 2
      and one("select count(*) from boltz_structure st join boltz_prediction p on p.id = st.prediction_id where p.job_id = ?", job_id) == 2
      and one("select count(*) from boltz_affinity a join boltz_structure st on st.id = a.structure_id join boltz_prediction p on p.id = st.prediction_id where p.job_id = ?", job_id) == 0)

with Session(engine) as s:
    # ---------------------------------------------------------------- summary, pages
    rebuild_pair_summary(s)
    rows = pair_summaries(s, synthetase_id=synthetase_id)
    mine = [r for r in rows if r.substrate_form == "none"]
    check("the per-pair summary has the pair without a substrate (read for the synthetase page, labelled)",
          len(mine) == 1 and mine[0].substrate_id is None and mine[0].substrate_label == "no substrate" and mine[0].summary.n_predictions == 2 and mine[0].campaign == "nosub", [(r.substrate_form, r.substrate_label) for r in rows])
    check("... and it is not in the table of any substrate", all(r.substrate_form != "none" for r in pair_summaries(s, substrate_id=sub_id)))
    client = TestClient(app)
    page = client.get(f"/api/ui/synthetases/{synthetase_id}")
    pairs = page.json().get("boltz_pairs", []) if page.status_code == 200 else []
    check("the synthetase page lists it: no substrate id, the label, the form none, a structure to show",
          any(p["substrate_id"] is None and p["substrate_label"] == "no substrate" and p["substrate_form"] == "none" and p["n_predictions"] == 2 and p["best_structure_id"] for p in pairs), page.status_code)
    page_substrate = client.get(f"/api/ui/substrates/{sub_id}")
    check("the substrate pages still answer", page_substrate.status_code == 200, page_substrate.status_code)

    # ---------------------------------------------------------------- metrics
    nothing = [name for name, spec_ in REGISTRY.items() if spec_.applies_to_form("none")]
    check("only the protein metric applies to a pair without a substrate (the ligand metrics skip it)", nothing == ["seed_ca_rmsd"], nothing)
    check("... and the ligand metrics still apply to the other forms", REGISTRY["ligand_plddt"].applies_to_form("free") and REGISTRY["ligand_plddt"].applies_to_form("amp")
          and REGISTRY["ligand_pocket_contacts"].applies_to_form("free"))
    groups = group_structures(s)
    keys = [k for k in groups if k.substrate_form == "none"]
    check("the structures are grouped under a pair key without a substrate", len(keys) == 1 and keys[0].substrate_id is None and len(groups[keys[0]]) == 2, keys)
    metric = s.scalars(select(BoltzMetric).where(BoltzMetric.name == "seed_ca_rmsd")).first()
    check("the metric row exists to store a pair value", metric is not None)
    add_pair_metric(s, metric.id, groups[keys[0]], [1.5])
    s.commit()
    from core.boltz.pair_keys import metric_keys

    def stored_pairs():
        mk = metric_keys()
        return s.execute(select(mk.c.pair_metric_id, mk.c.substrate_id)).all()

    stored = stored_pairs()
    check("the stored pair value is read back with no substrate", any(r[1] is None for r in stored), stored[:3])
    delete_pair_metric(s, keys[0], metric.id)
    s.commit()
    check("delete_pair_metric finds the pair without a substrate (NULL is compared as a value)", not any(r[1] is None for r in stored_pairs()))

    # ---------------------------------------------------------------- the dashboard leaves these jobs out
    after = (len(read_jobs(s)), len(read_predictions(s)))
    check("the dashboard does not read the jobs or predictions without a substrate", after == nosub_before, (nosub_before, after))
    check("... and the page still builds from what it reads", build_view(load_selection(s, Filters(outdated="include")), Filters(outdated="include")).kpis.jobs == after[0])

    # ---------------------------------------------------------------- outdated jobs
    job = s.get(BoltzJob, job_id)
    job.outdated_reason = "test: the protein sequence changed"
    s.commit()
    found = [p for p in outdated_jobs(s, "nosub") if p.synthetase_id == synthetase_id]
    check("an outdated job without a substrate is selected to be made again, in the form none",
          len(found) == 1 and found[0].substrate_id is None and found[0].substrate_form == "none" and found[0].substrate_label == "no substrate", found)
    remade = create_jobs(s, WORK / "jobs_again", Settings(selector="outdated_jobs"), campaign="nosub", dry_run=True)
    check("... and the creator can make it again", len(remade.created) == 1 and "__nosub__" in remade.created[0] and not remade.skipped, (remade.created, remade.skipped))
    current = BoltzJob(campaign_id=job.campaign_id, job_name=job.job_name + "-new", synthetase_id=job.synthetase_id, substrate_id=None, protein_sequence_id=job.protein_sequence_id,
                       trna_sequence_id=job.trna_sequence_id, substrate_form="none", oligomeric_state=job.oligomeric_state, ligand_smiles=None, msa_mode=job.msa_mode,
                       use_potentials=job.use_potentials, seeds=[111, 222])
    current.predictions = [BoltzPrediction(seed=111)]
    s.add(current)
    s.commit()
    gone = remove_outdated_jobs(s, WORK / "structs", dry_run=True, campaign="nosub")
    check("the outdated job whose pair (no substrate) has a current job with predictions counts as replaced", gone.jobs == 1 and not gone.kept_unreplaced, (gone.jobs, gone.kept_unreplaced))
    s.delete(current)
    job.outdated_reason = None
    s.commit()

    s.expunge_all()

engine.dispose()
check_schema_matches_models()
finish()
