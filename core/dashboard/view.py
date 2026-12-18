"""Everything the dashboard template shows, built from a Selection: numbers, tables and the graphs as inline SVG."""

from __future__ import annotations

from dataclasses import dataclass, field

from core.boltz.metric_groups import is_plip_metric, plip_label, structure_metric_order
from core.dashboard import analysis, charts
from core.dashboard.data import Selection
from core.dashboard.filters import SCORE_CHOICES, Filters
from core.dashboard.grouping import Grouping, make_grouping

SCORE_COLUMNS = ("confidence_score", "iptm", "ligand_iptm", "complex_plddt", "complex_pde", "complex_ipde")
SCORE_UNITS = {  # what the Boltz scores are measured in (the score columns are not metrics of the registry)
    "confidence_score": "0-1", "iptm": "0-1", "ligand_iptm": "0-1", "complex_plddt": "pLDDT, 0-100", "complex_pde": "Å", "complex_ipde": "Å",
}
UNIT_SYMBOLS = {"A": "Å", "A^2": "Å²", "A^3": "Å³"}


@dataclass
class DashboardView:
    selection: Selection
    filters: Filters
    kpis: analysis.Kpis
    score_label: str
    grouping: Grouping | None = None  # what the diagrams are coloured by (None: one colour)
    colour_legend: list[dict] = field(default_factory=list)  # the groups of the selection with their colours, for the page
    figures: dict[str, str] = field(default_factory=dict)  # name -> inline SVG
    score_figures: list[str] = field(default_factory=list)  # the histograms of the scores
    least_consistent: list[analysis.JobStat] = field(default_factory=list)
    synthetase_ranking: list[analysis.RankRow] = field(default_factory=list)
    substrate_ranking: list[analysis.RankRow] = field(default_factory=list)
    correlation_note: str = ""

    def group_of_prediction(self):
        """A function that gives a prediction the index of its group (None without a colouring)."""
        if self.grouping is None:
            return None
        jobs = {job.id: job for job in self.selection.jobs}
        grouping = self.grouping
        return lambda prediction: grouping.index_of(jobs[prediction.job_id])

    def job_colours(self) -> dict[int, str]:
        """The colour of every selected job (empty without a colouring)."""
        if self.grouping is None:
            return {}
        return {job.id: self.grouping.colors[self.grouping.index_of(job)] for job in self.selection.jobs}


def build_view(selection: Selection, filters: Filters) -> DashboardView:
    jobs, predictions = selection.jobs, selection.predictions
    grouping = make_grouping(filters.colour_by, selection.all_jobs)
    view = DashboardView(
        selection=selection,
        filters=filters,
        kpis=analysis.kpis(jobs, predictions),
        score_label=SCORE_CHOICES[filters.score],
        grouping=grouping,
        colour_legend=grouping.legend(jobs) if grouping else [],
    )
    _add_scores(view)
    _add_pairs(view)
    return view


def build_metric_figures(selection: Selection, filters: Filters) -> tuple[list[str], list[str]]:
    """The histograms of the structure metrics and of the PLIP interactions (the selection's predictions need their metrics: ``add_metrics``)."""
    view = DashboardView(selection, filters, analysis.kpis(selection.jobs, selection.predictions), SCORE_CHOICES[filters.score], grouping=make_grouping(filters.colour_by, selection.all_jobs))
    group_of = view.group_of_prediction()
    metric_figures, plip_figures = [], []
    for name in sorted(analysis.metric_names(selection.predictions), key=structure_metric_order):
        figures = plip_figures if is_plip_metric(name) else metric_figures
        figures.append(charts.svg(_metric_figure(name, selection.predictions, group_of, view.grouping, selection.units.get(name))))
    return metric_figures, plip_figures


# ---------------------------------------------------------------------------
# sections
# ---------------------------------------------------------------------------


def _stack_args(view: DashboardView) -> dict:
    """The arguments that make a histogram or column chart stacked by the colouring (none without one)."""
    grouping = view.grouping
    return {} if grouping is None else {"group_colors": grouping.colors, "group_labels": grouping.keys}


def _histogram(values: list[float], groups: list[int] | None, view: DashboardView, **kwargs):
    return charts.histogram(values, groups=groups if view.grouping else None, **_stack_args(view), **kwargs)


def _values_and_groups(predictions: list, name: str, group_of) -> tuple[list[float], list[int] | None]:
    found = [(p, analysis.value_of(p, name)) for p in predictions]
    found = [(p, v) for p, v in found if v is not None]
    return [v for _, v in found], ([group_of(p) for p, _ in found] if group_of else None)


def _add_scores(view: DashboardView) -> None:
    predictions = view.selection.predictions
    group_of = view.group_of_prediction()
    for name in SCORE_COLUMNS:
        values, groups = _values_and_groups(predictions, name, group_of)
        view.score_figures.append(charts.svg(_histogram(values, groups, view, title=_title(name), xlabel=_with_unit(name, SCORE_UNITS.get(name)))))


def _metric_figure(name: str, predictions: list, group_of, grouping: Grouping | None, unit: str | None = None):
    values, groups = _values_and_groups(predictions, name, group_of)
    colours = {"group_colors": grouping.colors, "group_labels": grouping.keys} if grouping else {}
    if values and set(values) <= {0.0, 1.0}:  # a yes / no metric: two bars
        stacks = None
        if grouping:
            stacks = [[0] * len(grouping.keys), [0] * len(grouping.keys)]
            for value, g in zip(values, groups):
                stacks[int(value)][g] += 1
        return charts.columns(
            ["no", "yes"], [values.count(0.0), values.count(1.0)], title=_title(name), ylabel="predictions", colors=[charts.WARN, charts.BAR],
            **({"stacks": stacks, "stack_colors": grouping.colors, "stack_labels": grouping.keys} if grouping else {}),
        )
    return charts.histogram(values, title=_title(name), xlabel=_with_unit(name, unit), groups=groups if grouping else None, **colours)


def _with_unit(name: str, unit: str | None) -> str:
    """The axis label "name (unit)"; the units are written the way the metric registry stores them (A, A^2), shown with their symbols."""
    if not unit:
        return name
    return f"{name} ({UNIT_SYMBOLS.get(unit, unit)})"


def _add_pairs(view: DashboardView) -> None:
    selection, score = view.selection, view.filters.score
    stats = analysis.job_stats(selection.jobs, selection.predictions, score)
    view.figures["top_jobs"] = charts.svg(_top_jobs_figure(stats, view.score_label, SCORE_UNITS.get(score), view.job_colours()))
    view.least_consistent = analysis.least_consistent(stats)
    pairs = analysis.pair_means(selection.jobs, selection.predictions, score)
    view.synthetase_ranking = analysis.rankings(pairs, "synthetase")
    view.substrate_ranking = analysis.rankings(pairs, "substrate")
    _add_correlation(view, pairs)


def _top_jobs_figure(stats: list[analysis.JobStat], score_label: str, score_unit: str | None = None, colours: dict[int, str] | None = None):
    rows = [(s.label, s.values, f"/synthetases/{s.synthetase_id}", (colours or {}).get(s.job_id)) for s in analysis.top_jobs(stats)]
    return charts.dot_rows(rows, title=f"Top pairs by mean {score_label}: one dot per seed", xlabel=_with_unit(score_label, score_unit), width=charts.FULL_WIDTH)


def _add_correlation(view: DashboardView, pairs: list[analysis.PairMean]) -> None:
    measured = analysis.measured_pairs(pairs)
    xs, ys = [p.measured for p in measured], [p.mean for p in measured]
    log = view.filters.xscale == "log"
    shown = [p for p in measured if p.measured > 0] if log else measured  # a log axis has no place for an activity of 0 or less
    if log:
        x_range = charts.log_range([p.measured for p in shown]) if shown else (0.1, 10)
    else:
        x_range = (0, max([p.measured for p in shown], default=0.05) * 1.05)
    colours = view.job_colours()
    view.figures["scatter"] = charts.svg(charts.scatter(
        [(p.measured, p.mean, f"{p.synthetase_name} + {p.substrate_label}: activity {p.measured:.3g}, {view.score_label} {p.mean:.3g}", colours.get(p.job_id))
         for p in shown],
        title=f"Predicted ({view.score_label}) against measured activity",
        xlabel="best measured activity (relative to WT" + (", log scale)" if log else ")"),
        ylabel=_with_unit(f"mean {view.score_label}", SCORE_UNITS.get(view.filters.score)), x_range=x_range, y_range=charts.padded_range([p.mean for p in shown]) if shown else (0, 1),
        width=charts.FULL_WIDTH, height=charts.FULL_WIDTH * 0.4, x_log=log,
    ))
    rho = analysis.spearman(xs, ys)
    view.correlation_note = (
        f"Spearman rank correlation {rho:+.2f} over {len(measured)} measured pairs." if rho is not None
        else f"{len(measured)} measured pair(s): too few for a correlation."
    )
    if len(shown) < len(measured):
        view.correlation_note += f" {len(measured) - len(shown)} pair(s) with an activity of 0 or less are not on the log axis (they count in the correlation); switch to linear to see them."


def _title(name: str) -> str:
    return plip_label(name)
