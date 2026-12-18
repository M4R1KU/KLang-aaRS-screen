"""What the plate page draws: one cell per position of the 96-well grid, coloured by the organism of the synthetase in it,
and the legend that says what each colour means. Plain data; the template draws it."""

from __future__ import annotations

from dataclasses import dataclass, field

from core.models import PlateWell
from core.organisms import organism_color, organism_text_color

ROWS = "ABCDEFGH"
COLUMNS = range(1, 13)

# the look of a well that has no synthetase (or no colour of its own), by role; "missing" = the position is not in the layout
KINDS: dict[str, tuple[str, str]] = {
    "wt_control": ("WT", "sfGFP wild-type control"),
    "path_control": ("path", "path-length control"),
    "blank": ("blank", "blank"),
    "other": ("other", "other"),
    "unmeasured": ("", "not measured"),
    "missing": ("", "not part of the layout (click to add)"),
}
CONSTRUCT = "construct"


@dataclass
class WellCell:
    well: str  # "B3"
    kind: str  # CONSTRUCT or a key of KINDS
    role: str | None  # the app's role of the well; None = not in the layout
    label: str  # what the circle says besides the well name
    organism: str | None = None
    color: str | None = None  # fill (a synthetase well), else the kind's CSS class decides
    text_color: str | None = None
    faded: bool = False  # a synthetase well that is not measured
    title: str = ""


@dataclass
class LegendEntry:
    label: str
    count: int
    kind: str  # CONSTRUCT (the organism's colour) or a key of KINDS
    organism: str | None = None


@dataclass
class PlateView:
    rows: list[list[WellCell]] = field(default_factory=list)
    organisms: list[LegendEntry] = field(default_factory=list)
    kinds: list[LegendEntry] = field(default_factory=list)
    faded: int = 0  # synthetase wells that are not measured (drawn paler)


def _cell(well: str, row: PlateWell | None) -> WellCell:
    if row is None:
        return WellCell(well, "missing", None, KINDS["missing"][0], title=f"{well}: {KINDS['missing'][1]}")
    synthetase = row.synthetase
    if synthetase is not None:
        organism = synthetase.organism
        return WellCell(
            well,
            CONSTRUCT,
            row.role,
            synthetase.name,
            organism=organism,
            color=organism_color(organism),
            text_color=organism_text_color(organism),
            faded=row.role == "unmeasured",
            title=f"{well}: {synthetase.name} ({organism or 'organism unknown'})",
        )
    kind = row.role if row.role in KINDS else "other"
    label, meaning = KINDS[kind]
    title = f"{well}: {meaning}"
    if row.control_label:
        title += f" ({row.control_label})"
    if row.role in ("path_control", "wt_control") and row.control_rows:
        title += f", used for rows {row.control_rows} only"
    return WellCell(well, kind, row.role, label, title=title)


def build_plate_view(wells: list[PlateWell]) -> PlateView:
    """The grid (`rows` of 12 cells) and the legend: the organisms on the plate by number of wells, then the other kinds of wells."""
    by_name = {w.well: w for w in wells}
    view = PlateView(rows=[[_cell(f"{r}{c}", by_name.get(f"{r}{c}")) for c in COLUMNS] for r in ROWS])
    organism_counts: dict[str | None, int] = {}
    kind_counts: dict[str, int] = {}
    for cell in (c for row in view.rows for c in row):
        view.faded += cell.faded
        if cell.kind == CONSTRUCT:
            organism_counts[cell.organism] = organism_counts.get(cell.organism, 0) + 1
        else:
            kind_counts[cell.kind] = kind_counts.get(cell.kind, 0) + 1
    view.organisms = [
        LegendEntry(organism or "organism unknown", count, CONSTRUCT, organism)
        for organism, count in sorted(organism_counts.items(), key=lambda item: (-item[1], item[0] or ""))
    ]
    view.kinds = [LegendEntry(KINDS[kind][1], kind_counts[kind], kind) for kind in KINDS if kind in kind_counts]
    return view
