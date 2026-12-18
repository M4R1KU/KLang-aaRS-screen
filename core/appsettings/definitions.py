"""Every setting of the settings page: its group, label, kind, default and limits, and where it is kept.

``store`` says where a setting lives:

    "db"  the ``app_setting`` table of the database: settings that scripts need too (the defaults of the job creator, the importer ...) and
          that are the same for everybody who uses the database;
    "ui"  the user's ``config.json``: settings that only concern what the user interface shows on this computer.

Code reads a setting with ``core.appsettings.get("group.name")``; nothing else knows where it is kept. To add a setting, add it here, read it where the constant was.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from core.organism_defaults import SPARE_COLORS, UNKNOWN_COLOR

# int, float, text and choice are what they say; color is one "#RRGGBB" colour; colors a list of them (written separated by commas); colormap the colour of each organism by name:
# its stored value holds only the organisms whose colour differs from the built-in one (core.organisms.base_color)
KINDS = ("int", "float", "text", "choice", "color", "colors", "colormap")


@dataclass(frozen=True)
class Definition:
    key: str  # "<topic>.<name>"
    group: str  # the heading of the settings page (GROUPS)
    label: str
    help: str
    kind: str  # one of KINDS
    default: Any
    store: str  # "db" or "ui"
    unit: str = ""
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] | Callable[[], tuple[str, ...]] = ()  # for kind "choice"
    allow_empty: bool = False  # a text setting that may be empty (the value is then "")

    def choice_list(self) -> tuple[str, ...]:
        return tuple(self.choices() if callable(self.choices) else self.choices)


def _plate_readers() -> tuple[str, ...]:
    from core.plate_reader import PLATE_READERS

    return tuple(PLATE_READERS)


def _media() -> tuple[str, ...]:
    from core.run_ingest.media import MEDIA

    return tuple(MEDIA)


def _incubation_times() -> tuple[str, ...]:
    from core.run_ingest.incubation import INCUBATION_TIMES

    return tuple(INCUBATION_TIMES)


def _missing_msa() -> tuple[str, ...]:
    from core.cluster.settings import MISSING_MSA_POLICIES

    return tuple(MISSING_MSA_POLICIES)


def _scores() -> tuple[str, ...]:
    from core.dashboard.filters import SCORE_CHOICES

    return tuple(SCORE_CHOICES)


# the order of the headings on the settings page
GROUPS: dict[str, str] = {
    "Plate-reader runs": "Checks and defaults for the plate-reader runs the importer and the upload form store, and what the upload form starts with.",
    "Boltz jobs (Euler)": "What the job creator does when an option is left out: the defaults of the admin task and of scripts/create_euler_jobs.py.",
    "Dashboard": "How the graphs of the home page start out.",
    "Analysis page": "The limits of the PCA and the cross-validation on the analysis page.",
    "Organisms and scaffolds": "The colours of the origin organisms of the parent scaffolds (plate page, synthetase pages, analysis figures) and how the mutation maps are drawn.",
    "Imports and background work": "How much the import reports list, how many worker processes the metric calculation uses and how much of a task log the admin page shows.",
    "General": "The folder browser of the setup and settings pages.",
}

DEFINITIONS: tuple[Definition, ...] = (
    # -- plate-reader runs ----------------------------------------------------------------------------------------------------------------------------
    Definition("runs.path_length_min_cm", "Plate-reader runs", "Shortest path length accepted", "A run whose path length (from the water control wells) is shorter is refused, "
               "unless the upload says the path is unusual: 0.02 cm means the control wells had no water signal.", "float", 0.25, "db", unit="cm", minimum=0.01, maximum=5),
    Definition("runs.path_length_max_cm", "Plate-reader runs", "Longest path length accepted", "A run whose path length is longer is refused in the same way.",
               "float", 1.0, "db", unit="cm", minimum=0.01, maximum=5),
    Definition("runs.default_ncaa_concentration_mm", "Plate-reader runs", "ncAA concentration when the folder name has none",
               "The importer stores this concentration for a run folder whose name does not say one (2 mM is the baseline).", "float", 2.0, "db", unit="mM", minimum=0, maximum=1000),
    Definition("upload.plate_reader", "Plate-reader runs", "Upload form: plate reader", "The plate reader the upload form starts with.", "choice", "Spark", "ui",
               choices=_plate_readers),
    Definition("upload.media", "Plate-reader runs", "Upload form: medium", "The growth medium the upload form starts with.", "choice", "14 aa AI", "ui", choices=_media),
    Definition("upload.incubation_time", "Plate-reader runs", "Upload form: incubation time", "The incubation time the upload form starts with.", "choice", "16-32 h", "ui",
               choices=_incubation_times),
    Definition("upload.ncaa_concentration_mm", "Plate-reader runs", "Upload form: ncAA concentration", "The ncAA concentration the upload form starts with.", "float", 2.0, "ui",
               unit="mM", minimum=0, maximum=1000),
    # -- Boltz jobs -----------------------------------------------------------------------------------------------------------------------------------
    Definition("boltz.default_campaign", "Boltz jobs (Euler)", "Campaign", "The campaign of the jobs when none is given (also for importing results and for the pair selectors that look at a campaign).",
               "text", "euler", "db"),
    Definition("boltz.predictions_per_pair", "Boltz jobs (Euler)", "Predictions per pair", "Independent Boltz predictions (random seeds) per synthetase / substrate pair.",
               "int", 5, "db", minimum=1, maximum=100),
    Definition("boltz.sampling_steps", "Boltz jobs (Euler)", "Sampling steps", "Boltz sampling steps (Boltz's own default is 200).", "int", 250, "db", minimum=1, maximum=10000),
    Definition("boltz.missing_msa", "Boltz jobs (Euler)", "Synthetase without a cached MSA", "require: the job needs the MSA file (copy it to the cluster); skip: leave the pair out; "
               "server: the job asks the public MSA server; single: run with the sequence alone.", "choice", "require", "db", choices=_missing_msa),
    Definition("boltz.msa_server_url", "Boltz jobs (Euler)", "MSA server", "The MSA server scripts/cache_msas.py contacts.", "text", "https://api.colabfold.com", "db"),
    # -- dashboard ------------------------------------------------------------------------------------------------------------------------------------
    Definition("dashboard.default_score", "Dashboard", "Score the graphs start with", "The Boltz score shown when no other is chosen.", "choice", "ligand_iptm", "ui", choices=_scores),
    # -- analysis page --------------------------------------------------------------------------------------------------------------------------------
    Definition("analysis.min_coverage", "Analysis page", "Minimum coverage of a feature", "A feature that fewer than this fraction of the pairs have is left out of the PCA (and the page says so).",
               "float", 0.5, "ui", minimum=0, maximum=1),
    Definition("analysis.activity_floor", "Analysis page", "Lowest activity on a log scale", "Activities relative to the wild type below this are plotted at this value.",
               "float", 0.001, "ui", minimum=1e-9, maximum=1),
    Definition("analysis.min_pairs", "Analysis page", "Fewest pairs for a PCA", "With fewer measured pairs the page does not calculate a PCA.", "int", 12, "ui", minimum=3, maximum=10000),
    Definition("analysis.max_components_choice", "Analysis page", "Components to choose from", "How many principal components can be chosen for the axes of the score plot.", "int", 10, "ui",
               minimum=1, maximum=50),
    Definition("analysis.max_components_shown", "Analysis page", "Components in the loadings table", "How many principal components the loadings table lists.", "int", 8, "ui", minimum=1, maximum=50),
    Definition("analysis.max_legend", "Analysis page", "Largest legend of synthetases", "A legend of the synthetases is written only when this many or fewer are on the plot.", "int", 30, "ui",
               minimum=1, maximum=1000),
    # -- organisms and scaffolds ----------------------------------------------------------------------------------------------------------------------
    Definition("organisms.colors", "Organisms and scaffolds", "Colour of each organism", "The colour that stands for an origin organism on the plate page, the synthetase pages and the analysis figures. "
               "Organisms of the parent scaffolds and tRNAs in the database are listed; one that is not changed keeps its built-in colour, or a spare colour.", "colormap", {}, "ui"),
    Definition("organisms.spare_colors", "Organisms and scaffolds", "Spare colours", "The colours an organism without a colour of its own gets, one by its name (so it is always the same one): "
               "#RRGGBB colours separated by commas.", "colors", list(SPARE_COLORS), "ui"),
    Definition("organisms.unknown_color", "Organisms and scaffolds", "Colour when the organism is not recorded", "The colour of a synthetase without a recorded organism.", "color", UNKNOWN_COLOR, "ui"),
    Definition("mutations.tick_step", "Organisms and scaffolds", "Mutation map axis: tick spacing", "Residues between two ticks under the strip over a scaffold's sequence (sequences up to the length below).",
               "int", 50, "ui", unit="residues", minimum=1, maximum=1000),
    Definition("mutations.tick_step_long", "Organisms and scaffolds", "Mutation map axis: tick spacing, long sequences", "The same for longer sequences.", "int", 100, "ui",
               unit="residues", minimum=1, maximum=1000),
    Definition("mutations.long_from", "Organisms and scaffolds", "Mutation map axis: long sequences from", "Sequences longer than this have the wider tick spacing.", "int", 600, "ui",
               unit="residues", minimum=1, maximum=100000),
    # -- imports and background work ------------------------------------------------------------------------------------------------------------------
    Definition("importer.attention_listed", "Imports and background work", "Items listed that need attention", "The Boltz import lists this many items of a kind that needs attention.",
               "int", 25, "db", minimum=1, maximum=10000),
    Definition("importer.waiting_listed", "Imports and background work", "Items listed that only wait", "The Boltz import lists this many examples of a kind that is only waiting.",
               "int", 5, "db", minimum=1, maximum=10000),
    Definition("metrics.max_workers", "Imports and background work", "Most worker processes by default", "The metric calculation uses all cores but one, but at most this many, when "
               "--workers is not given.", "int", 8, "db", minimum=1, maximum=256),
    Definition("admin.log_view_chars", "Imports and background work", "Task log shown", "The admin page shows the last this many characters of a task's log.", "int", 30000, "ui",
               minimum=1000, maximum=10_000_000),
    # -- general --------------------------------------------------------------------------------------------------------------------------------------
    Definition("browser.max_folders", "General", "Folders listed by the folder browser", "The folder browser of the setup and settings pages lists at most this many folders of a folder.",
               "int", 2000, "ui", minimum=10, maximum=100000),
)

BY_KEY: dict[str, Definition] = {d.key: d for d in DEFINITIONS}
assert len(BY_KEY) == len(DEFINITIONS), "a setting key is defined twice"
assert all(d.group in GROUPS and d.store in ("db", "ui") and d.kind in KINDS for d in DEFINITIONS)
