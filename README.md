# KLang aaRS Screen

Local tool for managing PylRS variant / ncAA substrate screening: synthetase
and substrate metadata (with sequences, plasmids, literature and inventory provenance), plate
layouts, plate-reader run uploads, activity analysis, and the Boltz-2 structure prediction screen.

## Setup

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

This creates `.venv` and installs all dependencies pinned in `uv.lock`, including the optional extras (torch, Boltz, ESM, PLIP, UMAP: `pyproject.toml`).

### Installing the app (Windows, macOS, Linux)

For everybody who only uses the app there is a package for each system (a Windows installer, a macOS `.dmg` and a Linux `.tar.gz` with an installer script; each is built on its own system): **KLang aaRS Screen** opens the app in a window of its own (Edge WebView2, which comes with Windows 10/11), with no Python or Node installed. It leaves out the big optional
packages (the tasks that need them are marked unavailable on the admin page). Build it with `packaging\build.ps1`; what is in it, where it keeps its files, how it upgrades the
shared database and how to build the installer is in `packaging/README.md`. From a checkout the same program is `uv run python klang_aars_screen.py` (`--help` for its commands).

## Database

SQLite, schema by Alembic. The database file (`data/klang_aaRS_screen.db`) is tracked through Git LFS.

The database is the source of truth. The synthetases, mutations, sequences, scaffolds, plasmid maps, tRNAs, reporters, substrates
(suppliers, inventory), references and plate layouts are read-only in the app; the app owns the plate-reader runs, the Boltz
screen and the roles of the plate wells. Changes are additive: new rows, and new columns or tables through
Alembic revisions (`uv run alembic upgrade head`, after a backup of the file).

Plate-reader runs are uploaded through the app or API
(`POST /api/runs`; the upload names the plate reader, `Spark` (Tecan export, the default) or `VarioSkan` (first sheet absorbance, second sheet
fluorescence, no path length; without the absorbance sheet the run is not OD normalized and its notes say so)), or imported in bulk from the Spark folders in
`inputs/platereader_outputs/`:

```bash
uv run python scripts/import_platereader_runs.py --dry-run   # check what would be imported
uv run python scripts/import_platereader_runs.py
```

Operator, plate, the `Mirrored` flag, an optional ncAA concentration, ncAA, an optional medium (`14-aa-AI`, the default, `2xYT` or `TB`, after the ncAA) and date come from the folder name
(`DS_MK aaRS screen Amp1_Mirrored_BocK_2xYT_20261008_102015`, or `...Kan1_10mM_4-BrF_...`); the concentration (default 2 mM) is
recorded per run (the upload form has a field for it and pre-fills 2 mM). Runs already in the database are skipped.

After importing, generate substrate structure images from their SMILES
(2D depictions with the alpha-carbon stereocenter annotated, saved to
`data/substrate_structures/` and referenced by `Substrate.structure_image_path`):

```bash
uv run python scripts/generate_structure_images.py
```

Safe to re-run any time SMILES values change.

## Running the app

The UI is a SolidJS single-page app (`frontend/`, needs Node 20 or later): build it once, then start the server, which serves it.

```bash
cd frontend && npm install && npm run build && cd ..
uv run uvicorn app.main:app --reload
```

The app is at http://127.0.0.1:8000/ and the interactive API docs at http://127.0.0.1:8000/docs. While working on the frontend,
`npm run dev` in `frontend/` starts a hot-reloading dev server on http://localhost:5173 that talks to the server on port 8000 (see docs/frontend.md).

## Run reports

Each run page shows a 96-well plate map (relative activity on the project's
teal gradient) and a ranked bar chart, with PDF downloads of exactly those
figures (`/runs/{id}/report.pdf`, `/report/plate-map.pdf`, `/report/ranked.pdf`;
A4 landscape, vector, Arial embedded when available). Both views are rendered
from the same drawing in `core/reports/`.

**Mirrored plates:** if a plate was pipetted left-right mirrored (reader A12 holds
layout A1), tick "Plate was pipetted mirrored" on the upload form (or pass
`layout_mirrored=true` to `POST /api/runs`). The WT and path-control wells are then
read from their mirrored positions and each well is stored on its mirrored layout
well. The flag only steers the upload; it is not stored on the run.

Set `AARS_DB_PATH` to run the app against a different SQLite file (e.g. a
scratch copy for testing).

## Project layout

- `core/` - SQLAlchemy models, DB session, plate-reader xlsx parser, importers, reports, the Boltz screen
  (importable independent of the web layer)
- `app/` - FastAPI application (routers, Pydantic schemas) and the serving of the frontend
- `frontend/` - the SolidJS 2.0 single-page frontend (`npm install && npm run build`, see docs/frontend.md)
- `migrations/` - the Alembic revisions
- `scripts/` - setup, import and maintenance scripts
- `inputs/` - `platereader_outputs/` (the run folders)
- `tests/` - standalone check scripts (`uv run python tests/run_all.py`)
- `docs/` - the project documentation: `data.md`, `boltz.md`, `app.md`

## Folders

Two base folders (`core/paths.py`):

- **The data folder** is shared and meant to live on a network drive: the database `klang_aaRS_screen.db`, `boltz_structures/`, `substrate_structures/`, the MSA cache
  `msa/` and the runs of the admin tasks `admin/`. By default it is the `data/` folder of the project.
- **The settings folder** is the application-data folder of your operating system: `%LOCALAPPDATA%\KLang aaRS Screen` on Windows,
  `~/Library/Application Support/KLang aaRS Screen` on macOS, `~/.local/share/KLang aaRS Screen` on Linux. (Before the app had its name this folder was called `aaRS-explorer`; it is renamed to the new name the first time the app looks for it, with everything in it.) Your settings file `config.json` is always in it, because it says where the rest is.
- **The user folder** is your own: the job folders made for the cluster (`outputs/<campaign>/`), downloaded model weights (`models/`) and the database backups (`backups/`). By default it
  is the settings folder; choose another in Settings (or `user_dir` in `config.json`) to keep these big files elsewhere, e.g. on a larger disk.

`config.json` is made by the app: on the first start (or whenever one of the three is missing) it asks for your name, initials and the data folder before it shows anything else,
and saves them; the Settings page of the app changes them later. You can also write it by hand:

```json
{"name": "Ada Lovelace", "initials": "AL", "data_dir": "/path/to/shared/KLang aaRS Screen/data"}
```

`data_dir` points the app at the shared data folder; the optional `user_dir` at your own folder (a relative path is relative to the settings folder). The setup page only accepts an existing folder that holds `klang_aaRS_screen.db`.
If it is set but the folder is not there later (the drive is not connected), the scripts stop with that message and the app asks for the settings again instead of making a new database. Nothing is written outside these two folders (and the folders the `AARS_*` variables name): paths typed on a command line or in a form, names read from files and paths stored in the database are checked first (`core/paths.py`: `safe_name`, `safe_join`, `confine`), and a path that leaves them is refused with a message. A relative `--out` of the job creator is relative to `outputs/` in the user folder.
Environment variables override the settings: `AARS_USER_DIR`,
`AARS_DATA_DIR` (and `AARS_CONFIG_DIR`, which moves the settings folder itself, for tests), and for single items `AARS_DB_PATH`, `AARS_MSA_DIR`, `AARS_BOLTZ_STRUCTURE_DIR`, `AARS_ADMIN_DIR`.

## Boltz screen on the Euler cluster

`uv run python scripts/create_euler_jobs.py --dry-run` shows what would be created; without `--dry-run` it
writes the job configurations into `outputs/euler/` of the user folder (see "Folders" below): per synthetase/substrate pair (default: the pairs already
tested) 5 independent Boltz predictions with random seeds (one diffusion sample each, 250 sampling steps). Existing
job folders are left untouched,
so it can be re-run. Copy the folder to `$HOME/aaRS_screen/` on the cluster and follow
`outputs/euler/README.txt` (in the user folder) (`sbatch submit_runner.sbatch`). Runners share the work through a locked file,
write Boltz output to `$SCRATCH/aaRS_screen/<job>/`, keep taking predictions (one seed of one pair; round by round, so every pair gets its first structure before any gets a second) for 23 hours and then submit the next runner if any are left.
Cached MSAs (`scripts/cache_msas.py`) are used: copy them to `$HOME/aaRS_screen/msa` (the inputs refer to
`msa/<hash>.csv`, the cache's file names). The runner never uses the MSA server: a job whose MSA file is not there is
skipped before it starts and marked failed (`runner.py --status` shows why; `--reset-failed` after copying the files).
`--missing-msa require|skip|server|single` decides what the creator does for a synthetase without an MSA in the local
cache (default `require`: the job still refers to the expected file). The same options
are on the Admin page ("Create Boltz job configurations for Euler"), with a dry run.

## Boltz-2 structure prediction

The predictions run on the Euler cluster (above): the complex of a synthetase, its tRNA, ATP, 3 Mg²⁺ and a substrate, built from
the synthetase's protein sequence and the substrate's SMILES in the database (`core/prediction/`). Synthetases are modelled in
their recorded oligomeric state (a dimer by default, with ATP, 3 Mg²⁺ and substrate per protomer; the tRNA is added once). Boltz and a
CUDA build of PyTorch (cu128, from the PyTorch index on Windows) are project dependencies, so `uv sync` sets everything up (the
Boltz weights, several GB, go to `~/.boltz`). Because Boltz does not support Python 3.13 yet, the project runs on Python 3.12.
Import the results with `scripts/import_boltz_results.py` (or the Admin page).

The MSA depends only on the protein sequence, so it is cached once per sequence with
`uv run python scripts/cache_msas.py` (or the Admin page; about 1-2 minutes per unique sequence, a few hundred
of them; it can be interrupted and resumed; it sends the sequence to the public ColabFold server). Per job you can choose the
substrate form: the free ncAA with ATP (default), or the ncAA-AMP (aminoacyl adenylate, replaces the ncAA and the ATP) once its
SMILES has been generated on the Admin page. With `--pairs no_substrate` (or the filter's "without any substrate") the jobs have no substrate at all (the protein and its tRNA only).
