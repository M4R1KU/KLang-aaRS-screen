"""The composable pair filter of the job creator (core/cluster/pair_filter.py): its levels, that the fixed selectors are presets of it, the count (which ignores whether a
job exists in the campaign), the job creator and the script with it, the admin task and the two endpoints. AARS_DB_PATH = scratch copy of the test fixture.
Usage: test_pair_filter.py <work dir>"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)

DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)
os.environ["AARS_MSA_DIR"] = str(WORK / "msa_cache")  # no cached MSAs: a job still refers to its MSA file
(WORK / "msa_cache").mkdir()

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select, update  # noqa: E402

from app.main import app  # noqa: E402
from core.admin import TASKS, AdminError  # noqa: E402
from core.cluster import PAIR_SELECTORS, PairFilter, Settings, create_jobs  # noqa: E402
from core.cluster.pair_filter import PRESETS, UNKNOWN_ORGANISM, filter_options, filter_pairs  # noqa: E402
from core.cluster.selection import all_pairs, select_pairs, tested_pairs  # noqa: E402
from core.db import SessionLocal  # noqa: E402
from core.models import BoltzJob, ParentScaffold, Substrate, Synthetase, SynthetaseSubstrateActivity  # noqa: E402
from core.prediction.errors import BoltzError  # noqa: E402


def ids(pairs):
    return {(p.synthetase_id, p.substrate_id) for p in pairs}


# ---------------------------------------------------------------- the filter itself: reading, writing, describing
check("the default filter is empty and says so", PairFilter().to_dict() == {} and PairFilter().to_json() == "{}" and PairFilter().describe() == "every synthetase with every substrate")
flt = PairFilter.from_dict({"organisms": ["Methanosarcina mazei"], "wildtype": "exclude", "lab": "tested", "jobs": "none", "derived_from": "lysine"})
check("a filter round-trips through its dict and JSON; a single name is a list of one", PairFilter.from_json(flt.to_json()) == flt and flt.derived_from == ("lysine",) and flt.to_dict()["organisms"] == ["Methanosarcina mazei"])
check("it describes itself in words", flt.describe() == "organism Methanosarcina mazei; variants only; derived from lysine; tested in the lab; no Boltz job yet", flt.describe())
for bad, what in (({"nope": 1}, "an unknown key"), ({"lab": "maybe"}, "an unknown choice"), ({"organisms": [1]}, "names that are not text"), ({"wildtype": 3}, "text that is a number"), ([1], "not an object")):
    try:
        PairFilter.from_dict(bad)
        check(f"refused: {what}", False)
    except BoltzError as exc:
        check(f"refused: {what}", "pair filter" in str(exc), exc)
try:
    PairFilter.from_json("{not json")
    check("refused: invalid JSON", False)
except BoltzError as exc:
    check("refused: invalid JSON", "not valid JSON" in str(exc))
check("an empty text is the empty filter", PairFilter.from_json("  ") == PairFilter())
without = PairFilter(substrate="without", derived_from=("lysine",), substrate_name="x", lab="tested", literature="active", wildtype="only")
check("for jobs without a substrate the substrate, lab and literature filters do not apply (and the description leaves them out)",
      without.effective() == PairFilter(substrate="without", wildtype="only") and "lysine" not in without.describe() and "tested" not in without.describe())

with SessionLocal() as s:
    everything = ids(all_pairs(s))
    options = filter_options(s)
    check("the options: organisms, scaffolds and parent amino acids with their counts", options.n_synthetases > 50 and options.n_substrates > 20 and sum(c for _, c in options.organisms) == options.n_synthetases
          and sum(c for _, c in options.scaffolds) == options.n_synthetases and options.derived_from and all(c > 0 for _, c in options.derived_from), (options.n_synthetases, options.organisms))

    # ------------------------------------------------------------ the fixed selectors are presets of the filter
    def preset(name, campaign=None):
        return filter_pairs(s, PairFilter.from_dict(PRESETS[name]), campaign)

    check("every fixed selector has a preset", set(PRESETS) == set(PAIR_SELECTORS), set(PAIR_SELECTORS) ^ set(PRESETS))
    empty = filter_pairs(s, PairFilter())
    check("the empty filter is every synthetase with every substrate that can be made (= all_pairs); the rest is counted apart", ids(empty.pairs) == everything and empty.left_out
          and sum(empty.left_out.values()) + len(everything) == empty.levels[0]["count"], (len(empty.pairs), empty.left_out, empty.levels))
    check("... the pairs are sorted by synthetase and substrate name", [(p.synthetase_name, p.substrate_label) for p in empty.pairs] == sorted((p.synthetase_name, p.substrate_label) for p in empty.pairs))
    for name in ("all", "without_jobs", "no_substrate", "no_substrate_without_jobs", "no_substrate_scaffolds"):
        check(f"preset {name}: the same pairs as the selector", ids(preset(name).pairs) == ids(select_pairs(s, name)) and len(preset(name).pairs) == len(select_pairs(s, name)),
              (len(preset(name).pairs), len(select_pairs(s, name))))
    for name in ("tested", "tested_without_jobs", "literature_activity"):
        old, new = ids(select_pairs(s, name)), preset(name)
        check(f"preset {name}: the same pairs as the selector, except those that cannot be made (those are counted apart)", ids(new.pairs) <= old and len(old - ids(new.pairs)) == sum(new.left_out.values()) and len(new.pairs) > 0,
              (len(old), len(new.pairs), new.left_out))
    check("the tested pairs the filter leaves out lack a sequence, a tRNA or a SMILES", set(preset("tested").left_out) <= {"no protein sequence", "no tRNA", "no SMILES"})

    # jobs that exist: outdated and with missing predictions
    some = list(s.scalars(select(BoltzJob).where(BoltzJob.outdated_reason.is_(None)).order_by(BoltzJob.id).limit(4)))
    for job in some[:2]:
        job.outdated_reason = "test: the sequence changed"
    s.commit()
    for name in ("outdated_jobs", "missing_predictions"):
        old = select_pairs(s, name, None)
        new = preset(name)
        check(f"preset {name}: the same pairs / jobs as the selector", sorted((p.synthetase_id, p.substrate_id, p.job_id) for p in new.pairs) == sorted((p.synthetase_id, p.substrate_id, p.job_id) for p in old)
              and [p.reason for p in new.pairs] == [p.reason for p in old], (len(new.pairs), len(old)))
    check("... (the outdated ones exist, so that says something)", len(preset("outdated_jobs").pairs) >= 1)
    check("jobs of another campaign are not found", filter_pairs(s, PairFilter(jobs="outdated", substrate="either"), "no-such-campaign").pairs == [])
    s.rollback()

    # ------------------------------------------------------------ the levels compose
    tested = ids(tested_pairs(s))
    wild = set(s.scalars(select(Synthetase.id).where(Synthetase.is_wildtype)))
    wt_only = filter_pairs(s, PairFilter(wildtype="only"))
    variants = filter_pairs(s, PairFilter(wildtype="exclude"))
    check("wild type only / variants only split the pairs", ids(wt_only.pairs) | ids(variants.pairs) == everything and not (ids(wt_only.pairs) & ids(variants.pairs)) and {i for i, _ in ids(wt_only.pairs)} <= wild
          and wt_only.pairs and variants.pairs)
    t_wt = filter_pairs(s, PairFilter(lab="tested", wildtype="exclude"))
    check("two levels at once: tested AND variants", ids(t_wt.pairs) == ids(preset("tested").pairs) & ids(variants.pairs) and t_wt.pairs)
    untested = filter_pairs(s, PairFilter(lab="untested"))
    check("untested is the rest", ids(untested.pairs) == everything - tested and ids(untested.pairs) | ids(filter_pairs(s, PairFilter(lab="tested")).pairs) == everything)
    has_job, no_job = filter_pairs(s, PairFilter(jobs="has")), filter_pairs(s, PairFilter(jobs="none"))
    check("has a job / no job yet split the pairs", ids(has_job.pairs) | ids(no_job.pairs) == everything and not (ids(has_job.pairs) & ids(no_job.pairs)) and has_job.pairs and no_job.pairs)

    organism = options.organisms[0][0]
    by_org = filter_pairs(s, PairFilter(organisms=(organism,)))
    org_of = {sid: (org or UNKNOWN_ORGANISM) for sid, org in s.execute(select(Synthetase.id, ParentScaffold.organism).join(ParentScaffold, ParentScaffold.id == Synthetase.parent_scaffold_id))}
    check("organism: only the synthetases of that organism", by_org.pairs and all(org_of[p.synthetase_id] == organism for p in by_org.pairs) and by_org.n_synthetases <= options.organisms[0][1])
    two = filter_pairs(s, PairFilter(organisms=tuple(o for o, _ in options.organisms[:2])))
    check("two organisms: the union", len(two.pairs) > len(by_org.pairs) and ids(by_org.pairs) <= ids(two.pairs))
    scaffold = options.scaffolds[0][0]
    check("scaffold: only its synthetases", filter_pairs(s, PairFilter(scaffolds=(scaffold,))).pairs and all(
        s.scalar(select(ParentScaffold.name).join(Synthetase, Synthetase.parent_scaffold_id == ParentScaffold.id).where(Synthetase.id == p.synthetase_id)) == scaffold
        for p in filter_pairs(s, PairFilter(scaffolds=(scaffold,))).pairs[:200]))
    name_part = s.scalar(select(Synthetase.name).where(Synthetase.id == next(iter({i for i, _ in everything}))))[:3].upper()
    by_name = filter_pairs(s, PairFilter(synthetase=name_part.lower()))
    check("synthetase name contains (any case)", by_name.pairs and all(name_part.lower() in p.synthetase_name.lower() for p in by_name.pairs))
    lysine = filter_pairs(s, PairFilter(derived_from=("lysine",)))
    derived = {sid: d for sid, d in s.execute(select(Substrate.id, Substrate.derived_from))}
    check("parent amino acid: only the substrates derived from it", lysine.pairs and all(derived[p.substrate_id] == "lysine" for p in lysine.pairs))
    label = s.scalar(select(Substrate.abbreviation).where(Substrate.abbreviation.isnot(None)).limit(1))
    named = filter_pairs(s, PairFilter(substrate_name=label[:2]))
    check("substrate name contains (the abbreviation or the full name)", named.pairs and label in {p.substrate_label for p in named.pairs} and len(named.pairs) < len(everything))
    called = {(sy, su) for sy, su in s.execute(select(SynthetaseSubstrateActivity.synthetase_id, SynthetaseSubstrateActivity.substrate_id))}
    check("literature: called = has any call, none = has none", ids(filter_pairs(s, PairFilter(literature="called")).pairs) <= called and not (ids(filter_pairs(s, PairFilter(literature="none")).pairs) & called)
          and filter_pairs(s, PairFilter(literature="called")).pairs)
    active = {(sy, su) for sy, su in s.execute(select(SynthetaseSubstrateActivity.synthetase_id, SynthetaseSubstrateActivity.substrate_id).where(SynthetaseSubstrateActivity.outcome == "active"))}
    check("literature: active = has an active call", ids(filter_pairs(s, PairFilter(literature="active")).pairs) <= active and ids(filter_pairs(s, PairFilter(literature="active")).pairs) <= ids(filter_pairs(s, PairFilter(literature="called")).pairs))

    # without a substrate, and either
    nosub = filter_pairs(s, PairFilter(substrate="without"))
    either = filter_pairs(s, PairFilter(substrate="either"))
    check("without any substrate: one pair per synthetase, no substrate, form none", nosub.pairs and all(p.substrate_id is None and p.substrate_form == "none" for p in nosub.pairs) and ids(nosub.pairs) == ids(select_pairs(s, "no_substrate")))
    check("either: both kinds", ids(either.pairs) == everything | ids(nosub.pairs))
    check("... counted the same without building the pairs", filter_pairs(s, PairFilter(substrate="either"), materialize=False).count == len(either.pairs)
          and filter_pairs(s, PairFilter(substrate="without"), materialize=False).count == len(nosub.pairs))
    check("a filter on the substrate leaves the pairs without one out of 'either'", ids(filter_pairs(s, PairFilter(substrate="either", lab="tested")).pairs) == ids(preset("tested").pairs)
          and ids(filter_pairs(s, PairFilter(substrate="either", derived_from=("lysine",))).pairs) == ids(lysine.pairs))
    check("... and a filter on the synthetase applies to both", all(p.synthetase_id in wild for p in filter_pairs(s, PairFilter(substrate="either", wildtype="only")).pairs) and any(p.substrate_id is None for p in filter_pairs(s, PairFilter(substrate="either", wildtype="only")).pairs))
    check("without a substrate, the substrate filters do not apply", ids(filter_pairs(s, PairFilter(substrate="without", lab="tested", derived_from=("lysine",))).pairs) == ids(nosub.pairs))

    counted = filter_pairs(s, PairFilter(lab="tested", wildtype="exclude"), materialize=False)
    check("counting only gives the same number, levels and left-out pairs, with the first few pairs as examples", counted.count == len(t_wt.pairs) and counted.levels == t_wt.levels
          and counted.left_out == t_wt.left_out and 0 < len(counted.pairs) <= 5, (counted.count, len(t_wt.pairs), len(counted.pairs)))
    check("... also without a filter", filter_pairs(s, PairFilter(), materialize=False).count == len(empty.pairs))
    # ------------------------------------------------------------ the levels the count shows
    levels = filter_pairs(s, PairFilter(wildtype="only", derived_from=("lysine",), lab="tested")).levels
    counts = [lv["count"] for lv in levels]
    check("the count has a step for every level that has a filter, each no larger than the one before", [lv["level"] for lv in levels] == ["all", "synthetase", "substrate", "pair"] and counts == sorted(counts, reverse=True)
          and counts[0] == len(everything) + sum(empty.left_out.values()), levels)
    check("without filters there is only the first step", [lv["level"] for lv in empty.levels] == ["all"])
    check("the last step is the number of pairs that match (the pairs, and those that cannot be made)", filter_pairs(s, PairFilter(lab="tested")).levels[-1]["count"] == len(preset("tested").pairs) + sum(preset("tested").left_out.values()))

    # ------------------------------------------------------------ the count does not depend on the jobs of the campaign; creating jobs changes only the 'no job' filter
    before = len(filter_pairs(s, PairFilter(lab="tested")).pairs)
    before_none = len(filter_pairs(s, PairFilter(lab="tested", jobs="none")).pairs)
    report = create_jobs(s, WORK / "euler", Settings(pair_filter=PairFilter(lab="tested", jobs="none")), limit=3, campaign="filtertest")
    check("jobs made from a filter: three jobs (--limit), and the report carries what the filter left out", len(report.created) == 3 and report.pairs == 3 and report.left_out == filter_pairs(s, PairFilter(lab="tested", jobs="none")).left_out, (report.created, report.pairs, report.skipped))
    check("the count of a filter stays the same once jobs exist in the campaign", len(filter_pairs(s, PairFilter(lab="tested"), "filtertest").pairs) == before)
    check("... only 'no job yet' counts them", len(filter_pairs(s, PairFilter(lab="tested", jobs="none")).pairs) == before_none - 3)
    meta = json.loads((WORK / "euler" / report.created[0] / "run.json").read_text(encoding="utf-8"))
    check("run.json records the filter and why the pair was selected", meta["selection"]["selector"] == "filter" and meta["selection"]["filter"] == {"jobs": "none", "lab": "tested"}
          and meta["selection"]["reason"] == "filter: tested in the lab; no Boltz job yet", meta["selection"])
    left = create_jobs(s, WORK / "euler-left", Settings(pair_filter=PairFilter(lab="tested")), campaign=None, dry_run=True)
    check("a dry run reports the pairs that cannot be made", left.left_out == preset("tested").left_out and left.pairs == len(preset("tested").pairs), (left.left_out, left.pairs))
    unchanged = create_jobs(s, WORK / "euler", Settings(selector="tested"), campaign=None, dry_run=True, limit=2)
    check("a fixed selector still works the same way", unchanged.pairs == len(select_pairs(s, "tested")[:2]) and unchanged.left_out == {})

# ---------------------------------------------------------------- the script
env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
script = ROOT / "scripts" / "create_euler_jobs.py"


def run_script(*args):
    return subprocess.run([sys.executable, str(script), "--dry-run", "--out", str(WORK / "script-out"), *args], cwd=ROOT, env=env, capture_output=True, text=True)


run = run_script("--select", '{"lab": "tested", "wildtype": "exclude"}', "--limit", "3")
check("--select takes the filter as JSON and says what selected the pairs", run.returncode == 0 and "selected (filter: variants only; tested in the lab)" in run.stdout, run.stdout[-300:] + run.stderr[-300:])
check("... and the pairs that cannot be made", "cannot be made and are left out" in run_script("--select", '{"lab": "tested"}', "--limit", "2").stdout)
check("--select with a mistake stops with the reason", run_script("--select", '{"lab": "x"}').returncode != 0 and "pair filter" in run_script("--select", '{"lab": "x"}').stderr)
check("--pairs and --select together are refused", "not both" in run_script("--pairs", "tested", "--select", "{}").stderr)
check("without either the default selector is used", "('tested')" in run_script("--limit", "2").stdout)

# ---------------------------------------------------------------- the admin task
task = next(t for t in TASKS if t.id == "euler-jobs")
normal = [p.name for p in task.params if not p.advanced]
advanced = [p.name for p in task.params if p.advanced]
check("the filter, the substrate form and the campaign are the normal options", normal == ["select", "substrate_form", "campaign"], normal)
check("predictions per pair, recycling steps and the MSA are advanced options (with the others that were)", {"predictions", "recycling_steps", "missing_msa", "sampling_steps", "oligomer", "limit", "out"} == set(advanced), advanced)
check("the filter starts as the tested pairs", next(p for p in task.params if p.name == "select").start == PairFilter.from_dict(PRESETS["tested"]).to_json() == '{"lab": "tested"}')
args, clean = task.build_args({"select": ' {"wildtype": "only",  "lab": "tested"} ', "campaign": "x"})
check("the filter goes to the script as --select with the normalised JSON", '--select={"lab": "tested", "wildtype": "only"}' in args and "--campaign=x" in args and not any(a.startswith("--pairs") for a in args), args)
for bad in ('{"lab": "x"}', "{oops", '{"zzz": 1}'):
    try:
        task.build_args({"select": bad})
        check(f"the admin refuses a bad filter {bad}", False)
    except AdminError as exc:
        check(f"the admin refuses a bad filter {bad}", "Pairs" in str(exc), exc)

# ---------------------------------------------------------------- the endpoints
client = TestClient(app)
r = client.get("/api/ui/admin/pair-filter/options")
body = r.json()
check("options: organisms, scaffolds, parent amino acids, the choices with their labels and the presets", r.status_code == 200 and body["organisms"] and body["scaffolds"] and body["derived_from"]
      and {c["key"] for c in body["choices"]["jobs"]} == {"any", "none", "has", "outdated", "missing"} and {p["name"] for p in body["presets"]} == set(PRESETS)
      and all("label" in c for c in body["choices"]["lab"]) and body["default_campaign"], r.text[:200])
r = client.get("/api/ui/admin/pair-filter/preview", params={"select": '{"lab": "tested"}'})
body = r.json()
with SessionLocal() as s:
    expected = filter_pairs(s, PairFilter(lab="tested"))
check("preview: the count, its steps, what is left out, the words and a few examples", r.status_code == 200 and body["count"] == len(expected.pairs) and body["n_synthetases"] == expected.n_synthetases
      and body["levels"][-1]["level"] == "pair" and body["left_out_total"] == sum(expected.left_out.values()) and body["description"] == "tested in the lab" and 0 < len(body["examples"]) <= 5, r.text[:300])
check("preview: no filter at all is every pair; a bad filter is a 400 with the reason", client.get("/api/ui/admin/pair-filter/preview").json()["count"] == len(everything)
      and client.get("/api/ui/admin/pair-filter/preview", params={"select": '{"lab": "x"}'}).status_code == 400 and "pair filter" in client.get("/api/ui/admin/pair-filter/preview", params={"select": '{"lab": "x"}'}).json()["detail"])
check("preview: the campaign is where outdated jobs are looked for", client.get("/api/ui/admin/pair-filter/preview", params={"select": '{"jobs": "outdated", "substrate": "either"}', "campaign": "nope"}).json()["count"] == 0)
check("the admin page lists the filter as a parameter of its own kind", any(p["kind"] == "pair_filter" for t in client.get("/api/ui/admin").json()["tasks"] if t["id"] == "euler-jobs" for p in t["params"]))

finish()
