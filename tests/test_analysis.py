"""The analysis page: the statistics on synthetic data with known answers, the dataset read from the Boltz tables (filters, analysis set, pair
metrics), and the page, its partial and the CSV. AARS_DB_PATH = scratch copy of a database of the current schema."""
import csv
import io
import os
import sqlite3
from pathlib import Path

import numpy as np

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)

from scipy import stats  # noqa: E402

from core.analysis.pca import fit_pca, spearman, standardise  # noqa: E402

# ---------------------------------------------------------------- the statistics on data with known answers
rng = np.random.default_rng(1)
n = 600
latent = rng.normal(size=(n, 3)) * np.array([3.0, 1.5, 0.5])  # three directions of very different size
mixing = rng.normal(size=(3, 8))
X = latent @ mixing + rng.normal(scale=0.05, size=(n, 8))
pca = fit_pca(X)
Z, _, _ = standardise(X)
check("PCA: the explained shares add up to 1 and fall", abs(pca.explained.sum() - 1) < 1e-9 and np.all(np.diff(pca.explained) <= 1e-12), list(pca.explained))
check("PCA: three components carry the three latent directions", pca.explained[:3].sum() > 0.99, pca.explained[:3].sum())
check("PCA: the loadings are orthonormal", np.allclose(pca.loadings.T @ pca.loadings, np.eye(pca.k), atol=1e-8))
check("PCA: the scores are the standardised data on the loadings, uncorrelated, with the variance the shares say",
      np.allclose(pca.scores, Z @ pca.loadings) and np.allclose(np.corrcoef(pca.scores[:, :3].T), np.eye(3), atol=1e-8)
      and np.allclose(pca.scores.var(axis=0) / (Z.var(axis=0).sum()), pca.explained, atol=1e-9))
check("PCA: the largest loading of a component is positive (the sign is not left to chance)", all(pca.loadings[np.abs(pca.loadings[:, k]).argmax(), k] > 0 for k in range(pca.k)))
scaled = fit_pca(X * np.array([1, 1000, 1, 1, 0.001, 1, 1, 1]))
check("PCA: a column in another unit changes nothing (standardised)", np.allclose(scaled.explained, pca.explained, atol=1e-9))
constant = np.column_stack([X, np.full(n, 5.0)])
check("PCA: a column that does not vary is harmless", fit_pca(constant).k <= 8 and np.isfinite(fit_pca(constant).scores).all())

a, b = rng.normal(size=200), rng.normal(size=200)
b = b + 0.5 * a
ours, theirs = spearman(a, b), stats.spearmanr(a, b)
check("Spearman: the same as scipy's", abs(ours.rho - theirs.statistic) < 1e-12 and abs(ours.p - theirs.pvalue) < 1e-12 and ours.n == 200)
check("Spearman: no spread or too few points gives none", spearman(np.ones(10), np.arange(10.0)).rho is None and spearman(np.arange(2.0), np.arange(2.0)).rho is None)
check("Spearman: missing values are left out", spearman(np.append(a, np.nan), np.append(b, 1.0)).n == 200)

# ---------------------------------------------------------------- the dataset read from the Boltz tables of a database
from dataclasses import replace  # noqa: E402

from sqlalchemy.orm import Session  # noqa: E402

from core.analysis.dataset import PAIR_METRICS, SCORES, build_dataset, measured_activity  # noqa: E402
from core.analysis.view import Options, build_view, dataset_csv, query_string  # noqa: E402
from core.dashboard.filters import Filters  # noqa: E402
from core.dashboard.data import load_selection  # noqa: E402
from core.db import engine  # noqa: E402

con = sqlite3.connect(DB)
with Session(engine) as s:
    view = build_view(s, Filters(), Options())
    dataset = view.dataset
    check("the view is built", view.problem is None and view.pca is not None and len(dataset.rows) > 15, view.problem)
    check("the rows and the matrix agree, no value is missing, every feature varies", dataset.X.shape == (len(dataset.rows), len(dataset.features)) and np.isfinite(dataset.X).all() and (dataset.X.std(axis=0) > 0).all())
    check("scores, structure metrics and the pair metrics are all in", set(SCORES) & set(dataset.features) and set(PAIR_METRICS) <= set(dataset.features) and len(dataset.features) > 20, dataset.features)
    check("every pair is a measured pair with predictions", all(r.n_measurements >= 1 and r.n_predictions >= 1 for r in dataset.rows) and len({(r.synthetase_id, r.substrate_id) for r in dataset.rows}) == len(dataset.rows))
    check("the counts add up", dataset.n_with_predictions == len(dataset.rows) + dataset.n_incomplete and dataset.n_measured >= dataset.n_with_predictions)

    # the activity is the mean of the measurements in the analysis set (checked against the database, for the first pairs)
    sample = dataset.rows[:25]
    wrong = []
    for r in sample:
        values = [v for (v,) in con.execute(
            "select m.relative_to_wt from well_measurement m join run ru on ru.id = m.run_id join plate_well pw on pw.id = m.plate_well_id "
            "where pw.role = 'assigned_construct' and pw.synthetase_id = ? and ru.substrate_id = ? and m.in_analysis_set = 1 and m.relative_to_wt is not null",
            (r.synthetase_id, r.substrate_id))]
        if not values or abs(np.mean(values) - r.activity) > 1e-9 or len(values) != r.n_measurements:
            wrong.append((r.synthetase_name, r.substrate_label, values, r.activity))
    check("the activity of a pair is the mean of its measurements in the analysis set", not wrong, wrong[:2])
    best = build_view(s, Filters(), Options(aggregate="best")).dataset
    multi = [(a, b) for a, b in zip(dataset.rows, best.rows) if a.n_measurements > 1]
    check("'best' takes the highest of them instead", all(b.activity >= a.activity - 1e-12 for a, b in zip(dataset.rows, best.rows)) and (not multi or any(b.activity > a.activity for a, b in multi)))

    # a measurement taken out of the analysis set leaves the pair out
    victim = dataset.rows[0]
    con.execute("update well_measurement set in_analysis_set = 0 where id in (select m.id from well_measurement m join run ru on ru.id = m.run_id join plate_well pw on pw.id = m.plate_well_id "
                "where pw.synthetase_id = ? and ru.substrate_id = ?)", (victim.synthetase_id, victim.substrate_id))
    con.commit()
    again = build_view(s, Filters(), Options()).dataset
    check("a pair whose measurements are out of the analysis set is not analysed", (victim.synthetase_id, victim.substrate_id) not in {(r.synthetase_id, r.substrate_id) for r in again.rows} and len(again.rows) == len(dataset.rows) - 1)

    # the filters
    organism = max({r.organism for r in dataset.rows if r.organism}, key=lambda o: sum(r.organism == o for r in dataset.rows))
    filtered = build_view(s, Filters(organisms=(organism,)), Options()).dataset
    check("the organism filter keeps the pairs of that organism only", 0 < len(filtered.rows) < len(again.rows) and {r.organism for r in filtered.rows} == {organism})
    from sqlalchemy import select  # noqa: E402
    from core.models import Substrate  # noqa: E402
    lysine_ids = set(s.scalars(select(Substrate.id).where(Substrate.derived_from == "lysine")))
    lysine = build_view(s, Filters(derived_from="lysine"), Options())
    check("the parent amino acid filter keeps the pairs of lysine derivatives only", lysine.problem is not None or (0 < len(lysine.dataset.rows) < len(again.rows) and {r.substrate_id for r in lysine.dataset.rows} <= lysine_ids))
    check("the parent amino acid filter is part of the address", "derived_from=lysine" in query_string(Filters(derived_from="lysine"), Options()))
    by_name = build_view(s, Filters(synthetase=dataset.rows[1].synthetase_name), Options())
    check("'synthetase name contains' works as on the dashboard", by_name.problem is not None or {dataset.rows[1].synthetase_name} <= {r.synthetase_name for r in by_name.dataset.rows})
    nothing = build_view(s, Filters(synthetase="no such synthetase"), Options())
    check("a filter that matches nothing says so", nothing.problem is not None and "No measured pair" in nothing.problem and nothing.pca is None)
    few = build_view(s, Filters(synthetase=dataset.rows[1].synthetase_name, substrate=dataset.rows[1].substrate_label), Options())
    check("too few pairs for a PCA says so", few.problem is not None and "PCA needs" in (few.problem or "") or few.pca is None)
    chosen = build_view(s, Filters(), Options(features=("ligand_iptm", "sidechain_free_volume", "seed_ca_rmsd")))
    check("only the chosen features are used", chosen.dataset.features == ["ligand_iptm", "sidechain_free_volume", "seed_ca_rmsd"] and chosen.pca.k == 3)
    check("the options are part of the address", "feature=ligand_iptm" in query_string(Filters(), Options(features=("ligand_iptm",)), dataset.available)
          and query_string(Filters(), Options(features=tuple(dataset.available)), dataset.available) == "" and "scale=linear" in query_string(Filters(), Options(scale="linear")))
    linear = build_view(s, Filters(), Options(scale="linear", colour="organism", pcx=3, pcy=4))
    check("other options give a view too (linear scale, organism colours, other components)", linear.problem is None and (linear.pcx, linear.pcy) == (3, 4) and linear.organisms)
    by_substrate = build_view(s, Filters(), Options(colour="substrate"))
    check("substrate colours: one legend entry per substrate on the plot with its number of pairs, each its own colour",
          by_substrate.problem is None and len(by_substrate.substrates) == len({r.substrate_id for r in by_substrate.dataset.rows}) > 1
          and sum(item.count for item in by_substrate.substrates) == len(by_substrate.dataset.rows)
          and len({item.color for item in by_substrate.substrates}) == min(len(by_substrate.substrates), 20))
    by_synthetase = build_view(s, Filters(), Options(colour="synthetase"))
    colors = by_synthetase.synthetase_colors
    check("synthetase colours: one per synthetase of the screen, nearly all different, a legend item per synthetase on the plot",
          by_synthetase.problem is None and len(by_synthetase.synthetases) == len({r.synthetase_id for r in by_synthetase.dataset.rows}) > 3
          and len(set(colors.values())) >= 0.95 * len(colors) and all(c.startswith("#") and len(c) == 7 for c in colors.values())
          and sum(item.count for item in by_synthetase.synthetases) == len(by_synthetase.dataset.rows))
    few, prefix = None, None
    for name in sorted({item.label for item in by_synthetase.synthetases}):  # a text filter that leaves 2 to 30 synthetases (enough pairs for a PCA)
        for length in (1, 2, 3, 4):
            candidate = build_view(s, Filters(synthetase=name[:length]), Options(colour="synthetase"))
            if candidate.problem is None and 2 <= len(candidate.synthetases) <= candidate.max_legend:
                few, prefix = candidate, name[:length]
                break
        if few:
            break
    check("... a filter down to a few synthetases keeps their colours, and a legend is possible for them",
          few is not None and all(colors[item.item_id] == item.color for item in few.synthetases), prefix)
    by_substrate_filtered = build_view(s, Filters(organisms=(organism,)), Options(colour="substrate"))
    check("... and a substrate keeps its colour when the filters change", by_substrate_filtered.problem is None
          and all(by_substrate.substrate_colors[item.item_id] == item.color for item in by_substrate_filtered.substrates))
    capped = build_view(s, Filters(), Options(pcx=99, pcy=99))
    check("a component that does not exist is brought back to one that does", capped.pcx <= capped.n_components and capped.pcy <= capped.n_components)
    csv_rows = list(csv.reader(io.StringIO(dataset_csv(view))))
    check("the CSV has a header, a line per pair, the features and the components", csv_rows[0][:4] == ["synthetase", "organism", "substrate", "activity_relative_to_wt"] and len(csv_rows) == len(dataset.rows) + 1 and "PC1" in csv_rows[0] and "ligand_iptm" in csv_rows[0])
con.close()

# ---------------------------------------------------------------- the page
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)
page = client.get("/api/ui/analysis")
body = page.json()
content = body["content"]
check("the page data has the plots, the loadings, the components and the features", page.status_code == 200 and "problem" not in body and content["problem"] is None
      and set(content["figures"]) >= {"scores", "scree", "loadings"} and "cv" not in content["figures"] and "cv" not in content and content["components"] and content["features"] and content["n_pairs"] > 0)
form = body["form"]
check("... with the dashboard's filter options", form["organisms"] and form["wildtype_choices"] and form["outdated_choices"] and "measured_choices" in form and body["filters"]["wildtype"] == "include")
check("... and the options of the analysis", all(body[k] for k in ("aggregate_choices", "scale_choices", "colour_choices", "component_choices")) and sum(len(v) for v in form["feature_groups"].values()) >= 28)
by_organism = client.get("/api/ui/analysis?colour=organism").json()["content"]["organisms"]
check("the score plot carries the colours of the organisms when asked (the legend has them)", len(by_organism) > 0 and all(o["organism"] is None or o["organism"]["color"].startswith("#") for o in by_organism), by_organism)
substrate_json = client.get("/api/ui/analysis?colour=substrate").json()
by_synthetase_json = client.get("/api/ui/analysis?colour=synthetase").json()
n_synthetases = len(by_synthetase.synthetases)  # the fixture has few synthetases: they get a legend; with more than max_legend the page explains instead
check("the score plot can be coloured by synthetase: the dots carry their synthetase's colour, and the legend lists them only when there are few",
      by_synthetase_json["options"]["colour"] == "synthetase" and len(by_synthetase_json["content"]["synthetases"]) == n_synthetases
      and by_synthetase_json["content"]["max_legend"] == by_synthetase.max_legend and all(i["color"].startswith("#") for i in by_synthetase_json["content"]["synthetases"]))
if prefix:
    few_json = client.get("/api/ui/analysis?colour=synthetase&synthetase=" + prefix).json()["content"]
    check("... and then they are few enough for the legend, in their colours", 0 < len(few_json["synthetases"]) <= few_json["max_legend"] and all(i["color"].startswith("#") and i["item_id"] for i in few_json["synthetases"]))
check("the score plot can be coloured by substrate: a legend of the substrates in their colours, and dots in the substrate colours",
      substrate_json["content"]["substrates"] and all(i["color"].startswith("#") for i in substrate_json["content"]["substrates"]) and 'fill="#1f77b4"' in substrate_json["content"]["figures"]["scores"]
      and substrate_json["options"]["colour"] == "substrate")
filtered = client.get("/api/ui/analysis?organism=" + organism.replace(" ", "+") + "&scale=linear").json()
check("a filter change is answered with the filters and options echoed (the frontend keeps them in the address)", filtered["filters"]["organisms"] == [organism] and filtered["options"]["scale"] == "linear"
      and filtered["descriptions"] == ["organism: " + organism], (filtered["filters"], filtered["options"]))
check("a filter that matches nothing: the page data explains instead of failing", "No measured pair" in client.get("/api/ui/analysis?synthetase=zzzz").json()["content"]["problem"])
check("nonsense options are ignored", client.get("/api/ui/analysis?scale=cubic&pcx=abc&cv=pair&colour=blue&organism=nope").status_code == 200)
data = client.get("/api/ui/analysis/data.csv")
check("the CSV can be downloaded, with the same filters", data.status_code == 200 and data.headers["content-type"].startswith("text/csv") and "attachment" in data.headers["content-disposition"] and data.text.startswith("synthetase,organism,substrate"))
check("the dashboard page data has the shared filter rows' options", client.get("/api/ui/dashboard").status_code == 200 and client.get("/api/ui/dashboard").json()["form"]["organisms"])
check("the query string for the CSV link is part of the page data", isinstance(content["query"], str))

finish()
