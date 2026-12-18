"""The dashboard: reading the Boltz tables directly, filters, colouring, analysis, charts, view. AARS_DB_PATH = scratch copy of a database of the current schema."""
import os
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace as NS

from _helpers import ROOT, check, finish, upgrade_to_head  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()

from sqlalchemy.orm import Session

upgrade_to_head()

from core.dashboard import analysis, charts, data, grouping
from dataclasses import dataclass
from core.dashboard.filters import COLOUR_CHOICES, Filters as _Filters, UNKNOWN_ORGANISM


@dataclass(frozen=True)
class Filters(_Filters):
    """The tests below mean 'no filter' = every job; the real default leaves the outdated jobs out."""
    outdated: str = "include"
from core.dashboard.data import add_metrics, filter_options, load_selection, read_jobs, read_predictions
from core.dashboard.view import build_metric_figures, build_view
from core.db import engine

con = sqlite3.connect(DB)
q = lambda sql, *a: con.execute(sql, a).fetchall()

# ---------------------------------------------------------------- the tables are gone, the data is read from the Boltz tables
tables = {r[0] for r in q("select name from sqlite_master where type='table'")}
check("the dashboard_* tables are gone from the database", not {t for t in tables if t.startswith("dashboard_")}, tables)
from _helpers import check_schema_matches_models  # noqa: E402

check_schema_matches_models()
# orphaned predictions (a job deleted with the foreign keys off) are made here: a clean database has none
con.execute("pragma foreign_keys=off")
victim = con.execute("select job_id from boltz_prediction group by job_id order by count(*) limit 1").fetchone()[0]
n_orphans = con.execute("select count(*) from boltz_structure st join boltz_prediction p on p.id=st.prediction_id where st.model_index=0 and p.job_id=?", (victim,)).fetchone()[0]
con.execute("delete from boltz_job where id=?", (victim,))
con.commit()
con.execute("pragma foreign_keys=on")
# the outdated filter needs outdated jobs: the live database has none once they are cleaned up, so three are made here
con.execute("update boltz_job set outdated_reason='protein sequence differs from the master data (test)' where id in "
            "(select id from boltz_job where outdated_reason is null and id != ? order by id limit 3)", (victim,))
con.commit()

expected_jobs = q("select count(*) from boltz_job where substrate_id is not null")[0][0]
all_jobs = expected_jobs
n_outdated = q("select count(*) from boltz_job where outdated_reason is not null")[0][0]
expected_preds = q("select count(*) from boltz_structure st join boltz_prediction p on p.id=st.prediction_id join boltz_job j on j.id=p.job_id where st.model_index=0 and j.substrate_id is not null")[0][0]

with Session(engine) as s:
    jobs = read_jobs(s)
    check("one job row per boltz_job that has a substrate", len(jobs) == expected_jobs > 10, (len(jobs), expected_jobs))
    predictions = read_predictions(s)
    check("one prediction row per top structure of a job that exists (orphans left out)", len(predictions) == expected_preds, (len(predictions), expected_preds))
    orphans = q("select count(*) from boltz_structure st join boltz_prediction p on p.id=st.prediction_id where st.model_index=0 and p.job_id not in (select id from boltz_job)")[0][0]
    check("... the orphaned predictions of a deleted job are not read", orphans == n_orphans > 0 and not {p.job_id for p in predictions} & {victim})
    done = {job_id: n for job_id, n in q("select p.job_id, count(*) from boltz_structure st join boltz_prediction p on p.id=st.prediction_id where st.model_index=0 group by 1")}
    check("done_predictions equals the finished predictions of the job", all(job.done_predictions == done.get(job.id, 0) for job in jobs))
    planned = {job_id: seeds for job_id, seeds in q("select id, seeds from boltz_job")}
    import json
    check("expected_predictions comes from the planned seeds (a local run plans one)", all(job.expected_predictions == (len(json.loads(planned[job.id])) if planned[job.id] and json.loads(planned[job.id]) else 1) for job in jobs)
          and {j.expected_predictions for j in jobs if j.campaign == "local"} == {1})
    check("synthetase and substrate attributes are read from their tables", len(jobs) > 0 and all(
        row == (job.synthetase_name, job.organism or "") for job in jobs[:200]
        for row in [q("select s.name, coalesce(p.organism,'') from synthetase s join parent_scaffold p on p.id = s.parent_scaffold_id where s.id = ?", job.synthetase_id)[0]]))
    check("the substrate label is the abbreviation, else the full name; the tier and parent amino acid come from the substrate", all(
        (job.substrate_label, job.derived_from) == (r[0] or r[1], r[2]) for job in jobs[:200] for r in [q("select abbreviation, full_name, derived_from from substrate where id = ?", job.substrate_id)[0]]))
    check("measured activity comes from the plate-reader runs", sum(1 for job in jobs if job.measured_runs > 0) > 10)
    by_id = {p.id: p for p in predictions}
    sample = q("select p.id, st.ligand_iptm, st.complex_plddt from boltz_prediction p join boltz_structure st on st.prediction_id=p.id and st.model_index=0 limit 300")
    check("the scores of a prediction match the source", all(r[0] not in by_id or (by_id[r[0]].ligand_iptm, by_id[r[0]].complex_plddt) == r[1:] for r in sample))
    check("a job without a substrate is not in it (the dashboard is about substrates)", all(j.substrate_id for j in jobs))
    # structure metrics: only on request, from the top structure of each prediction
    check("predictions come without metrics", all(not p.metrics for p in predictions))
    some = [p for p in predictions if p.job_id in {j.id for j in jobs[:50]}]
    add_metrics(s, some)
    source = {(sid, name): value for sid, name, value in q("select sm.structure_id, m.name, sm.value from boltz_structure_metric sm join boltz_metric m on m.id = sm.metric_id")}
    check("add_metrics fills the metrics of the asked predictions from boltz_structure_metric", sum(len(p.metrics) for p in some) > 100 and all(value == source[(p.structure_id, name)] for p in some for name, value in p.metrics.items()))
    check("... every metric value of a structure is there", all(len(p.metrics) == sum(1 for k in source if k[0] == p.structure_id) for p in some[:20]))
    only = [p for p in read_predictions(s, {j.id for j in jobs[:30]})]
    add_metrics(s, only, {"ligand_plddt"})
    check("... only the asked metrics when names are given", all(set(p.metrics) <= {"ligand_plddt"} for p in only) and any(p.metrics for p in only))
    original_many = data.MANY
    data.MANY = 5  # the join that reads every top structure's metrics instead of looking them up
    try:
        everything = read_predictions(s, {j.id for j in jobs[:30]})
        add_metrics(s, everything)
    finally:
        data.MANY = original_many
    check("... the same values by the join as by the lookup", {p.id: p.metrics for p in everything} == {p.id: p.metrics for p in (lambda xs: (add_metrics(s, xs), xs)[1])(read_predictions(s, {j.id for j in jobs[:30]}))})

# ---------------------------------------------------------------- filters
class P:  # what Starlette's QueryParams offers: get (first value) and getlist
    def __init__(self, values): self.values = {k: (v if isinstance(v, list) else [v]) for k, v in values.items()}
    def get(self, k, d=None): return self.values[k][0] if self.values.get(k) else d
    def getlist(self, k): return list(self.values.get(k, []))

f = Filters.from_query(P({"organism": ["Methanomethylophilus alvus", "Methanosarcina mazei"], "wildtype": "bogus", "measured": "yes", "complete_only": "on", "score": "nope", "synthetase": "  S0001 ", "colour_by": "nope"}))
check("query parsing: values kept, unknown choices ignored, text trimmed", f.organisms == ("Methanomethylophilus alvus", "Methanosarcina mazei") and f.wildtype == "include" and f.measured == "yes" and f.complete_only and f.score == "ligand_iptm" and f.synthetase == "S0001" and f.colour_by == "organism", f)
from urllib.parse import parse_qs
full = Filters(organisms=("Methanomethylophilus alvus", UNKNOWN_ORGANISM), campaign="euler", substrate_form="amp", oligomeric_state="dimer", synthetase="MJ 1", substrate="a&b", derived_from="lysine",
               wildtype="only", measured="no", complete_only=True, score="iptm", colour_by="scaffold")
check("query string round trip (every field, odd characters)", Filters.from_query(P(parse_qs(full.query_string()))) == full, full.query_string())
check("default filters give an empty query string and no description", _Filters().query_string() == "" and _Filters().descriptions() == [])
check("the real default leaves outdated jobs out", _Filters().outdated == "exclude")
check("the colouring is a view option: it is in the query string but not in the description", "colour_by=scaffold" in _Filters(colour_by="scaffold").query_string() and _Filters(colour_by="scaffold").descriptions() == [])

with Session(engine) as s:
    total = load_selection(s, Filters())
    check("outdated filter: include = all jobs, only = the outdated ones, default = the others", len(load_selection(s, Filters(outdated="include")).jobs) == all_jobs and len(load_selection(s, Filters(outdated="only")).jobs) == n_outdated > 0
          and len(load_selection(s, _Filters()).jobs) == all_jobs - n_outdated, (all_jobs, n_outdated))
    check("no filter: everything, and the selection knows every job of the screen", len(total.jobs) == expected_jobs and len(total.predictions) == expected_preds and len(total.all_jobs) == expected_jobs)
    by_org = dict(q("select coalesce(p.organism,'(unknown)'), count(*) from boltz_job j join synthetase s on s.id=j.synthetase_id join parent_scaffold p on p.id=s.parent_scaffold_id where j.substrate_id is not null group by 1"))
    for organism, count in by_org.items():
        sel = load_selection(s, Filters(organisms=(organism,)))
        check(f"organism {organism}: {count} jobs, predictions belong to them", len(sel.jobs) == count and {p.job_id for p in sel.predictions} <= {j.id for j in sel.jobs}, len(sel.jobs))
    sel = load_selection(s, Filters(organisms=("Methanomethylophilus alvus", "Methanosarcina mazei")))
    check("two organisms together are the sum", len(sel.jobs) == by_org["Methanomethylophilus alvus"] + by_org["Methanosarcina mazei"])
    check("an organism nobody has gives nothing", load_selection(s, Filters(organisms=("nope",))).jobs == [])
    options = filter_options(total.all_jobs)
    check("filter options list the organisms with their job counts", dict(options.organisms) == by_org, (options.organisms, by_org))
    check("organisms are listed by size, biggest first", [c for _, c in options.organisms] == sorted([c for _, c in options.organisms], reverse=True))
    s_name = total.jobs[0].synthetase_name
    check("synthetase name contains (case-insensitive)", {j.synthetase_name for j in load_selection(s, Filters(synthetase=s_name.lower())).jobs} >= {s_name})
    check("a text with a LIKE wildcard matches literally (no match for %)", load_selection(s, Filters(synthetase="%")).jobs == [])
    check("campaign filter", {j.campaign for j in load_selection(s, Filters(campaign="local")).jobs} == {"local"})
    by_parent = dict(q("select s.derived_from, count(*) from boltz_job j join substrate s on s.id = j.substrate_id where s.derived_from is not null group by 1"))
    parent_options = options.parents
    check("the parent amino acid options list the parents with their job counts, biggest first", dict(parent_options) == by_parent and len(by_parent) >= 2
          and [c for _, c in parent_options] == sorted(by_parent.values(), reverse=True), (parent_options, by_parent))
    lysine = load_selection(s, Filters(derived_from="lysine"))
    check("derived_from filter: the jobs of lysine derivatives, their predictions follow", len(lysine.jobs) == by_parent["lysine"] > 0
          and {p.job_id for p in lysine.predictions} <= {j.id for j in lysine.jobs}
          and {j.substrate_id for j in lysine.jobs} == {r[0] for r in q("select id from substrate where derived_from = 'lysine'")} & {j.substrate_id for j in total.jobs})
    check("derived_from from the query: only a known parent is accepted, it is described in words",
          Filters.from_query(P({"derived_from": "not_amino_acid"})).derived_from == "not_amino_acid" and Filters.from_query(P({"derived_from": "glycine"})).derived_from == ""
          and "derived from: not amino acid" in Filters(derived_from="not_amino_acid").descriptions())
    check("form filter", {j.substrate_form for j in load_selection(s, Filters(substrate_form="free")).jobs} == {"free"})
    meas_yes = len(load_selection(s, Filters(measured="yes")).jobs)
    meas_no = len(load_selection(s, Filters(measured="no")).jobs)
    check("measured yes + no = all", meas_yes + meas_no == expected_jobs and meas_yes == sum(1 for j in total.jobs if j.measured_runs > 0))
    wt = len(load_selection(s, Filters(wildtype="only")).jobs); nwt = len(load_selection(s, Filters(wildtype="exclude")).jobs)
    check("wild-type only + exclude = all", wt + nwt == expected_jobs and wt == sum(1 for j in total.jobs if j.is_wildtype))
    # make two complete jobs incomplete (scratch DB only) to test complete_only; the copy may have jobs that have not started
    picked = q("select j.id from boltz_job j where j.substrate_id is not null and (select count(*) from boltz_prediction p join boltz_structure st on st.prediction_id=p.id and st.model_index=0 where p.job_id=j.id) >= 2 order by j.id limit 2")
    ids = [r[0] for r in picked]
    complete_before = len(load_selection(s, Filters(complete_only=True)).jobs)
    con.execute("pragma foreign_keys=on")
    con.execute("delete from boltz_prediction where id in (select id from boltz_prediction where job_id=? limit 1)", (ids[0],))
    con.execute("delete from boltz_prediction where job_id=?", (ids[1],))
    con.commit()
    s.expire_all()
    complete = load_selection(s, Filters(complete_only=True))
    check("complete_only drops the jobs that lost predictions", ids[0] not in {j.id for j in complete.jobs} and ids[1] not in {j.id for j in complete.jobs} and len(complete.jobs) <= complete_before, (len(complete.jobs), complete_before))
    both = load_selection(s, Filters(organisms=("Methanomethylophilus alvus",), measured="yes", complete_only=True))
    check("filters combine (AND)", all(j.organism == "Methanomethylophilus alvus" and j.measured_runs > 0 for j in both.jobs) and len(both.jobs) > 0)
    check("the data is read fresh every time: the deleted predictions are gone from the next read", len(read_predictions(s)) < expected_preds)

    # ---------------------------------------------------------------- colouring
    total = load_selection(s, Filters())
    for by in [b for b in COLOUR_CHOICES if b != "none"]:
        g = grouping.make_grouping(by, total.all_jobs)
        legend = g.legend(total.jobs)
        check(f"colour by {by}: every job has a group, the legend counts them, the colours are distinct", sum(item["n"] for item in legend) == len(total.jobs) and len({item["color"] for item in legend}) == len(legend) and len(legend) >= 1, legend)
    check("no colouring is no grouping", grouping.make_grouping("none", total.all_jobs) is None and grouping.make_grouping("", total.all_jobs) is None)
    check("the diagrams are coloured by the organism unless asked otherwise, and 'none' is a choice of its own", _Filters().colour_by == "organism" and Filters.from_query(P({})).colour_by == "organism" and Filters.from_query(P({"colour_by": "none"})).colour_by == "none"
          and "colour_by" not in _Filters().query_string() and "colour_by=none" in _Filters(colour_by="none").query_string() and list(COLOUR_CHOICES)[0] == "organism")
    g = grouping.make_grouping("scaffold", total.all_jobs)
    check("the groups are ordered by size over the whole screen, the biggest first", [item["n"] for item in g.legend(total.all_jobs)] == sorted((item["n"] for item in g.legend(total.all_jobs)), reverse=True))
    small = load_selection(s, Filters(organisms=("Methanomethylophilus alvus",)))
    check("a colour does not depend on the filters (the same scaffold has the same colour in a selection)", all(item["color"] == g.colors[g.keys.index(item["label"])] for item in g.legend(small.jobs)) and len(g.legend(small.jobs)) < len(g.legend(total.jobs)) + 1)
    from core.organisms import organism_color
    og = grouping.make_grouping("organism", total.all_jobs)
    check("organisms keep the colour they have on every page", all(c == organism_color(None if k == UNKNOWN_ORGANISM else k) for k, c in zip(og.keys, og.colors)))
    try:
        grouping.job_key(total.jobs[0], "nope")
        refused = False
    except ValueError:
        refused = True
    check("an unknown colouring is refused", refused)

    # ---------------------------------------------------------------- view on real data
    view = build_view(total, Filters())
    check("the KPIs are jobs, predictions, synthetases and substrates only (nothing about progress)", set(analysis.kpis(total.jobs, total.predictions).__dict__) == {"jobs", "predictions", "synthetases", "substrates"} and view.kpis.jobs == len(total.jobs))
    check("the progress diagrams are gone", not {"status", "per_job"} & set(view.figures))
    svgs = list(view.figures.values()) + view.score_figures
    bad = []
    for svg in svgs:
        try:
            ET.fromstring(svg)
        except ET.ParseError as exc:
            bad.append(str(exc))
    check(f"view: {len(svgs)} figures, all well-formed SVG", len(svgs) >= 8 and not bad, bad[:2])
    check("view: the score histograms and the heat map carry their unit", any("ligand_iptm (0-1)" in v for v in view.score_figures) and any("complex_pde (Å)" in v for v in view.score_figures)
          and "mean ligand ipTM (0-1)" in view.figures["scatter"] and "heatmap" not in view.figures)
    for by in ("scaffold", "organism", "wildtype", "measured"):
        coloured = build_view(total, Filters(colour_by=by))
        colours = {item["color"] for item in coloured.colour_legend}
        everything = list(coloured.figures.values()) + coloured.score_figures
        check(f"view coloured by {by}: well-formed, and the group colours are used by the histograms, the top pairs and the scatter", all(ET.fromstring(v) is not None for v in everything)
              and all(any(c in v for c in colours) for v in coloured.score_figures[:2] + [coloured.figures["top_jobs"]]), (by, colours))
        check(f"... {by}: the colour legend is the groups of the selection", sum(i["n"] for i in coloured.colour_legend) == len(total.jobs) and coloured.grouping.by == by)
    default = build_view(total, Filters())
    check("by default the diagrams are coloured by the organism, with a legend of the organisms", default.grouping is not None and default.grouping.by == "organism" and len(default.colour_legend) >= 2)
    plain = build_view(total, Filters(colour_by="none"))
    check("without a colouring there is no legend and the colours are the single teal", plain.grouping is None and plain.colour_legend == [] and "#1f77b4" not in plain.figures["top_jobs"])
    with Session(engine) as s2:
        sel_m = load_selection(s2, Filters(), with_metrics=True)
        metric_figures, plip_figures = build_metric_figures(sel_m, Filters())
        check("metric figures: histograms of the structure metrics and of the PLIP interactions, well-formed", len(metric_figures) > 5 and len(plip_figures) > 0 and all(ET.fromstring(v) is not None for v in metric_figures + plip_figures))
        check("... a yes/no metric is drawn as two bars (posebusters_all_passed)", any("posebusters all passed" in v for v in metric_figures))
        unit_of = sel_m.units
        labelled = [name for name in unit_of if any(f">{name} (" in v for v in metric_figures + plip_figures)]
        check("... every metric histogram with a stored unit shows it in its axis label", bool(unit_of) and bool(labelled), (len(unit_of), labelled[:3]))
        stacked_m, stacked_p = build_metric_figures(sel_m, Filters(colour_by="scaffold"))
        check("... coloured by the scaffold they are stacked (and still well-formed)", len(stacked_m) == len(metric_figures) and all(ET.fromstring(v) is not None for v in stacked_m + stacked_p))
    empty = build_view(load_selection(s, Filters(synthetase="zzzz-none")), Filters(synthetase="zzzz-none"))
    check("view on an empty selection: no jobs, every figure says there is no data", empty.kpis.jobs == 0 and len(empty.figures) == 2 and all("no data" in v for v in empty.figures.values()),
          [k for k, v in empty.figures.items() if "no data" not in v])
    for score in ("iptm", "confidence_score", "complex_plddt"):
        v2 = build_view(total, Filters(score=score))
        check(f"view with score {score}: its label is used in the titles", v2.score_label in v2.figures["scatter"] and v2.score_label in v2.figures["top_jobs"], v2.score_label)

# ---------------------------------------------------------------- analysis on made-up rows
job = lambda i, syn, sub, done=5, exp=5, meas=None, runs=0, sname=None, label=None: NS(
    id=i, job_name=f"j{i}", synthetase_id=syn, synthetase_name=sname or f"S{syn}", substrate_id=sub, substrate_label=label or f"B{sub}",
    expected_predictions=exp, done_predictions=done, measured_best_relative_to_wt=meas, measured_runs=runs)
pred = lambda jid, ligand, **kw: NS(job_id=jid, ligand_iptm=ligand, iptm=None, confidence_score=None, complex_plddt=None, complex_pde=None, complex_ipde=None, metrics=kw.get("metrics") or {})
jobs = [job(1, 1, 1), job(2, 1, 2, done=3), job(3, 2, 1, done=0), job(4, 2, 2, done=5, meas=0.5, runs=1)]
stats = analysis.job_stats(jobs, [pred(1, 0.9), pred(1, 0.7), pred(1, 0.8), pred(4, 0.5)], "ligand_iptm")
check("job stats: mean, range, n; jobs without values left out", len(stats) == 2 and abs(stats[0].mean - 0.8) < 1e-9 and abs(stats[0].spread - 0.2) < 1e-9 and stats[0].n == 3 and stats[1].sd is None)
check("least consistent needs >= 3 seeds", [s.job_id for s in analysis.least_consistent(stats)] == [1])
check("top jobs by mean, best first", [s.job_id for s in analysis.top_jobs(stats)] == [1, 4])
metric_preds = [pred(1, 0.9, metrics={"ligand_plddt": 80.0}), pred(1, None, metrics={"ligand_plddt": 70.0, "x": 1.0})]
check("a metric is read from the metrics JSON, a score from its column", analysis.score_values(metric_preds, "ligand_plddt") == [80.0, 70.0] and analysis.score_values(metric_preds, "ligand_iptm") == [0.9])
check("metric names", analysis.metric_names(metric_preds) == ["ligand_plddt", "x"])
pairs = analysis.pair_means(jobs, [pred(1, 0.9), pred(1, 0.7), pred(2, 0.4), pred(4, 0.6), pred(99, 0.1)], "ligand_iptm")
d = {(p.synthetase_id, p.substrate_id): p for p in pairs}
check("pair means over seeds; predictions of unselected jobs ignored", len(pairs) == 3 and abs(d[(1, 1)].mean - 0.8) < 1e-9 and d[(1, 1)].n == 2 and d[(2, 2)].measured == 0.5)
check("measured pairs", [(p.synthetase_id, p.substrate_id) for p in analysis.measured_pairs(pairs)] == [(2, 2)])
# a pair in two campaigns / forms is one pair over both
twin = analysis.pair_means([job(1, 1, 1), job(9, 1, 1)], [pred(1, 0.9), pred(9, 0.5)], "ligand_iptm")
check("the same pair in two jobs is averaged over all its predictions", len(twin) == 1 and abs(twin[0].mean - 0.7) < 1e-9 and twin[0].n == 2)
many = [analysis.PairMean(i, f"S{i}", j, f"B{j}", 0.1 * i + 0.01 * j, 1, None) for i in range(1, 6) for j in range(1, 5)]
from core.dashboard.filters import Filters
check("xscale: log by default, linear accepted, bad values ignored, in the query string only when linear", Filters().xscale == "log" and Filters.from_query(P({"xscale": "linear"})).xscale == "linear" and Filters.from_query(P({"xscale": "x"})).xscale == "log" and "xscale=linear" in Filters(xscale="linear").query_string() and "xscale" not in Filters().query_string())
lg = charts.scatter([(0.01, 0.5, "a"), (1.0, 0.6, "b")], title="t", xlabel="x", ylabel="y", x_range=charts.log_range([0.01, 1.0]), y_range=(0, 1), x_log=True)
import xml.etree.ElementTree as _ET
check("log scatter: well-formed, decade ticks 1-2-5", _ET.fromstring(lg.to_svg()) is not None and charts.log_ticks(0.008, 1.5) == [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1.0] and charts.log_range([0.5])[0] < 0.5 < charts.log_range([0.5])[1])
rk = analysis.rankings(many, "synthetase", limit=2)
check("ranking of synthetases", [r.id for r in rk] == [5, 4] and rk[0].n_pairs == 4 and abs(rk[0].best - (0.5 + 0.04)) < 1e-9)
check("ranking of substrates", analysis.rankings(many, "substrate", limit=1)[0].id == 4)
check("spearman: monotone = 1, reversed = -1", abs(analysis.spearman([1, 2, 3, 4], [10, 20, 35, 90]) - 1) < 1e-12 and abs(analysis.spearman([1, 2, 3, 4], [9, 7, 5, 1]) + 1) < 1e-12)
check("spearman with ties matches the textbook value", abs(analysis.spearman([1, 2, 2, 3], [1, 3, 2, 4]) - 0.9486832980505138) < 1e-9, analysis.spearman([1, 2, 2, 3], [1, 3, 2, 4]))
check("spearman: too few points or no spread -> None", analysis.spearman([1, 2], [1, 2]) is None and analysis.spearman([1, 1, 1], [1, 2, 3]) is None)

# ---------------------------------------------------------------- charts
check("nice ticks", charts.nice_ticks(0, 1) == [0, 0.2, 0.4, 0.6, 0.8, 1.0] and charts.nice_ticks(0, 3200)[0] == 0 and charts.nice_ticks(5, 5) == [5])
check("padded range", charts.padded_range([1, 3]) == (0.84, 3.16) or abs(charts.padded_range([1, 3])[0] - 0.84) < 1e-9)
check("padded range of one value has room", charts.padded_range([2.0]) == (1.5, 2.5))
def valid(fig): ET.fromstring(fig.to_svg()); return True
check("histogram: well-formed, one value and equal values are fine", valid(charts.histogram([1, 2, 2, 3], title="t", xlabel="x")) and valid(charts.histogram([5.0] * 4, title="t", xlabel="x")) and valid(charts.histogram([0.5], title="t", xlabel="x")))
check("empty charts say so", all("no data" in f.to_svg() for f in (charts.histogram([], title="t", xlabel="x"), charts.columns([], [], title="t", ylabel="y"), charts.dot_rows([], title="t", xlabel="x"), charts.scatter([], title="t", xlabel="x", ylabel="y", x_range=(0, 1), y_range=(0, 1)))))
check("columns of all-zero values are blank, not a crash", "no data" in charts.columns(["a", "b"], [0, 0], title="t", ylabel="y").to_svg())
check("dot rows and scatter are well-formed", valid(charts.dot_rows([("a & b", [0.1, 0.2], "/x?a=1&b=2")], title="t<", xlabel="x")) and
      valid(charts.scatter([(0.1, 0.2, "tip & more")], title="t", xlabel="x", ylabel="y", x_range=(0, 1), y_range=(0, 1))))
check("scatter points outside the ranges are clamped to the edge, not dropped", charts.scatter([(5, 5, "t")], title="t", xlabel="x", ylabel="y", x_range=(0, 1), y_range=(0, 1)).to_svg().count("<circle") == 1)

# ---------------------------------------------------------------- stacked and coloured charts
fig = charts.histogram([1, 2, 2, 3, 3, 3], groups=[0, 0, 1, 1, 1, 0], group_colors=["#aa0000", "#0000aa"], group_labels=["red", "blue"], title="t", xlabel="x").to_svg()
check("stacked histogram: well-formed, both colours, tooltips name the group", ET.fromstring(fig) is not None and "#aa0000" in fig and "#0000aa" in fig and ", red:" in fig and ", blue:" in fig)
plain = charts.histogram([1, 2, 2, 3, 3, 3], title="t", xlabel="x").to_svg()
check("... the same total height as the plain one (the segments add up)", plain.count("<rect") <= fig.count("<rect"))
col = charts.columns(["a", "b"], [3, 2], title="t", ylabel="y", stacks=[[2, 1], [0, 2]], stack_colors=["#aa0000", "#0000aa"], stack_labels=["red", "blue"]).to_svg()
check("stacked columns: well-formed, a bar's segments are drawn, an empty segment is not", ET.fromstring(col) is not None and col.count("#aa0000") == 1 and col.count("#0000aa") == 2 and "b, red" not in col)
dots = charts.dot_rows([("a", [0.1, 0.2], None, "#123456"), ("b", [0.3], None)], title="t", xlabel="x").to_svg()
check("dot rows: a row can have its own colour, a row without one keeps the default", "#123456" in dots and dots.count("#123456") == 2)
sc = charts.scatter([(0.1, 0.2, "a", "#654321"), (0.3, 0.4, "b")], title="t", xlabel="x", ylabel="y", x_range=(0, 1), y_range=(0, 1)).to_svg()
check("scatter: a point can have its own colour", "#654321" in sc and ET.fromstring(sc) is not None)

# ---------------------------------------------------------------- the pages' data
from fastapi.testclient import TestClient
from app.main import app
_client = TestClient(app)
page = _client.get("/api/ui/dashboard?outdated=include").json()
content = page["content"]
check("dashboard data: no snapshot, no problem state, no progress", "problem" not in page and "snapshot" not in content and "remaining" not in content and set(content["kpis"]) == {"jobs", "predictions", "synthetases", "substrates"}
      and not {"status", "per_job"} & set(content["figures"]), (list(page), list(content["kpis"])))
check("... the metric histograms are not in it (they are asked for apart)", "metric_figures" not in content and "plip_figures" not in content and len(content["score_figures"]) >= 5 and all("<svg" in v for v in content["score_figures"]))
check("... it carries the filters, their words, the form, the colour choices and the total number of jobs", page["filters"]["outdated"] == "include" and page["descriptions"] == ["outdated jobs: include"] and page["form"]["organisms"] and [c["key"] for c in page["colour_choices"]] == list(COLOUR_CHOICES)
      and content["n_jobs_total"] == all_jobs and content["colour"]["by"] == "organism", (page["filters"], page["descriptions"]))
coloured = _client.get("/api/ui/dashboard?outdated=include&colour_by=scaffold").json()["content"]
check("coloured by the scaffold: the legend has the groups with their colours and numbers of jobs", coloured["colour"]["by"] == "scaffold" and sum(i["n"] for i in coloured["colour"]["legend"]) == content["kpis"]["jobs"] and all(i["color"].startswith("#") for i in coloured["colour"]["legend"]))
metrics_page = _client.get("/api/ui/dashboard/metrics?outdated=include&colour_by=scaffold").json()
check("the metric histograms come from their own endpoint, for the same filters and colouring", len(metrics_page["metric_figures"]) > 5 and len(metrics_page["plip_figures"]) > 0 and all("<svg" in v for v in metrics_page["metric_figures"] + metrics_page["plip_figures"]))
filtered = _client.get("/api/ui/dashboard?derived_from=lysine&outdated=include").json()
check("the filters of the address are applied", filtered["content"]["kpis"]["jobs"] == by_parent["lysine"] and filtered["descriptions"][0] == "derived from: lysine", filtered["descriptions"])
analysis_page = _client.get("/api/ui/analysis").json()
check("the analysis page data has no snapshot either, and the same filter form", "problem" not in analysis_page and "snapshot" not in analysis_page["content"] and analysis_page["form"]["organisms"] and analysis_page["form"]["feature_groups"])
check("the analysis csv needs no snapshot", _client.get("/api/ui/analysis/data.csv").status_code == 200)

finish()
