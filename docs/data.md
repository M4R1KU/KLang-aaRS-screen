# Data and plates

> Revision ids named in these docs (for example `c3e5a7f9b1d2`) are Alembic revisions from before the migrations were squashed into the baseline `d4a1e7b3c952`; their files are in the Git history of `migrations/versions/`, and what they changed is part of the database now.

What the database holds, what is derived, how plate-reader runs are stored and analysed. (Part of the project
documentation; the rules and commands are in `CLAUDE.md`.)

## Data pipeline

The database is the source of truth and changes are additive (new rows, new columns through Alembic revisions). The catalogue tables
(synthetases, substrates, plasmids, references, plates and their layout ...) are read-only in the app; the app owns the plate-reader runs, the Boltz
screen and `plate_well.role` / `control_rows` and `plate.created_at` / `notes`.

- **Sequences:** `synthetase_sequence` has one protein sequence per synthetase (`origin` parent / plasmid_map); a synthetase without one cannot be
  predicted. There are no DNA rows, no old sequences and no `superseded` flag. What a Boltz job ran with is kept in `boltz_input_sequence` (kind protein / rna, unique per
  text): `boltz_job.protein_sequence_id` / `trna_sequence_id` and `boltz_msa.input_sequence_id` point at it.
- **Outdated jobs:** `boltz_job.outdated_reason` was worked out once by comparing what a job ran with and what the synthetase has now: the
  protein sequence (reason `protein sequence differs from the master data (G76D)`; also "no protein sequence any more") wins over the tRNA (the tRNA of the synthetase's primary reporter,
  `core.prediction.trna`; reason `tRNA differs from the master data: run with Mb, 71 nt, now Mb, 72 nt`). Predictions stay; the dashboard has an "outdated jobs" filter
  (default exclude) and the `without_jobs` selectors treat the pair as having no job. They are not recalculated by the app; a data correction that changes
  what a synthetase gets reworks them in its migration. A job is made with the synthetase's sequence **without C-terminal expression tags**
  (`core.prediction.sequences.strip_c_terminal_tags`: a (G4S)n linker plus His6 / Strep-tag II / FLAG / myc / HA; used for `build_spec`, the MSA cache and the sequence fingerprint
  of `run.json`, which records `sequence_tags_removed`). A job that ran with the stripped sequence is current; one whose stripped sequence still differs from the master data
  stays outdated, with the difference in its reason (`...(M129N; C-terminal tags are not predicted)`).
- **sfGFP control:** there is no `sfGFP WT` synthetase; the control wells have no synthetase and `plate_well.control_label` (`sfGFP ctrl`), role `wt_control`. Reports label them from the label.
- **Derived, not stored:** `Synthetase.mutation_string` (designed mutations `M241F;A267S`, background ones in brackets, loop swaps `loop 225-239>MOTIF`, `wt` for none), `Synthetase.is_wildtype`
  (a hybrid property, also in queries: no mutation, no loop swap, a sequence), organism / oligomeric state / scaffold name (through `parent_scaffold`; the state of a Boltz run can still be overridden per run), `PlasmidMap.bp`.
- **Substrates** are keyed by id; `full_name` is unique, `abbreviation` is nullable and not unique. The run-folder importer matches the ncAA token against the abbreviation's `/` parts and
  `substrate_alias`; never use fuzzy name matching. `smiles_ncaa_amp` / `molecular_weight` / `structure_image_path` are filled by the scripts where they are empty.
  `derived_from` is the parent amino acid (`SUBSTRATE_PARENTS` in `core/models/catalog.py`, with a CHECK; NULL when it is not clear): `lysine`, `phenylalanine`, `tyrosine`, `tryptophan`,
  `histidine`, `cysteine`, `methionine`, `aspartate`, `glutamate`, `aliphatic` (side chain without a ring or heteroatom group), `arylalanine` (a ring other than phenyl: thienyl, pyridyl ...) and
  `not_amino_acid` (no alpha amino / hydroxy / thiol group: the benzylmalonic acids ...). The migration `e8a3b6d1c740` filled it from the SMILES (substructure rules, first match wins;
  the alpha-hydroxy / alpha-thiol analogues keep the parent of the amino acid they replace) and, for the substrates without a SMILES, from the name when it names exactly one parent
  (the list `NAME_PARENTS` in the migration); mixed panels ("Phe- and Tyr-derivates") and unclear classes stay empty. A new substrate gets it by hand (a data migration).
- **Plates:** matched by `plate.abbreviation` (`Kan1`, `Kan2`, `Kan3`, `Amp1`; the names are `Kan plate 1` ... `Amp plate 1`); a plate that only exists for runs (`PCC-only plate`) has no abbreviation and
  `is_cryostock = 0`. The layout of the cryostock sheet has no path-control or empty wells and no roles; the **plate editor** (`/plates/<id>/edit`, `core/plate_editor.py`, `app/routers/ui_plate_editor.py`) writes all of it: a new plate (empty or a copy of another), and for every well its synthetase and role, the control label, the rows a control serves and the primary (slot 2: the tRNA of a synthetase's Boltz prediction comes from it) and secondary (slot 1) reporter; a synthetase well or wild-type control without a primary reporter is warned about, and only those two kinds of well can have reporters (the editor refuses reporters on any other well); one Save writes the whole layout, nothing is saved when anything is refused. A synthetase well is `assigned_construct` or `unmeasured`; a well without one is `wt_control`, `path_control`, `unmeasured`, `blank` or `other`. **What keeps stored runs right:** a well with measurement rows keeps its synthetase and stays in the layout (its role and control rows can change, as on the plate page always), and a plate with runs is not deleted. A plate is **ready for an upload** when it has construct wells and a wild-type control and a path control that serve every row that has constructs (`plate_problems`; the plates list, the plate page, the editor and the upload form's plate cards say what is missing). Every plate has a **colour** (`plate.color`, `#rrggbb`; `PLATE_COLORS` in `core/plate_editor.py` is the palette): a new plate gets the first palette colour no plate has unless one is chosen on the creation form, the plate editor changes it, and the colour is shown wherever the plate appears (the stripe and dot on the plates list, the upload form and the plate and run pages, a dot in the run table, a badge in the plate columns of the substrate and synthetase lists). Two plates may be given the same colour; a plate without one is shown in grey. Every plate has an **owner** (`plate.owner`, at most 20 characters): the initials of the person who made it, or LAB for the lab's cryostock plates (the migration set LAB on the Kan and Amp plates and MK on the PCC plate); a new plate starts with the initials of the user (`config.json`), and the creation form and the plate editor change it. **Show in the upload form** (`plate.show_in_upload`, on by default; the second checkbox of the creation form and the editor) leaves a plate out of the plate picker of the upload form: the plate, its runs and the importers are not affected, and the plate list and plate page say "not offered in the upload form". The side panel of the plate page only shows a well now and links to the editor; `POST /api/ui/plates/<id>/wells` (a role and rows for one well) is still there for the API.
- **Control wells per row:** `plate_well.control_rows` (set on the plate page; NULL = every row) says which plate rows a `path_control` or `wt_control` well serves:
  a comma-separated list of row letters (`A,B,C,D`, case and spaces ignored; only letters A-H). NULL = every
  row, i.e. all path-control wells give one path length for the whole plate and the single wt_control well
  is the reference for every well. **Path controls:** each row's path length is the mean (before/after, then over the wells) of
  the path-control wells that serve that row (wells without a limit serve every row) and every well's OD600 is divided by its own
  row's path length (`core.plate_reader._path_length_by_row_cm`, `PlateReaderRun.path_used_by_row_cm`). **Wild types:** a plate can
  have **several** wt_control wells; each well's activity is relative to the mean GFP/OD600 of the wt_control wells that serve its
  row (`_wt_value_by_row`, `PlateReaderRun.wt_by_row`; a wild type without a usable signal is left out as long as another serves
  the row). **Only rows that have `assigned_construct` wells need a path control and a wild type** (`required_rows`, worked out in
  `ingest_plate_reader_run`; the parser takes every row as required if not given): a row without constructs that nothing serves is
  skipped (its wells are stored without OD600/1cm and activity, and the row is missing from `path_used_by_row_cm` / `wt_by_row`; the
  run-level values are means over the rows that have one). A required row that no usable path control / wild type serves, an invalid
  row letter, or a plate without any path-control or wt_control well refuses the upload with a message naming the rows. `Run.path_length_cm_used` and `Run.wt_gfp_per_od600_1cm` stay single numbers: the mean over the 8 rows,
  which is the plate's value when nothing is limited; the per-row values are not stored (path: `od600_mean / od600_1cm` of any well;
  the upload result and `RunUploadResult` list both when they differ). The mirror flag swaps columns only, so the rows apply
  unchanged. The plate page names the rows of a limited control well (tooltip and side panel) and `/api/plates/{id}` has the field.
  **A path length far outside 0.4-0.6 cm means the path-control wells had no water** (A977 - A900 close to 0), not that the culture was shallow; the activity relative to the WT is a ratio within the run and is not affected, but `od600_1cm`,
  `gfp_per_od600_1cm` and `wt_gfp_per_od600_1cm` are. Plate Kan3's first nine runs (ids 61-69, 2026-10-27 / 10-29) had 0.016-0.020 cm; revision `c8f4a2d7b631` replaced it by the mean of the plate's other runs (0.467 cm, 11 runs, range 0.444-0.491), recalculated those three columns from the raw
  readings and put the original path length in `run.notes`; its downgrade restores the original values (tests/test_plate3_path.py).
  **The upload refuses such a run** (`_check_path_length` in `core/run_ingest/ingest.py`, `PATH_LENGTH_RANGE_CM` = 0.25-1 cm, 96-well plates only; the stored runs are 0.41-0.57 cm): every row's path length and the before / after mean are checked after parsing and before anything
  is stored, and the error names the cause. `allow_unusual_path` stores the run as measured (API form field, a checkbox on the upload form, `--allow-unusual-path` of `scripts/import_platereader_runs.py`; the folder importer reports the folder as failed otherwise,
  and a `--dry-run` does not read the xlsx, so it cannot show this). tests/test_path_check.py.
- **Catalogue pages / API:** `/synthetases`, `/substrates`, `/plates`, `/reporters`, `/plasmid-maps/{id}`, `/references` (and `/api/synthetases`, `/api/substrates`, `/api/plates`, `/api/reporters`, `/api/plasmid-maps/{id}`, `/api/references`)
  are read-only. The app writes nothing about a substrate; about a plate it writes the role of a well.

## Plate readers (`Run.plate_reader`)

Each run records the reader that measured it: `"Spark"` (Tecan; the default, and the value of every run before the column existed) or
`"VarioSkan"` (Thermo SkanIt); `core.plate_reader.PLATE_READERS`, CHECK `ck_run_plate_reader`. The upload form has a select, the API a `plate_reader`
field (anything else is refused, 422); the run page shows it. The folder importer reads Spark exports only.

- **Spark:** the "Result sheet" export described under "Control wells per row" (several reads per well, path length from the path-control wells' 977 / 900 nm absorbances).
- **VarioSkan** (`parse_varioskan_xlsx`): the first sheet holds the absorbance (OD600), the second the fluorescence (GFP); a sheet named `analysis`
  (not always present) and the information sheets are ignored. In each sheet the 8x12 grid under the corner cell `Abs` / `RFU` is read, one value per well
  (nothing is averaged: `reads_per_well` = 1, no SD; a text starting with `OV` counts as an over-range read). The file has **no water absorbances, so no
  path length**: `run.path_length_cm_used` and `well_measurement.od600_1cm` stay empty, the 977 / 900 nm columns too, and the upload does not need path-control
  wells or check the path length. `gfp_per_od600_1cm` (and `run.wt_gfp_per_od600_1cm`) is GFP RFU over the **raw OD600** there, so it is not per 1 cm and
  is not comparable with the Spark values; `relative_to_wt` (hence `relative_to_no_ncaa`) is a ratio inside the plate and is. Only the WT control wells are used
  (a row that holds constructs needs one, as for the Spark). tests/test_varioskan.py.
- **VarioSkan without absorbance:** when the first sheet of the export is the fluorescence (its grid says `RFU`, there is no `Abs` sheet), the run is **not OD normalized**:
  no OD600 values or reads are stored (`od600_mean`, `valid_od600_reads_n` 0, no `od600` read), `gfp_per_od600_1cm` and `run.wt_gfp_per_od600_1cm` hold the **plain
  fluorescence** (RFU) instead, so `relative_to_wt` is the plain fluorescence over the wild type's, and `run.notes` is set to
  `core.plate_reader.NOT_OD_NORMALIZED_NOTE` ("Not OD normalized: ..."). The run page and the plate map label the values as plain fluorescence. Such a run is
  a ratio of plain fluorescence, which a different cell density changes: it is not the same quantity as the activity of an OD normalized run, although the baseline
  logic (`relative_to_no_ncaa`) combines them like any two runs of a plate. A fluorescence sheet first with an absorbance sheet second is refused (the absorbance has to come first).

## Run folders

`core/importers/platereader_runs.py` reads each folder in `inputs/platereader_outputs/`, named
`DS_<operator, 2 letters> aaRS screen <Kan1|Kan2|Kan3|Amp1>[_Mirrored][_<n>mM]_<ncAA|no_ncAA>[_<media>]_<YYYYMMDD>_<HHMMSS>` (the plate token is a plate abbreviation, or the name of a plate without one; the optional concentration, e.g. `Kan1_10mM_4-BrF`, in either order with `Mirrored`),
with the xlsx in `Export/xlsx/`. `Mirrored` sets the ingest `layout_mirrored` flag; the ncAA is
matched to `Substrate.abbreviation` (any `/` part, or a `substrate_alias`, case-insensitive; `F` is aliased to `Phe`);
the optional **incubation time** token `<n>h` comes after the ncAA and the medium (`Kan1_BocK_2xYT_48h`): the hours fall into the bracket `16-32 h` (16 up to 32) or `32-54 h` (32 up to 54) and are stored as `Run.incubation_time` (without a token: `16-32 h`; hours outside 16-54 fail the folder; `core.run_ingest.incubation`). The optional **media** token after the ncAA is `14-aa-AI`, `2xYT` or `TB` (case ignored) and is stored as `Run.media` (`"14 aa AI"`, `"2xYT"` or `"TB"`; without a token, and for every run before the column existed, `"14 aa AI"`; any other word stays part of the ncAA and the run fails to match a substrate; `core.run_ingest.media`; the upload form has a select, the API a `media` field, and anything but the three values is refused). The baseline run logic below (`run.baseline_run_id`) is explicit; the automatic choice, when none is given, matches on the medium (no no-ncAA run of the medium = the upload is refused). `no_ncAA` runs have no substrate and no concentration; otherwise the ncAA concentration (`Run.ncaa_concentration_mm`, default and baseline 2 mM) is recorded. A run is
skipped if plate + date + xlsx filename already exist. Run it with `--dry-run` first.
**A ncAA folder needs its control folder in the same folder** (`inputs/platereader_outputs/`, the parent of the run folders): the `no_ncAA` folder of the same plate, the same medium and the same incubation time with the latest date that is not after the
ncAA run's (the later time on the same date). The importer imports the `no_ncAA` folders first (and a single ncAA folder brings its control with it when it is not stored yet) and stores the control run as the ncAA run's `baseline_run_id`. A ncAA folder
with no such `no_ncAA` folder (none for the plate, another medium or incubation time, only later ones), or whose no-ncAA run another plate reader measured, **fails with a message** and nothing is stored for it (the control folder, if it had to be imported, stays).
Folders that are already imported are skipped before this check.

## Copies of the plate-reader files

Whenever a run is stored (upload form, `POST /api/runs`, folder importer: all through `ingest_plate_reader_run`), a copy of its xlsx goes to `platereader_files/` of the data folder (`core.paths.platereader_files_dir()`, `AARS_PLATEREADER_FILES_DIR`)
under a name made of the run's details (`core/run_ingest/files.py`), and the name is stored in `Run.stored_filename` (`Run.source_filename` stays what the plate reader called the file; the importer's "already imported" check uses that one):

    <YYYYMMDD>_<operator>_<plate>[_Mirrored]_<ncAA | no_ncAA>[_<n>mM]_<medium>_<incubation>_<plate reader>_run<id>.xlsx
    20261008_MK_Amp1_Mirrored_BocK_2mM_14-aa-AI_16-32h_Spark_run1.xlsx

The importer still reads everything from the run folder's name (that is how the plate reader saves it); the upload form fills the same tokens from its fields (and the plate reader it asks for). The operator is left out when the run has none,
the concentration for a run without ncAA, and the plate is its abbreviation (its name when it has none). `Mirrored` is the only token the run does not keep (the flag is not stored on the run), so the name is where it stays. The run id makes every name unique. The copy is written before the commit
(a data folder that cannot be written refuses the run) and removed again when the transaction is rolled back. A run stored before this existed has no `stored_filename`; deleting a run leaves its copy.
`scripts/backfill_platereader_files.py` (one-off) gives those runs their copy: it finds each file by `source_filename` in the `--source` folders (searched in the order given, e.g. `--source inputs --source /path/to/Platereaders`), takes `Mirrored` from the run folder the file is in (`--mirrored-run ID` for a file that is not in one;
the runs it cannot know are listed), copies the file byte-checked and stores the name. It is a dry run without `--apply`; with it the database is backed up first. Files that are missing, exist twice with different contents, or are in the way under another content are listed and left alone; re-running is safe.

## Incubation time

`Run.incubation_time` is how long the cultures expressed in the presence of the ncAA, in two brackets for now: `16-32 h` (the default, the overnight screen) and `32-54 h` (the 48 h runs); the upload form and the API (`incubation_time`) take one of them,
the run page changes it (`POST /api/ui/runs/{id}/incubation`; nothing is recalculated) and the plate page lists it. A no-ncAA run has one too. The automatic baseline and the folder importer's no_ncAA folder have to match the run's medium **and** incubation time. The migration `e1c7a3d9b562`
set every run to `16-32 h` except those with a time in the condition label (`mTriK 24h`, `no ncAA 48h`, ...), which got the bracket of the hours and lost the time from the label; it did not touch any stored baseline.

## Model conventions

- A synthetase has no tRNA of its own: `trna` rows are reached through `reporter_plasmid.trna_id` (`plate_well_reporter`, slot 2 = primary); a synthetase without plate wells (the ones taken over from the aaRS ML database) gets the tRNA of its parent scaffold (`parent_scaffold_trna`: scaffold, tRNA, basis; the 7 scaffolds on plates are linked to the tRNA of their reporters). The ML import took only synthetases of these 7 scaffolds; the 35 new scaffolds with 32 native cognate tRNAs (`trna.name` / `organism` / `source`, no lab_class) are in the archived `ml_database_deferred.json` (folder `ml_import_archive`, outside the repository), ready to be imported later (`TRNA_NOTES.md` in the archive says where the sequences come from). `trna.lab_class` (Mb / Ma / Mj / G1, only the four tRNAs of the reporter plasmids) names the tRNA for the colour and the "tRNA Mb" labels of the reporter and plate pages; the other tRNAs are described by `name`, `organism` and `source`. Boltz jobs do not point at the synthetase's sequence or tRNA but at `boltz_input_sequence` (see Data pipeline).
- `Substrate.smiles_ncaa_amp` is the SMILES of the ncAA-AMP (aminoacyl adenylate: the acid as mixed
  anhydride with the AMP 5'-phosphate, phosphate mono-anion, alpha amine protonated as -NH3+; salt
  counterions dropped). `core.structures.ncaa_amp_smiles` builds it; `scripts/generate_ncaa_amp_smiles.py` (also an Admin task) fills empty values only, `--overwrite`
  recomputes (do that after changing a SMILES). Not possible without a SMILES (110 of the file's 303 substrates have none).
- Substrates have explicit one-to-many / one-to-one relationships (`supplier_offers`, `inventory`, `aliases`, `cas_alternatives`); there are no `Substrate.<vendor / tier / volume>` shortcuts. `Substrate.first_offer` is the offer lists show; the pack price is `SubstrateSupplierOffer.price_chf_for_pack`. The app keeps no stock of a substrate and no volume of stock a run used (the `substrate_stock` table and `run.stock_volume_used_ul` were dropped by revisions `c1e6b9d4a728` and `d3f8a5c2b169`); the substrate page has no stock state, the substrate list no stock column or filter, the run page and the upload form no stock volume. The upload form and the API have one plain field for the concentration, `ncaa_concentration_mm`, stored as entered: nothing is calculated or checked there. Whether a substrate was "tried" is derived from the runs that have measurements.
- `well_read` is one row per (well_measurement, read_kind) with per-cycle JSON arrays.
- **`well_measurement.relative_to_no_ncaa`** (fold change) = the well's `relative_to_wt` divided by the
  same layout well's `relative_to_wt` in the run's baseline run, and **`relative_to_wt_minus_no_ncaa`** (difference) = the same minus that value, from the same baseline run. The fold change is over the background without ncAA, the difference is what the ncAA adds (in
  units of the WT); both numbers are WT-normalised in their own run, so reader differences cancel. Both are NULL for no-ncAA runs,
  runs without a baseline (the PCC-only plate has no no-ncAA run) and wells without activity in either run; the fold change is also
  NULL for a baseline activity <= 0 (the difference is not).
  **The baseline run** is the no-ncAA run stored on the run, **`run.baseline_run_id`** (nullable link to `run`). It is always explicit: a run with a substrate has one and a run without a substrate has none (both
  columns set, or both empty) for every run stored through the upload form, the API or the folder importer. When a caller gives none, `ingest_plate_reader_run` stores what
  `find_automatic_baseline_run` finds: the most recent run of the same plate, **the same `media`, the same `incubation_time`** and the same plate reader with `substrate_id` NULL whose `run_date` is not after the run's (same date: the higher run id), and the
  upload is refused when there is none. The migration `d2b6e8f1a937` wrote that rule (without the plate reader, as the earlier code did) into every run that was stored before the column existed, so no value changed; the
  only runs with a substrate and no baseline are those whose plate had no no-ncAA run in their medium (the PCC-only plates). A chosen run has to be a no-ncAA run of the **same plate** (the same layout wells) that the **same plate reader**
  measured (a Spark and a VarioSkan run are not comparable); its medium and incubation time may differ (the choice is the user's, the pickers show the medium). `core/run_ingest/baseline.py`
  (`check_baseline_run` refuses with the reason, `set_run_baseline`, `find_baseline_run` = the stored one, `find_automatic_baseline_run`, `baseline_candidates`) is the one place for it. The choice is made
  - in the upload form ("Normalize against": the plate's most recent no-ncAA run, which is stored on the run, a stored no-ncAA run of the plate and plate reader, or a no-ncAA xlsx uploaded together with the run, which is stored
    first with the form's plate, plate reader, medium, volumes and operator, its own date and mirrored flag, and in the same transaction as the run: if either file is refused neither is stored); the API
    has the form field `baseline_run_id` (`POST /api/runs`), and `ingest_plate_reader_run(baseline_run_id=...)` checks it (its `commit=False` lets a caller store several runs in one transaction);
  - on the run page (a select in the run's table with the no-ncAA runs of the same plate and plate reader; `POST /api/ui/runs/{id}/baseline` recalculates the run; a run cannot be left without a baseline);
  - by the folder importer, which **requires** it: see Run folders.
  A no-ncAA run that other runs are normalized against **cannot be deleted** (409 naming them): choose another baseline there first.
  The values are calculated when a run is stored and recalculated by the choice of another baseline; a new no-ncAA run changes no other run. To fill a column added later, call `update_plate_baselines` for every plate. The run page shows a second plate map next to the first when any well has a value, with a
  toggle (Difference / Fold change, difference is the default = first of `BASELINE_VIEWS`; client-side, the choice is remembered in localStorage) that switches the map, its PDF link and the extra column of the per-well table. The maps are
  `build_plate_map(report, baseline="fold" | "difference")`: fold on a fixed log 1-100x colour scale, difference on the 0-1 scale
  of the plain map (both clip values outside). PDFs: `/runs/{id}/report/plate-map-no-ncaa.pdf?view=fold|difference`, and both
  are pages of `report.pdf`.
- Measurements are stored against the plate's **layout** well. The upload flag `layout_mirrored`
  (checkbox / API param) reverses wells during ingest for plates pipetted left-right mirrored; it is
  deliberately not stored on the run.
- `plate_reader.py` must load the sheet once (`iter_rows`) and work in memory; random-access
  `ws.cell()` on a read-only openpyxl sheet is quadratic and took 17 s on real files.

## Literature activity (aaRS ML database)

`synthetase_substrate_activity`: one row per literature call on a (synthetase, substrate) pair (`outcome` active / inactive, the paper as `reference_id`, and `relative_activity` + `metric` + `units` + `temperature_c` where the paper gives them; the metrics differ from paper to paper and are not comparable). `synthetase_substrate_activity_measurement` holds the structured measurements behind a call (metric, value, range, units, assay and normalization). Only the old database's `experimental` rows are taken (not the superseded, the inferred = made up, nor our own plate rows, which are in `well_measurement`) and only for pairs whose synthetase and substrate are in the database; the rest of the old calls (deferred scaffolds, held-back substrates) is in the archived `ml_database_deferred.json` (section `activity`). Not shown in the app yet.
