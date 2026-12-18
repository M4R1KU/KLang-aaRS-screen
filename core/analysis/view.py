"""The analysis page: from the Boltz tables, the dashboard's filters to the numbers, tables and figures the template shows."""

from __future__ import annotations

import csv
import io
import math
from collections import Counter
from dataclasses import dataclass, field, replace
from urllib.parse import urlencode

import numpy as np
from sqlalchemy.orm import Session

from core.analysis import figures
from core.appsettings import get
from core.analysis.dataset import AGGREGATES, Dataset, build_dataset, feature_group, feature_label
from core.analysis.pca import Pca, correlate_columns, fit_pca
from core.dashboard import charts as dashboard_charts
from core.dashboard.charts import format_number, nice_ticks, svg
from core.dashboard.filters import Filters
from core.dashboard.data import load_selection
from core.organisms import organism_color

SCALES = {"log": "log", "linear": "linear"}
COLOURS = {"activity": "the measured activity", "organism": "the origin organism", "substrate": "the substrate", "synthetase": "the synthetase"}
# the figures are drawn at the dashboard's scale (1.6 px per point): these widths make the two columns of the top row fill the page (the plot 470 / 775, the side figures 295 / 775)
FULL_WIDTH = dashboard_charts.FULL_WIDTH
SCORE_WIDTH, SIDE_WIDTH = round(FULL_WIDTH * 470 / 775), round(FULL_WIDTH * 295 / 775)


@dataclass(frozen=True)
class Options:
    """What the page offers besides the dashboard's filters."""

    features: tuple[str, ...] = ()  # empty = every feature
    aggregate: str = "mean"  # a key of AGGREGATES: how the measurements of a pair become one activity
    scale: str = "log"  # a key of SCALES: the activity on a log or linear scale (colours and the regression)
    colour: str = "activity"  # a key of COLOURS
    pcx: int = 1
    pcy: int = 2

    @classmethod
    def from_query(cls, params) -> "Options":
        def text(name: str) -> str:
            return (params.get(name) or "").strip()

        def choice(name: str, allowed, default: str) -> str:
            return text(name) if text(name) in allowed else default

        def number(name: str, default: int) -> int:
            return int(text(name)) if text(name).isdigit() and int(text(name)) > 0 else default

        return cls(
            features=tuple(value for value in params.getlist("feature") if value),
            aggregate=choice("aggregate", AGGREGATES, "mean"),
            scale=choice("scale", SCALES, "log"),
            colour=choice("colour", COLOURS, "activity"),
            pcx=number("pcx", 1),
            pcy=number("pcy", 2),
        )

    def pairs(self, available: list[str] | None = None) -> list[tuple[str, str]]:
        found = []
        if self.features and (available is None or set(self.features) != set(available)):
            found += [("feature", name) for name in self.features]
        for name, default in (("aggregate", "mean"), ("scale", "log"), ("colour", "activity")):
            if getattr(self, name) != default:
                found.append((name, getattr(self, name)))
        if self.pcx != 1:
            found.append(("pcx", str(self.pcx)))
        if self.pcy != 2:
            found.append(("pcy", str(self.pcy)))
        return found


def query_string(filters: Filters, options: Options, available: list[str] | None = None) -> str:
    """The filters and the options as one query string (what differs from the defaults), for the address bar."""
    pairs = [tuple(part.split("=", 1)) for part in filters.query_string().split("&") if part]
    return urlencode([(k, v) for k, v in pairs] + options.pairs(available), safe="%")


@dataclass
class LegendItem:
    item_id: int  # the substrate or synthetase
    label: str
    color: str
    count: int  # pairs on the plot


@dataclass
class ComponentRow:
    number: int
    explained: float  # share of the variance, 0 to 1
    cumulative: float
    rho: float | None
    p: float | None


@dataclass
class FeatureRow:
    name: str
    label: str
    group: str
    rho: float | None
    p: float | None
    loading_x: float
    loading_y: float


@dataclass
class AnalysisView:
    filters: Filters
    options: Options
    dataset: Dataset
    problem: str | None = None  # why there is nothing to show
    pca: Pca | None = None
    figures: dict[str, str] = field(default_factory=dict)
    components: list[ComponentRow] = field(default_factory=list)
    features: list[FeatureRow] = field(default_factory=list)
    organisms: list[tuple[str | None, int]] = field(default_factory=list)  # the organisms on the plot, with their number of pairs
    substrates: list[LegendItem] = field(default_factory=list)  # the substrates on the plot (the legend of the substrate colours)
    substrate_colors: dict[int, str] = field(default_factory=dict)  # substrate id -> colour, stable: by the rank among all substrates of the screen
    synthetases: list[LegendItem] = field(default_factory=list)  # the synthetases on the plot (there are hundreds: the template writes the legend only for few)
    synthetase_colors: dict[int, str] = field(default_factory=dict)  # synthetase id -> colour, stable: by the rank among all synthetases of the screen
    max_legend: int = field(default_factory=lambda: get("analysis.max_legend"))  # a legend of the synthetases is written only when this many or fewer are on the plot
    notes: list[str] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)
    components_for_80: int | None = None
    pcx: int = 1
    pcy: int = 2
    n_components: int = 0


def activity_values(dataset: Dataset, scale: str) -> np.ndarray:
    """The activities on the chosen scale (log10 with a floor, or as they are)."""
    activity = dataset.activity
    return np.log10(np.maximum(activity, get("analysis.activity_floor"))) if scale == "log" else activity  # the floor: the lowest activity a log scale tells apart


def build_view(session: Session, filters: Filters, options: Options) -> AnalysisView:
    selection = load_selection(session, replace(filters, measured="yes"), with_metrics=True)  # only the measured pairs: a few hundred jobs, so their metrics are cheap to read
    dataset = build_dataset(session, selection, chosen=set(options.features) or None, aggregate=options.aggregate)
    view = AnalysisView(filters, options, dataset)
    # a substrate keeps its colour whatever the filters (the rank among every substrate of the screen, not among those on the plot)
    substrate_ids = sorted({job.substrate_id for job in selection.all_jobs} | {row.substrate_id for row in dataset.rows})
    view.substrate_colors = {sid: figures.category_color(i) for i, sid in enumerate(substrate_ids)}
    synthetase_ids = sorted({job.synthetase_id for job in selection.all_jobs} | {row.synthetase_id for row in dataset.rows})
    view.synthetase_colors = {sid: figures.distinct_color(i) for i, sid in enumerate(synthetase_ids)}
    if dataset.n_measured == 0:
        view.problem = "No measured pair with a Boltz job matches these filters."
        return view
    if dataset.n_with_predictions == 0:
        view.problem = f"{dataset.n_measured} measured pair(s) match, but none has a finished prediction yet."
        return view
    if len(dataset.features) < 2 or len(dataset.rows) < get("analysis.min_pairs"):
        view.problem = (
            f"{len(dataset.rows)} pair(s) with {len(dataset.features)} usable feature(s) are left: a PCA needs at least "
            f"{get('analysis.min_pairs')} pairs and 2 features. Loosen the filters or choose more features."
        )
        return view

    y = activity_values(dataset, options.scale)
    view.pca = pca = fit_pca(dataset.X)
    view.n_components = pca.k
    view.pcx, view.pcy = min(options.pcx, pca.k), min(options.pcy, pca.k) if pca.k > 1 else 1
    _tables(view, y)
    _figures(view, y)
    _notes(view)
    return view


def _tables(view: AnalysisView, y: np.ndarray) -> None:
    pca, dataset = view.pca, view.dataset
    correlations = correlate_columns(pca.scores, y)
    cumulative = np.cumsum(pca.explained)
    view.components = [
        ComponentRow(i + 1, float(pca.explained[i]), float(cumulative[i]), correlations[i].rho, correlations[i].p) for i in range(pca.k)
    ]
    view.components_for_80 = int(np.searchsorted(cumulative, 0.8) + 1)
    feature_correlations = correlate_columns(dataset.X, y)
    x, yy = view.pcx - 1, view.pcy - 1
    view.features = sorted(
        (
            FeatureRow(name, feature_label(name), feature_group(name), c.rho, c.p, float(pca.loadings[j, x]), float(pca.loadings[j, yy]))
            for j, (name, c) in enumerate(zip(dataset.features, feature_correlations))
        ),
        key=lambda row: -abs(row.rho or 0),
    )
    counts: dict[str | None, int] = {}
    for row in dataset.rows:
        counts[row.organism] = counts.get(row.organism, 0) + 1
    view.organisms = sorted(counts.items(), key=lambda item: (-item[1], item[0] or ""))
    view.substrates = sorted(
        (LegendItem(substrate_id, label, view.substrate_colors[substrate_id], n)
         for (substrate_id, label), n in Counter((row.substrate_id, row.substrate_label) for row in dataset.rows).items()),
        key=lambda item: (-item.count, item.label),
    )
    view.synthetases = sorted(
        (LegendItem(synthetase_id, name, view.synthetase_colors[synthetase_id], n)
         for (synthetase_id, name), n in Counter((row.synthetase_id, row.synthetase_name) for row in dataset.rows).items()),
        key=lambda item: (-item.count, item.label),
    )


def _scale_ticks(y: np.ndarray, scale: str, low: float, high: float) -> list[tuple[float, str]]:
    if scale == "log":
        ticks = [(float(v), format_number(10.0 ** v)) for v in range(math.ceil(low), math.floor(high) + 1)]
        return ticks or [(low, format_number(10.0 ** low)), (high, format_number(10.0 ** high))]
    return [(float(v), format_number(v)) for v in nice_ticks(low, high, 3)]


def _figures(view: AnalysisView, y: np.ndarray) -> None:
    pca, dataset, options = view.pca, view.dataset, view.options
    x_axis, y_axis = view.pcx - 1, view.pcy - 1
    low, high = (float(v) for v in np.percentile(y, [2, 98]))
    high = high if high > low else low + 1
    dots = []
    for i, row in enumerate(dataset.rows):
        if options.colour == "organism":
            fill = organism_color(row.organism)
        elif options.colour == "substrate":
            fill = view.substrate_colors[row.substrate_id]
        elif options.colour == "synthetase":
            fill = view.synthetase_colors[row.synthetase_id]
        else:
            fill = figures.point_color((y[i] - low) / (high - low))
        tip = f"{row.synthetase_name} + {row.substrate_label}: {row.activity:.3g} of WT"
        dots.append(figures.Dot(float(pca.scores[i, x_axis]), float(pca.scores[i, y_axis]), fill, tip, f"/synthetases/{row.synthetase_id}"))
    if options.colour == "activity":
        dots = [dots[i] for i in np.argsort(y)]  # the most active on top
    arrows = _arrows(view)
    scale = None
    if options.colour == "activity":
        label = ("activity (relative to WT, log)" if options.scale == "log" else "activity (relative to WT)")
        scale = (label, low, high, _scale_ticks(y, options.scale, low, high))
    pc_x, pc_y = pca.explained[x_axis] * 100, pca.explained[y_axis] * 100
    view.figures["scores"] = svg(figures.score_plot(
        dots, title=f"{len(dots):,} measured pairs on PC{view.pcx} and PC{view.pcy}", xlabel=f"PC{view.pcx} ({pc_x:.1f} %)",
        ylabel=f"PC{view.pcy} ({pc_y:.1f} %)", width=SCORE_WIDTH, height=SCORE_WIDTH * 0.8, arrows=arrows, scale=scale,
    ))
    view.figures["scree"] = svg(figures.scree(pca.explained, title="Variance of each component", width=SIDE_WIDTH, height=SCORE_WIDTH * 0.4))
    view.figures["loadings"] = _loading_figure(view)


def _loading_figure(view: AnalysisView) -> str:
    pca, dataset = view.pca, view.dataset
    shown = min(get("analysis.max_components_shown"), pca.k)
    figure = figures.loading_heatmap(
        [feature_label(name) for name in dataset.features], [f"PC{k + 1} {pca.explained[k] * 100:.0f}%" for k in range(shown)],
        [[float(pca.loadings[j, k]) for k in range(shown)] for j in range(len(dataset.features))],
        title="Loadings: what each component is made of", width=FULL_WIDTH,
    )
    return svg(figure)


def _arrows(view: AnalysisView, how_many: int = 6) -> list[figures.Arrow]:
    """The loadings with the largest length in the plotted plane, scaled to fill about three quarters of the plot."""
    pca, dataset = view.pca, view.dataset
    x_axis, y_axis = view.pcx - 1, view.pcy - 1
    lengths = np.hypot(pca.loadings[:, x_axis], pca.loadings[:, y_axis])
    top = np.argsort(-lengths)[:how_many]
    if not len(top) or lengths[top[0]] == 0:
        return []
    reach_x, reach_y = np.abs(pca.scores[:, x_axis]).max(), np.abs(pca.scores[:, y_axis]).max()
    factor = 0.75 * min(reach_x, reach_y) / lengths[top[0]]
    return [figures.Arrow(float(pca.loadings[j, x_axis] * factor), float(pca.loadings[j, y_axis] * factor), feature_label(dataset.features[j])) for j in top]


def _notes(view: AnalysisView) -> None:
    dataset = view.dataset
    view.notes.append(
        f"{dataset.n_measured:,} measured pair(s) match the filters; {dataset.n_with_predictions:,} of them have a prediction"
        + (f", {dataset.n_incomplete:,} of those lack a feature that is used (metrics not calculated yet?) and are left out" if dataset.n_incomplete else "")
        + f". The PCA uses {len(dataset.rows):,} pairs and {len(dataset.features)} features."
    )
    for name, reason in dataset.dropped.items():
        view.notes.append(f"{feature_label(name)} is not used: {reason}.")
    best = max((c for c in view.components if c.rho is not None), key=lambda c: abs(c.rho), default=None)
    if best is not None:
        loadings = view.pca.loadings[:, best.number - 1]
        top = np.argsort(-np.abs(loadings))[:3]
        view.findings.append(
            f"PC{best.number} is the component most related to the activity (Spearman {best.rho:+.2f}; it holds {best.explained * 100:.0f} % of the variance). "
            "Its largest loadings: " + ", ".join(f"{feature_label(dataset.features[j])} ({loadings[j]:+.2f})" for j in top) + "."
        )


# ---------------------------------------------------------------------------
# the data as a table
# ---------------------------------------------------------------------------


def dataset_csv(view: AnalysisView) -> str:
    """The analysed pairs as CSV: names, activity, the features, and the principal components."""
    dataset, pca = view.dataset, view.pca
    header = ["synthetase", "organism", "substrate", "activity_relative_to_wt", "n_measurements", "n_predictions", *dataset.features]
    header += [f"PC{k + 1}" for k in range(pca.k)] if pca is not None else []
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for i, row in enumerate(dataset.rows):
        values = [row.synthetase_name, row.organism or "", row.substrate_label, f"{row.activity:.6g}", row.n_measurements, row.n_predictions]
        values += [f"{v:.6g}" for v in dataset.X[i]]
        values += [f"{v:.6g}" for v in pca.scores[i]] if pca is not None else []
        writer.writerow(values)
    return buffer.getvalue()
