"""The administration tasks that can be started from the admin page.

A task is a script in ``scripts/`` run as ``python <script> [args]``. To offer
another script on the admin page, add an ``AdminTask`` to ``TASKS``.
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass

from core.admin.errors import AdminError
from core.appsettings import get
from core.cluster.pair_filter import PRESETS, PairFilter
from core.cluster.selection import DEFAULT_SELECTOR
from core.cluster.settings import MISSING_MSA_POLICIES
from core.esmc_embeddings import MODEL_REPO, MODELS
from core.models import OLIGOMERIC_STATES
from core.prediction.errors import BoltzError
from core.paths import PROJECT_ROOT
from core.prediction.spec import NO_SUBSTRATE, SUBSTRATE_FORMS


@dataclass(frozen=True)
class AdminParam:
    """An option of a task's script that can be set on the admin page.

    The value goes to the script as ``<flag>=<value>``; an empty value leaves the option out.
    """

    name: str  # form field name
    label: str
    flag: str  # e.g. "--predictions"
    kind: str = "text"  # "text", "int", "choice" or "pair_filter" (a composable pair filter, kept as JSON: the filter builder of the page)
    default: str = ""  # what the form starts with
    choices: tuple[str, ...] = ()  # for "choice"; "" stands for "leave the option out"
    minimum: int | None = None  # for "int"
    help: str = ""
    empty_label: str = "(script default)"  # how the "" choice is shown
    advanced: bool = False  # rarely changed: kept in a collapsed "Advanced options" block
    setting: str = ""  # a setting (core.appsettings) the form starts with instead of `default`

    @property
    def start(self) -> str:
        """What the form starts with: the value of the setting, else the default."""
        return str(get(self.setting)) if self.setting else self.default


@dataclass(frozen=True)
class AdminTask:
    id: str
    title: str
    description: str
    script: str  # path relative to the project root
    args: tuple[str, ...] = ()
    confirm: str | None = None  # shown in a confirmation dialog before starting
    dry_run_args: tuple[str, ...] | None = None  # extra args of the dry run; None = no dry run offered
    params: tuple[AdminParam, ...] = ()  # options the page lets you set
    group: str = "Other"  # heading of the task list on the admin page
    needs_gpu: bool = False  # marked "needs a GPU" on the page, which also says whether this computer has one
    gpu_hint: str = ""  # what the task needs of the GPU (shown with the mark)
    requires: tuple[str, ...] = ()  # Python packages (import names) the script needs that are optional extras: the installed app does not have them

    @property
    def has_dry_run(self) -> bool:
        return self.dry_run_args is not None

    @property
    def missing_packages(self) -> list[str]:
        """The optional packages the task needs that this installation does not have."""
        return [name for name in self.requires if importlib.util.find_spec(name) is None]

    @property
    def available(self) -> bool:
        return (PROJECT_ROOT / self.script).is_file() and not self.missing_packages

    @property
    def unavailable_reason(self) -> str:
        if not (PROJECT_ROOT / self.script).is_file():
            return "the script is not available yet"
        if self.missing_packages:
            return "this installation lacks " + ", ".join(self.missing_packages) + " (optional packages; the developer install has them: uv sync)"
        return ""

    def build_args(self, values: dict[str, str]) -> tuple[list[str], dict[str, str]]:
        """Command line arguments for the submitted values, and the cleaned values (for the job record).

        Raises AdminError for an invalid value. Values are passed as ``--flag=value`` in one piece, so a
        value can never turn into another option.
        """
        args: list[str] = []
        clean: dict[str, str] = {}
        for param in self.params:
            raw = str(values.get(param.name) or "").strip()
            if raw and any(c in raw for c in (chr(10), chr(13), chr(0))):
                raise AdminError(f"{param.label}: invalid characters")
            if raw and param.kind == "int":
                try:
                    number = int(raw)
                except ValueError:
                    raise AdminError(f"{param.label}: '{raw}' is not a whole number") from None
                if param.minimum is not None and number < param.minimum:
                    raise AdminError(f"{param.label}: must be at least {param.minimum}")
                raw = str(number)
            elif raw and param.kind == "pair_filter":
                try:
                    raw = PairFilter.from_json(raw).to_json()
                except BoltzError as exc:
                    raise AdminError(f"{param.label}: {exc}") from None
            elif raw and param.kind == "choice" and raw not in param.choices:
                raise AdminError(f"{param.label}: '{raw}' is not one of {', '.join(c for c in param.choices if c)}")
            clean[param.name] = raw
            if raw:
                args.append(f"{param.flag}={raw}")
        return args, clean


TASKS: tuple[AdminTask, ...] = (
    AdminTask(
        id="structure-images",
        group="Substrate data",
        title="Generate substrate structure images",
        description=(
            "Renders a 2D structure (SVG) from the SMILES of every substrate and sets its image path. "
            "Run this after importing or editing substrates."
        ),
        script="scripts/generate_structure_images.py",
    ),
    AdminTask(
        id="import-platereader-runs",
        group="Import",
        title="Import plate-reader runs",
        description=(
            "Imports the runs from the folders in inputs/platereader_outputs/. Operator, plate, mirrored "
            "flag, ncAA and date are read from each folder name. Runs that are already in the database are "
            "skipped. A run whose path length is unusual (the path-control wells held no water) fails with the reason. "
            "The dry run lists what would be imported and stores nothing."
        ),
        script="scripts/import_platereader_runs.py",
        confirm="Import the new runs from inputs/platereader_outputs/ into the database?",
        dry_run_args=("--dry-run",),
    ),
    AdminTask(
        id="msa-cache",
        group="Boltz",
        title="Cache MSAs for synthetases",
        description=(
            "Computes a multiple sequence alignment for every unique synthetase sequence and stores it, so "
            "Boltz runs reuse it instead of querying the public MSA server each time. Takes about 1-2 "
            "minutes per sequence; sequences that are already cached are skipped, so it can be "
            "stopped and started again."
        ),
        script="scripts/cache_msas.py",
        requires=("boltz",),
        confirm=(
            "This sends the protein sequences of the synthetases to the public ColabFold MSA server. Continue?"
        ),
    ),
    AdminTask(
        id="euler-jobs",
        group="Boltz",
        title="Create Boltz job configurations for Euler",
        description=(
            "Writes one folder per synthetase / substrate pair (a job) with the Boltz input and the exact "
            "conditions, including the random seeds of its independent predictions, into the output folder "
            "(copy it to $HOME/aaRS_screen on the cluster, see its README.txt). Job folders that already "
            "exist are never changed; only missing ones are created. The jobs are also registered in the database "
            "(existing folders too, so this can be run to register older jobs). Cached MSAs are used; a job whose MSA "
            "file is missing on the cluster is marked failed there. The dry run lists what would be created and writes nothing."
        ),
        script="scripts/create_euler_jobs.py",
        dry_run_args=("--dry-run",),
        params=(
            AdminParam(
                "select", "Pairs", "--select", "pair_filter", PairFilter.from_dict(PRESETS[DEFAULT_SELECTOR]).to_json(),
                help="build the filter from the synthetase, the substrate and the pair (lab, literature, Boltz jobs); the count shows how many pairs it selects, whether or not they have a job in "
                     "the campaign yet (job folders that exist are left as they are)",
            ),
            AdminParam("substrate_form", "Substrate form", "--substrate-form", "choice", "free", tuple(form for form in SUBSTRATE_FORMS if form != NO_SUBSTRATE),
                       help="free: ncAA + ATP; amp: the ncAA-AMP instead (jobs without a substrate: the filter's 'without any substrate'; their form is 'none')"),
            AdminParam("campaign", "Campaign (database)", "--campaign", "text", "",
                       help="the jobs are registered in this campaign of the database (campaign, MSA, job and chain rows with the "
                            "planned seeds); the result import adds the predictions to them. A new name starts a new campaign; empty = the default campaign (setting boltz.default_campaign). "
                            "The filters 'outdated job' and 'predictions missing' look for the jobs in this campaign"),
            AdminParam("predictions", "Predictions per pair", "--predictions", "int", minimum=1, setting="boltz.predictions_per_pair", advanced=True,
                       help="independent Boltz predictions, one random seed each (starts with the setting of that name; not for 'predictions missing': those jobs keep their seeds)"),
            AdminParam("sampling_steps", "Sampling steps", "--sampling-steps", "int", minimum=1, setting="boltz.sampling_steps",
                       help="Boltz sampling steps (Boltz default: 200; starts with the setting of that name)", advanced=True),
            AdminParam("recycling_steps", "Recycling steps", "--recycling-steps", "int", "", minimum=1,
                       help="Boltz recycling steps (Boltz default: 3; empty leaves the flag out). Jobs with their own recycling steps are separate jobs "
                            "(name suffix __recN, seeds of their own) even for pairs that have a job already; they go to the same output folder and campaign as the others; "
                            "more steps make each prediction take longer", advanced=True),
            AdminParam("oligomer", "Oligomeric state", "--oligomer", "choice", "", ("", *OLIGOMERIC_STATES),
                       help="predict as this state; default: the synthetase's recorded one",
                       empty_label="(recorded for each synthetase)", advanced=True),
            AdminParam("missing_msa", "No cached MSA", "--missing-msa", "choice", choices=MISSING_MSA_POLICIES, setting="boltz.missing_msa", advanced=True,
                       help="require: the job needs the MSA file on the cluster (fails there if missing); skip: leave "
                            "the pair out; server: ask the public MSA server; single: no MSA"),
            AdminParam("limit", "Only the first N pairs", "--limit", "int", "", minimum=1,
                       help="to try things out; empty = all", advanced=True),
            AdminParam("out", "Output folder", "--out", "text", "",
                       help="empty = outputs/<campaign> in your user folder (the one with config.json), the campaign you name below. A relative path is relative to the outputs folder there; "
                            "the folder has to be inside your user folder or the data folder", advanced=True),
        ),
    ),
    AdminTask(
        id="ncaa-amp-smiles",
        group="Substrate data",
        title="Generate ncAA-AMP SMILES",
        description=(
            "Builds the SMILES of the ncAA-AMP (aminoacyl adenylate, alpha amine protonated) for every "
            "substrate that has a SMILES. Only empty values are filled; values already set are kept."
        ),
        script="scripts/generate_ncaa_amp_smiles.py",
    ),
    AdminTask(
        id="import-boltz-results",
        group="Boltz",
        title="Import Boltz predictions",
        description=(
            "Imports finished Boltz-2 predictions into the database (jobs, predictions, confidence scores, "
            "affinities) and copies their structures to data/boltz_structures/. The jobs themselves (campaign, seeds, "
            "conditions) are registered when the job configurations are created; this adds the predictions to them. Euler results are read from "
            "the Euler scratch folder as it is mapped on this computer (the folder that is $SCRATCH/aaRS_screen on "
            "the cluster; it is only read), together with the job configurations they were made from. Predictions that are already in the database are skipped, so "
            "this can be repeated while the screen is running. The dry run lists what would be imported and stores nothing. With "
            "\"structures-only\" nothing is written to the database: only the structure files that this computer is missing for the jobs "
            "that are in the database are copied, and job folders in scratch that the database does not know are listed."
        ),
        script="scripts/import_boltz_results.py",
        confirm="Import the Boltz predictions into the database and copy their structures to data/boltz_structures/?",
        dry_run_args=("--dry-run",),
        params=(
            AdminParam("scratch_dir", "Euler scratch folder", "--scratch-dir", "text", "",
                       help="the mapped $SCRATCH/aaRS_screen, e.g. /path/to/mapped/scratch/aaRS_screen; required"),
            AdminParam("jobs_dir", "Job configurations", "--jobs-dir", "text", "",
                       help="only needed for jobs that are not registered in the database (made before the creator registered them): "
                            "folder with manifest.json and the job folders; empty = outputs/<campaign> in your user folder if it exists", advanced=True),
            AdminParam("campaign", "Campaign name", "--campaign", "text", setting="boltz.default_campaign",
                       help="the same name adds to an existing campaign; a new name keeps a rerun with other settings apart", advanced=True),
            AdminParam("mode", "What to import", "--mode", "choice", "", choices=("", "replace-existing", "structures-only"),
                       empty_label="new predictions (the default)",
                       help="replace-existing: also replace stored predictions of current jobs by a later finished run of the same seed in "
                            "scratch (then calculate the metrics again); structures-only: only copy the structure files of the jobs in the "
                            "database that this computer does not have (nothing is written to the database, no jobs are created) and list the "
                            "job folders in scratch that the database does not know"),
        ),
    ),
    AdminTask(
        id="clean-boltz-structures",
        group="Boltz",
        title="Clean up Boltz structures",
        description=(
            "Removes the structure files (.cif / .cif.gz) in data/boltz_structures/ that no prediction in the database points to "
            "(left behind by replaced predictions or deleted jobs), and the folders that are empty afterwards. Other files in the folder are "
            "left alone and listed. The database is only read. It also reports every prediction that has a structure without a file "
            "(copy those with \"structures-only\" of the Boltz import) and every prediction without any structure. The dry run only reports."
        ),
        script="scripts/clean_boltz_structures.py",
        confirm="Delete the structure files in data/boltz_structures/ that have no prediction in the database? This cannot be undone.",
        dry_run_args=("--dry-run",),
        params=(
            AdminParam("list_limit", "Lines per list", "--list-limit", "int", "", minimum=0,
                       help="how many folders / predictions are listed per section (default 40; 0 = all)", advanced=True),
        ),
    ),
    AdminTask(
        id="remove-outdated-jobs",
        group="Boltz",
        title="Remove outdated Boltz jobs",
        description=(
            "Deletes the outdated jobs (their protein sequence, tRNA or ligand no longer matches the synthetase / substrate) from the database "
            "with their predictions, structures, affinities, structure metrics, the pair metrics calculated from them, "
            "and deletes their structure files in data/boltz_structures/ (and the folders left empty); the per-pair summary is rebuilt. "
            "Campaigns, MSAs, input sequences and job configurations stay. A job is only removed when its pair has a current job with finished "
            "predictions in the same campaign; the others are listed and kept unless you choose otherwise below. "
            "The dry run lists what would be removed and changes nothing."
        ),
        script="scripts/remove_outdated_jobs.py",
        confirm=(
            "Delete the outdated Boltz jobs, with all their predictions and metrics, from the database and their structure files from "
            "data/boltz_structures/? This cannot be undone: back up data/klang_aaRS_screen.db and the structure folder first."
        ),
        dry_run_args=("--dry-run",),
        params=(
            AdminParam("campaign", "Campaign", "--campaign", "text", "",
                       help="only the outdated jobs of this campaign; empty = all campaigns"),
            AdminParam("reason", "Reason contains", "--reason", "text", "",
                       help="only the outdated jobs whose reason contains this text, e.g. \"D enantiomer\" or \"2-TCOK\"; empty = every reason"),
            AdminParam("unreplaced", "Pairs without a current job", "--unreplaced", "choice", "keep", ("keep", "delete"),
                       help="keep: leave an outdated job whose pair has no current job with finished predictions in its campaign (its predictions are all the "
                            "structure data the pair has); delete: remove those too"),
            AdminParam("list_limit", "Lines per list", "--list-limit", "int", "", minimum=0,
                       help="how many jobs are listed per section (default 40; 0 = all)", advanced=True),
        ),
    ),
    AdminTask(
        id="boltz-metrics",
        group="Boltz",
        title="Calculate Boltz structure metrics",
        description=(
            "Calculates the metrics registered in core/boltz/metrics/ from the imported Boltz structures (one value per "
            "structure, and mean / SD / min / max per synthetase / substrate pair, or a value for a pair as a whole) and stores "
            "them. Only what is missing or out of date is calculated, so this can be run after every import; each structure "
            "is read and parsed, which takes a while for many structures. The dry run lists what would be calculated."
        ),
        script="scripts/compute_boltz_metrics.py",
        requires=("plip", "posebusters", "Bio"),
        confirm="Calculate the Boltz structure metrics and store them in the database?",
        dry_run_args=("--dry-run",),
        params=(
            AdminParam("metric", "Metric(s)", "--metric", "text", "",
                       help="comma separated names; empty = all registered metrics (python scripts/compute_boltz_metrics.py --list shows them)"),
            AdminParam("campaign", "Campaign", "--campaign", "text", "",
                       help="name of a Boltz campaign (e.g. euler, local): only its structures and pairs are calculated, the other "
                            "campaigns' values are kept; empty = all campaigns"),
            AdminParam("limit", "At most N per metric", "--limit", "int", "", minimum=1,
                       help="structures (or pairs) per metric, to try things out; empty = all", advanced=True),
            AdminParam("workers", "Worker processes", "--workers", "int", "", minimum=1,
                       help="processes that calculate in parallel; empty = all cores but one (at most 8), 1 = no extra processes", advanced=True),
        ),
    ),    AdminTask(
        id="esmc-embeddings",
        group="Embeddings",
        title="Calculate ESMC embeddings of the synthetases",
        description=(
            "Runs the sequence of every synthetase through a protein language model (ESMC-6B unless another is chosen) and stores the mean over its residues "
            "of the last layer in embeddings/<model>_mean.csv of the data folder (2560 numbers per synthetase for ESMC-6B); the atlas page is drawn from the "
            "ESMC-6B file. Only synthetases that are new or whose sequence changed are calculated. The first run with a model downloads it (ESMC-6B: 25 GB) "
            "to the models folder of the user folder (an interrupted download continues where it stopped). The dry run says how many synthetases are to do "
            "and whether the model is on this computer."
        ),
        script="scripts/compute_esmc_embeddings.py",
        requires=("torch", "esm", "transformers", "huggingface_hub"),
        confirm=(
            "Calculate the ESMC embeddings? The first run with a model downloads its weights to the user folder of this computer "
            "(ESMC-6B: 25 GB) and needs a GPU (ESMC-6B: about 12 GB of memory)."
        ),
        dry_run_args=("--dry-run",),
        needs_gpu=True,
        gpu_hint="ESMC-6B needs about 12 GB of GPU memory (run in bfloat16), the smaller models much less",
        params=(
            AdminParam("model", "Model", "--model", "choice", MODEL_REPO, choices=MODELS,
                       help="the Hugging Face repository of the model; each model has its own file in embeddings/ (the atlas page offers every model that has a file)"),
            AdminParam("synthetase", "Only this synthetase", "--synthetase", "text", "",
                       help="the name of one synthetase (its vector is calculated again, the others stay); empty = all that are missing"),
            AdminParam("limit", "At most N synthetases", "--limit", "int", "", minimum=1,
                       help="to try it out; empty = all that are missing", advanced=True),
            AdminParam("batch_size", "Batch size", "--batch-size", "int", "", minimum=1,
                       help="sequences run through the model together; empty = 8; lower it if the GPU runs out of memory", advanced=True),
            AdminParam("dtype", "Precision", "--dtype", "choice", "", choices=("", "bfloat16", "float16", "float32"),
                       help="bfloat16 needs about 12 GB of GPU memory, float32 about 25 GB", empty_label="bfloat16", advanced=True),
        ),
    ),
)


def get_task(task_id: str) -> AdminTask | None:
    return next((t for t in TASKS if t.id == task_id), None)
