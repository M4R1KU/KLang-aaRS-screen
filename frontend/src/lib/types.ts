/** The JSON the page endpoints (app/routers/ui_*.py) return. */

export type Organism = { name: string; color: string; text_color: string };
export type Reference = { id: number; citation_type: string; citation_text: string; url_or_doi: string | null };
export type Score = { mean: number | null; sd: number | null };

export type BoltzPair = {
  synthetase_id: number;
  synthetase_name: string;
  substrate_id: number | null; // null: predicted without any substrate (form "none")
  substrate_label: string;
  campaign: string;
  substrate_form: string; // "free", "amp" or "none"
  oligomeric_state: string;
  outdated_reason: string | null;
  best_structure_id: number | null;
  n_predictions: number;
  n_affinity: number;
  scores: Record<"ligand_iptm" | "iptm" | "complex_plddt" | "confidence_score" | "affinity_pred_value", Score>;
  affinity_probability_binary_mean: number | null;
};

export type SynthetaseListItem = {
  id: number;
  name: string;
  is_wildtype: boolean;
  has_sequence: boolean;
  scaffold_name: string;
  organism: Organism | null;
  mutation_string: string;
  plates: { id: number; label: string; color: string }[];
  tried: number;
};

export type SynthetaseList = {
  total: number;
  scaffolds: { id: number; name: string; organism: string | null }[];
  group_kinds: { kind: string; text: string }[];
  items: SynthetaseListItem[];
};

export type Named = { id: number; name: string };

/** A literature call on a synthetase: a paper found a substrate incorporated (active) or not (inactive), with the number it gives where there is one. */
export type ActivityCall = {
  id: number;
  substrate_id: number;
  substrate_label: string;
  substrate_full_name: string;
  synthetase_id: number;
  synthetase_name: string;
  outcome: "active" | "inactive";
  reference: Reference;
  relative_activity: number | null;
  metric: string | null;
  units: string | null;
  temperature_c: number | null;
  source: string | null;
  measurements: {
    metric_name: string | null;
    value: number | null;
    lower_value: number | null;
    upper_value: number | null;
    units: string | null;
    assay_type: string | null;
    assay_readout: string | null;
    normalization_type: string | null;
    normalization_reference: string | null;
    figure_label: string | null;
    is_approximate: boolean;
    notes: string | null;
  }[];
};

export type SynthetaseDetail = {
  id: number;
  name: string;
  is_wildtype: boolean;
  scaffold_name: string;
  scaffold_variant: string | null;
  oligomeric_state: string;
  sequence_source: string | null;
  organism: Organism | null;
  alias_names: string;
  mutation_string: string;
  lab_comments: string | null;
  mutations: { position: number; wildtype_residue: string | null; mutant_residue: string; is_designed: boolean }[];
  loop_replacements: { start: number; end: number; motif: string }[];
  sequence: { sequence: string; length: number; origin: string; plasmid_map_id: number | null } | null;
  made_from: Named[];
  makes: Named[];
  scaffold_references: Reference[];
  groups: { id: number; kind: string; kind_text: string; label: string; is_first_in_group: boolean | null; basis: string | null; members: Named[] }[];
  placements: { plate_id: number; plate_name: string; plate_color: string; well: string; role: string }[];
  maps: { id: number; path: string; topology: string | null; bp: number; is_primary: boolean; name_hint: boolean }[];
  reporters: { slot: number; is_primary: boolean; reporter_id: number; reporter_name: string; trna: { lab_class: string | null; length: number | null } | null }[];
  intended: {
    id: number;
    substrate_id: number;
    substrate_label: string;
    basis: string | null;
    confidence: string | null;
    mutation_check: string | null;
    evidence: string | null;
    references: Reference[];
  }[];
  results: {
    substrate_id: number;
    substrate_abbreviation: string | null;
    substrate_full_name: string;
    relative_to_wt: number | null;
    run_id: number;
    analysis: "all" | "partial" | "none" | null;
    run_date: string;
    plate_name: string;
    media: string;
  }[];
  boltz_pairs: BoltzPair[];
  boltz_measured: Record<string, number>;
  references: (Reference & { role: string | null })[];
  literature_activity: ActivityCall[];
};

export type PlateBadge = { label: string; title: string; kind: string; number: string; color: string };

export type SubstrateListItem = {
  id: number;
  abbreviation: string | null;
  full_name: string;
  structure_image_path: string | null;
  derived_from: string | null;
  cas_number: string | null;
  price_chf_per_g: number | null;
  ordering_tier: string | null;
  plates: PlateBadge[];
};

export type SubstrateList = { total: number; ordering_tiers: string[]; items: SubstrateListItem[] };

export type IntendedLink = {
  id: number;
  substrate_id: number;
  substrate_label: string;
  synthetase: Named;
  basis: string | null;
  confidence: string | null;
  mutation_check: string | null;
  evidence: string | null;
  references: Reference[];
};

export type SubstrateDetail = {
  id: number;
  abbreviation: string | null;
  full_name: string;
  label: string;
  cas_number: string | null;
  structure_image_path: string | null;
  smiles: string | null;
  smiles_ncaa_amp: string | null;
  alpha_configuration: string | null;
  derived_from: string | null;
  molecular_weight: number | null;
  molecular_formula: string | null;
  aliases: string[];
  cas_alternatives: string[];
  pubchem_url: string | null;
  supplier_offers: {
    vendor: string | null;
    vendor_url: string | null;
    vendor_catalogue_number: string | null;
    pack_size_mg: number | null;
    price_chf_per_g: number | null;
    price_chf_for_pack: number | null;
  }[];
  inventory: {
    ordering_tier: string | null;
    stock_location_text: string | null;
    inventory_match_result: string | null;
    inventory_match_basis: string | null;
    inventory_source: string | null;
  } | null;
  intended: IntendedLink[];
  results: {
    synthetase_id: number;
    synthetase_name: string;
    relative_to_wt: number | null;
    run_id: number;
    analysis: "all" | "partial" | "none" | null;
    run_date: string;
    plate_name: string;
    media: string;
  }[];
  literature_activity: ActivityCall[]; // what the papers found per synthetase
  literature: { reference: Reference; system: string | null; used_concentration: string | null; side_effects: string | null }[];
  boltz_pairs: BoltzPair[];
  boltz_measured: Record<string, number>;
};

export type PlateCells = [kind: string, color: string | null][][];
export type PlateListItem = {
  id: number;
  name: string;
  abbreviation: string | null;
  color: string; // "#rrggbb"
  show_in_upload: boolean; // false: the upload form does not offer the plate
  owner: string | null; // initials of the person who made the plate, or LAB
  is_cryostock: boolean;
  format: number;
  n_runs: number;
  last_run: string | null;
  n_wells: number;
  problems: string[]; // why a run cannot be uploaded to the plate yet (empty = ready)
  cells: PlateCells;
};

export type AnalysisState = "all" | "partial" | "none" | null;

export type PlateDetail = {
  id: number;
  name: string;
  abbreviation: string | null;
  color: string;
  show_in_upload: boolean;
  owner: string | null;
  format: number;
  is_cryostock: boolean;
  notes: string | null;
  problems: string[];
  no_primary_reporter: string[]; // wells that hold a reporter strain but have no primary reporter
  grid: { well: string; kind: string; label: string; color: string | null; text_color: string | null; faded: boolean; title: string }[][];
  legend: {
    organisms: { label: string; count: number; color: string }[];
    kinds: { label: string; count: number; kind: string }[];
    faded: number;
  };
  runs: { id: number; run_date: string; condition_label: string; substrate: string | null; media: string; incubation_time: string; operator: string | null; source_filename: string | null; analysis: AnalysisState }[];
};

export type WellPanel = {
  well: string;
  row: { role: string; control_rows: string | null; control_label: string | null } | null;
  synthetase: {
    id: number;
    name: string;
    is_wildtype: boolean;
    alias_names: string;
    organism: Organism | null;
    scaffold_name: string;
    scaffold_variant: string | null;
    oligomeric_state: string;
    mutation_string: string;
    sequence_length: number | null;
    lab_comments: string | null;
  } | null;
  reporters: { slot: number; is_primary: boolean; reporter_id: number; reporter_name: string; trna: { lab_class: string | null; length: number | null } | null }[];
  measurements: { run_id: number; analysis: AnalysisState; run_date: string; substrate: string | null; media: string; relative_to_wt: number | null; relative_to_no_ncaa: number | null }[];
  can_remove: boolean;
  roles: string[];
};

export type RunMeasurement = {
  id: number;
  well: string;
  role: string;
  control_label: string | null;
  synthetase: Named | null;
  gfp_mean_rfu: number | null;
  od600_mean: number | null;
  gfp_per_od600_1cm: number | null;
  relative_to_wt: number | null;
  relative_to_no_ncaa: number | null;
  relative_to_wt_minus_no_ncaa: number | null;
  in_analysis_set: boolean;
};

/** a no-ncAA run, as an option to normalize against */
export type ControlRun = { id: number; plate_id: number; run_date: string; media: string; incubation_time: string; plate_reader: string; source_filename: string | null };

export type RunListItem = {
  id: number;
  run_date: string;
  plate_id: number;
  plate_name: string;
  plate_color: string;
  substrate_id: number | null; // null: a no-ncAA run
  substrate_label: string | null;
  condition_label: string;
  ncaa_concentration_mm: number | null;
  media: string;
  incubation_time: string;
  plate_reader: string;
  operator: string | null;
  source_filename: string | null;
  n_constructs: number;
  best_relative_to_wt: number | null;
  best_synthetase: string | null;
  analysis: AnalysisState;
};

export type RunList = { total: number; plates: { id: number; name: string; color: string }[]; media_options: string[]; plate_reader_options: string[]; items: RunListItem[] };

export type RunPage = {
  run: {
    id: number;
    plate_id: number;
    substrate_id: number | null;
    condition_label: string;
    run_date: string;
    operator: string | null;
    source_filename: string | null;
    stored_filename: string | null;
    plate_reader: string;
    path_length_cm_used: number | null;
    wt_gfp_per_od600_1cm: number | null;
    dilution_factor: number | null;
    ncaa_concentration_mm: number | null;
    media: string;
    incubation_time: string;
    notes: string | null;
    od_normalized: boolean;
  };
  plate_name: string;
  plate_color: string;
  measurements: RunMeasurement[];
  plate_map_svg: string;
  incubation_options: string[];
  baseline_run_id: number | null;
  baseline_label: string | null;
  /** the no-ncAA runs of the plate the same plate reader measured, and the current baseline (none for a no-ncAA run) */
  baseline_options: ControlRun[];
  baseline_maps: { difference: string; fold: string } | null;
  ranked_svg: string;
  analysis_state: AnalysisState;
};

export type UploadForm = {
  plates: {
    id: number;
    name: string;
    abbreviation: string | null;
    color: string;
    n_wells: number;
    problems: string[]; // why a run cannot be uploaded to the plate yet (empty = ready)
    n_runs: number;
    last_run: string | null;
    cells: PlateCells;
  }[];
  media_options: string[];
  default_media: string;
  plate_reader_options: string[];
  default_plate_reader: string;
  incubation_options: string[];
  default_incubation: string;
  default_ncaa_concentration_mm: number;
  control_runs: ControlRun[];
};

export type UploadResult = {
  run: { id: number; plate_name: string; plate_reader: string; path_length_cm_used: number | null; wt_gfp_per_od600_1cm: number; notes: string | null; od_normalized: boolean };
  baseline: { id: number; run_date: string; uploaded: boolean; chosen: boolean } | null;
  wells_measured: number;
  path_by_row: [string, number][] | null;
  wt_by_row: [string, number][] | null;
};

export type SubstrateOption = { id: number; label: string; abbreviation: string | null; full_name: string };

export type ReferenceListItem = { id: number; citation_text: string; citation_type: string; url_or_doi: string | null; accession: string | null; n_synthetases: number; n_substrates: number };
export type ReferenceList = { total: number; citation_types: string[]; items: ReferenceListItem[] };
export type ReferencePage = {
  id: number;
  citation_type: string;
  citation_text: string;
  url_or_doi: string | null;
  accession: string | null;
  synthetases: { id: number; name: string; role: string | null }[];
  substrates: { id: number; label: string }[];
};

export type MutationMap = {
  scaffold: { id: number; name: string; organism: Organism | null };
  reference_name: string | null;
  reference_length: number | null;
  n_mutations: number;
  n_mismatches: number;
  track: string;
  columns: { position: number; wildtype: string | null; n: number; tooltip: string }[];
  loop_columns: [number, number][];
  rows: {
    synthetase_id: number;
    name: string;
    has_sequence: boolean;
    is_wildtype: boolean;
    total: number;
    cells: Record<string, { mutant: string; designed: boolean; mismatch: boolean; note: string; class: string }>;
    loops: Record<string, string>;
  }[];
};
export type MutationMaps = { class_labels: { key: string; text: string }[]; maps: MutationMap[] };

export type AtlasPoint = {
  id: number;
  name: string;
  x: number;
  y: number;
  scaffold_id: number;
  scaffold: string;
  organism: Organism | null;
  is_wildtype: boolean;
  mutation_string: string;
  n_mutations: number; // substitutions (a loop swap is not counted)
  tried: number;
};
export type AtlasPage = {
  available: boolean;
  file: string;
  command: string;
  model: string;
  models: { key: string; text: string }[];
  methods: { key: string; text: string }[];
  method: string;
  n_embedded: number;
  n_missing: number;
  n_changed: number;
  n_total: number;
  embedding_model?: string;
  dimension?: number;
  note?: string;
  scaffolds?: { id: number; name: string; organism: Organism | null; n: number }[];
  scaffold_options?: { id: number; name: string; n: number }[]; // every scaffold with embedded synthetases (what the scaffold view can show), whatever is drawn
  scaffold_view?: { id: number; name: string; centre: "wildtype" | "centroid"; centre_ids: number[] } | null; // set when one scaffold is drawn alone
  references?: { key: string; text: string }[]; // what the centred view can take off a scaffold: its wild type or its average
  centred?: { reference: string; without_wildtype: string[] } | null; // set in the centred view: the scaffolds that had no wild type (centred on their average)
  points: AtlasPoint[];
};
export type AtlasColours = {
  mode: "activity" | "literature";
  substrate: number | null;
  substrate_label: string | null;
  options: { id: number; label: string; n: number }[];
  values: Record<string, number | string>; // by synthetase id: the activity relative to the WT, or active / inactive / conflicting
};
export type AtlasDetail = {
  id: number;
  name: string;
  alias_names: string;
  scaffold_id: number;
  scaffold: string;
  organism: Organism | null;
  oligomeric_state: string;
  is_wildtype: boolean;
  mutation_string: string;
  n_mutations: number;
  n_loop_swaps: number;
  length: number | null;
  lab_comments: string | null;
  tried: number;
  plates: { id: number; label: string; color: string }[];
  groups: { kind_text: string; label: string; n_members: number }[];
  intended: string[];
  literature: { active: number; inactive: number };
  neighbours: { id: number; name: string; similarity: number; scaffold: string; mutation_string: string }[];
};

export type AdminJob = {
  id: string;
  task_id: string;
  title: string;
  status: string;
  started_at: string;
  dry_run?: boolean;
  duration: string | null;
  error?: string | null;
  params?: Record<string, string>;
};

export type AdminTask = {
  id: string;
  title: string;
  description: string;
  script: string;
  group: string;
  confirm: string | null;
  has_dry_run: boolean;
  available: boolean;
  unavailable_reason: string; // why the task cannot run here (the script is missing, or optional packages)
  needs_gpu: boolean;
  gpu_hint: string;
  gpus: string[];
  params: { name: string; label: string; kind: "text" | "int" | "choice" | "pair_filter"; choices: string[]; minimum: number | null; help: string; empty_label: string; advanced: boolean }[];
  running: boolean;
  last: AdminJob | null;
  form_values: Record<string, string>;
  output: string | null;
};

/** What the pair filter of the job creator offers (`/api/ui/admin/pair-filter/options`). */
export type PairFilterOptions = {
  organisms: { name: string; count: number }[];
  scaffolds: { name: string; count: number }[];
  derived_from: { name: string; count: number }[];
  n_synthetases: number;
  n_substrates: number;
  choices: Record<"wildtype" | "substrate" | "lab" | "literature" | "jobs", { key: string; label: string }[]>;
  presets: { name: string; filter: Record<string, unknown> }[];
  default_campaign: string;
};

/** How many pairs a filter selects (`/api/ui/admin/pair-filter/preview`). */
export type PairFilterPreview = {
  count: number;
  n_synthetases: number;
  n_substrates: number;
  levels: { level: "all" | "synthetase" | "substrate" | "pair"; label: string; count: number }[];
  left_out: { reason: string; count: number }[];
  left_out_total: number;
  description: string;
  filter: Record<string, unknown>;
  examples: string[];
};

export type AdminPage = { tasks: AdminTask[]; groups: [string, string[]][]; default_pane: string; jobs: AdminJob[]; any_running: boolean };
export type AdminJobPage = { job: AdminJob; log: string };

export type JobFilters = {
  organisms: string[];
  campaign: string;
  substrate_form: string;
  oligomeric_state: string;
  synthetase: string;
  substrate: string;
  derived_from: string;
  wildtype: string;
  measured: string;
  outdated: string;
  complete_only: boolean;
  score: string;
  xscale: string;
  colour_by: string; // what the dashboard's diagrams are coloured by ("organism" by default, "none" = one colour)
};

export type Choice = { key: string; label: string };
export type Counted = [string, number];

export type FilterFormData = {
  organisms: { value: string; count: number; organism: Organism | null }[];
  campaigns: Counted[];
  forms: Counted[];
  states: Counted[];
  parents: Counted[];
  wildtype_choices: Choice[];
  outdated_choices: Choice[];
  measured_choices: Choice[];
  unknown_organism: string;
  feature_groups?: Record<string, [string, string][]>;
};

export type DashboardPage = {
  filters: JobFilters;
  descriptions: string[];
  score_choices: Choice[];
  xscale_choices: Choice[];
  colour_choices: Choice[]; // what the diagrams can be coloured by
  form: FilterFormData;
  content: {
    n_jobs_total: number;
    kpis: { jobs: number; predictions: number; synthetases: number; substrates: number };
    colour: { by: string; label: string; legend: { label: string; color: string; n: number }[] } | null;
    figures: Record<string, string>;
    score_figures: string[];
    score_label: string;
    least_consistent: { synthetase_id: number; label: string; n: number; mean: number; low: number; high: number; spread: number }[];
    synthetase_ranking: { id: number; name: string; n_pairs: number; mean: number; best: number }[];
    substrate_ranking: { id: number; name: string; n_pairs: number; mean: number; best: number }[];
    correlation_note: string;
  };
};

/** The histograms of the structure metrics and of the PLIP interactions, asked for when their folded section is opened. */
export type DashboardMetrics = { metric_figures: string[]; plip_figures: string[] };

export type LegendItem = { item_id: number; label: string; color: string; count: number };

export type AnalysisPage = {
  filters: JobFilters;
  descriptions: string[];
  options: { features: string[]; aggregate: string; scale: string; colour: string; pcx: number; pcy: number };
  aggregates: Record<string, string>;
  group_labels: Record<string, string>;
  aggregate_choices: Choice[];
  scale_choices: Choice[];
  colour_choices: Choice[];
  component_choices: number[];
  form: FilterFormData;
  content: {
    problem: string | null;
    n_pairs?: number;
    n_synthetases?: number;
    n_substrates?: number;
    n_features?: number;
    components_for_80?: number | null;
    findings?: string[];
    figures?: Record<string, string>;
    organisms?: { name: string | null; organism: Organism | null; count: number }[];
    substrates?: LegendItem[];
    synthetases?: LegendItem[];
    max_legend?: number;
    components?: { number: number; explained: number; cumulative: number; rho: number | null; p: number | null }[];
    features?: { name: string; label: string; group: string; rho: number | null; p: number | null; loading_x: number; loading_y: number }[];
    pcx?: number;
    pcy?: number;
    notes?: string[];
    query?: string;
  };
};

export type ReporterListItem = { id: number; name: string; n_wells: number; plasmid_map_id: number | null; lab_class: string | null; organism: Organism | null };

export type PlasmidMapInfo = {
  id: number;
  path: string;
  mtime: string | null;
  topology: string | null;
  bp: number;
  n_features: number;
  n_primers: number;
  properties: { name: string; value: string | null }[];
};

export type ReporterWorkspace = {
  reporter: {
    id: number;
    name: string;
    aliases: string[];
    plasmid_list_id: string | null;
    description: string | null;
    notes: string | null;
    map_confidence: string | null;
    plasmid_map_id: number | null;
    trna: { id: number; lab_class: string | null; sequence: string; length: number } | null;
    trna_feature_name: string | null;
    trna_verified: boolean | null;
    n_wells: number;
    organism: Organism | null;
  };
  plates: string[];
  shared_with: Named[];
  map: PlasmidMapInfo | null;
  viewer: import("../components/plasmid/viewer").ViewerData | null;
};

export type PlasmidMapPage = {
  name: string;
  synthetases: { id: number; name: string; organism: Organism | null; is_primary: boolean }[];
  reporters: Named[];
  map: PlasmidMapInfo;
  viewer: import("../components/plasmid/viewer").ViewerData;
};

// ---- the first-run setup (GET /api/ui/setup) ----

export interface SetupStatus {
  complete: boolean;
  missing: ("name" | "initials" | "data_dir")[];
  problem: string | null; // why the saved settings cannot be used (unreadable file, data folder not there)
  name: string;
  initials: string;
  data_dir: string; // what was saved before; shown when it cannot be used, never put in the form
  needs_database: boolean; // the data folder has to hold klang_aaRS_screen.db
  config_path: string;
  version: string; // the version of the app
  data_dir_override: string | null; // AARS_DATA_DIR is set in the environment: it wins over the settings file
  user_dir: string; // the user folder as saved ("" = the settings folder)
  effective_user_dir: string; // where the job folders, model weights and backups really are
  default_user_dir: string; // the settings folder: where config.json is, and the user folder when none is chosen
  user_dir_override: string | null; // AARS_USER_DIR is set in the environment: it wins over the settings file
}

export interface FolderListing {
  path: string; // "" for the list of drives
  parent: string | null; // "" = the list of drives; null = nothing above (the list of drives itself)
  is_computer: boolean;
  has_database: boolean; // klang_aaRS_screen.db is in this folder
  error: string | null;
  folders: { name: string; path: string }[];
  truncated?: boolean;
}

// ---- the settings of core.appsettings (GET /api/ui/settings) ----

export type SettingValue = number | string | Record<string, string>;

export interface AppSetting {
  key: string;
  label: string;
  help: string;
  kind: "int" | "float" | "text" | "choice" | "color" | "colors" | "colormap"; // colors: "#RRGGBB, #RRGGBB, ..."; colormap: the colour of every organism by name
  store: "db" | "ui"; // db: the database (shared, scripts read it); ui: config.json on this computer
  unit: string;
  value: SettingValue;
  default: SettingValue;
  is_default: boolean;
  minimum: number | null;
  maximum: number | null;
  choices: string[] | null;
}

export interface AppSettingsListing {
  groups: { name: string; description: string; settings: AppSetting[] }[];
}

// ---- the plate editor (GET /api/ui/plate-editor/<id>) ----

export type EditorSynthetase = { id: number; name: string; organism: string | null; color: string | null; text_color: string | null };
export type EditorWell = {
  role: string;
  synthetase: EditorSynthetase | null;
  control_label: string | null;
  control_rows: string | null;
  reporters: Record<string, number>; // slot -> reporter plasmid id
  measured: boolean; // it has measurements: its synthetase stays and it stays in the layout
};
export type PlateEditorPage = {
  plate: { id: number; name: string; abbreviation: string | null; notes: string | null; is_cryostock: boolean; format: number; n_runs: number; color: string; show_in_upload: boolean; owner: string | null };
  palette: string[]; // the colours a plate is offered
  wells: Record<string, EditorWell>;
  reporters: { id: number; name: string }[];
  roles_with_synthetase: string[];
  roles_without_synthetase: string[];
  problems: string[];
  no_primary_reporter: string[]; // wells that hold a reporter strain but have no primary reporter
};
