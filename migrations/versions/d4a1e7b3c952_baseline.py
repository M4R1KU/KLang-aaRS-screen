"""baseline: the whole schema, the migrations before it squashed into this one

Until this revision the schema grew through 32 Alembic revisions (the first built the schema, the later ones changed it and a number of them also added data: substrates, the synthetases of the ML
database, literature calls ...). They are squashed here: this one revision builds the schema as it was at the end of that history, **without any data** (a database made here is empty; the data of
the old data migrations is in the databases that went through them and in the test fixture).

The revision id is the one the last of the old revisions had (``d4a1e7b3c952``, which dropped the ``dashboard_*`` tables), so a database that was at the end of the old history is at this
revision already and needs nothing. A database from before it cannot be upgraded by this version: ``core.migrations.LEGACY_REVISIONS`` lists the old ids, and the launcher says to bring it to
``d4a1e7b3c952`` with the version of the app from before the squash (see the Git history of ``migrations/versions/``) first.

The statements are the SQL of the schema itself (tables, then indexes), read from the database at the end of the old history, so that a database made here is the same as one that grew.

Revision ID: d4a1e7b3c952
Revises:
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'd4a1e7b3c952'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = [
    ('app_setting', """CREATE TABLE app_setting (
	"key" VARCHAR NOT NULL, 
	value VARCHAR NOT NULL, 
	updated_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
	updated_by VARCHAR, 
	PRIMARY KEY ("key")
)"""),
    ('boltz_affinity', """CREATE TABLE boltz_affinity (
	id INTEGER NOT NULL, 
	structure_id INTEGER NOT NULL, 
	binder_chain_id VARCHAR, 
	affinity_pred_value FLOAT, 
	affinity_probability_binary FLOAT, 
	affinity_pred_value1 FLOAT, 
	affinity_probability_binary1 FLOAT, 
	affinity_pred_value2 FLOAT, 
	affinity_probability_binary2 FLOAT, 
	PRIMARY KEY (id), 
	FOREIGN KEY(structure_id) REFERENCES boltz_structure (id) ON DELETE CASCADE, 
	UNIQUE (structure_id)
)"""),
    ('boltz_campaign', """CREATE TABLE boltz_campaign (
	id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	source VARCHAR NOT NULL, 
	settings JSON, 
	boltz_version VARCHAR, 
	created_at DATETIME, 
	imported_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
	notes VARCHAR, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_boltz_campaign_source CHECK (source IN ('euler', 'local')), 
	UNIQUE (name)
)"""),
    ('boltz_chain', """CREATE TABLE boltz_chain (
	id INTEGER NOT NULL, 
	job_id INTEGER NOT NULL, 
	chain_id VARCHAR NOT NULL, 
	role VARCHAR NOT NULL, 
	protomer_index INTEGER, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_boltz_chain_role CHECK (role IN ('protein', 'trna', 'atp', 'mg', 'substrate')), 
	FOREIGN KEY(job_id) REFERENCES boltz_job (id) ON DELETE CASCADE, 
	CONSTRAINT uq_boltz_chain UNIQUE (job_id, chain_id)
)"""),
    ('boltz_input_sequence', """CREATE TABLE boltz_input_sequence (
	id INTEGER NOT NULL, 
	kind VARCHAR NOT NULL, 
	sequence VARCHAR NOT NULL, 
	sequence_key VARCHAR, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_boltz_input_sequence_kind CHECK (kind IN ('protein', 'rna')), 
	CONSTRAINT uq_boltz_input_sequence UNIQUE (kind, sequence)
)"""),
    ('boltz_job', """CREATE TABLE "boltz_job" (
	id INTEGER NOT NULL, 
	campaign_id INTEGER NOT NULL, 
	job_name VARCHAR NOT NULL, 
	synthetase_id INTEGER NOT NULL, 
	substrate_id INTEGER, 
	protein_sequence_id INTEGER NOT NULL, 
	trna_sequence_id INTEGER NOT NULL, 
	msa_id INTEGER, 
	substrate_form VARCHAR NOT NULL, 
	oligomeric_state VARCHAR NOT NULL, 
	oligomeric_state_recorded VARCHAR, 
	ligand_smiles VARCHAR, 
	ligand_smiles_by_chain JSON, 
	msa_mode VARCHAR NOT NULL, 
	sampling_steps INTEGER, 
	diffusion_samples INTEGER, 
	use_potentials INTEGER DEFAULT '0' NOT NULL, 
	boltz_args JSON, 
	seeds JSON, 
	input_yaml VARCHAR, 
	conditions JSON, 
	selection_reason VARCHAR, 
	outdated_reason VARCHAR, 
	imported_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_boltz_job_name UNIQUE (campaign_id, job_name), 
	CONSTRAINT ck_boltz_job_msa_mode CHECK (msa_mode IN ('cached', 'server', 'single-sequence')), 
	CONSTRAINT ck_boltz_job_use_potentials CHECK (use_potentials IN (0, 1)), 
	CONSTRAINT ck_boltz_job_oligomeric_state CHECK (oligomeric_state IN ('monomer', 'dimer', 'trimer', 'tetramer')), 
	CONSTRAINT ck_boltz_job_substrate_form CHECK (substrate_form IN ('free', 'amp', 'none')), 
	CONSTRAINT ck_boltz_job_no_substrate CHECK ((substrate_form = 'none') = (substrate_id IS NULL)), 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id), 
	FOREIGN KEY(trna_sequence_id) REFERENCES boltz_input_sequence (id), 
	FOREIGN KEY(campaign_id) REFERENCES boltz_campaign (id) ON DELETE CASCADE, 
	FOREIGN KEY(substrate_id) REFERENCES substrate (id), 
	FOREIGN KEY(msa_id) REFERENCES boltz_msa (id), 
	FOREIGN KEY(protein_sequence_id) REFERENCES boltz_input_sequence (id)
)"""),
    ('boltz_metric', """CREATE TABLE boltz_metric (
	id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	description VARCHAR, 
	unit VARCHAR, 
	level VARCHAR NOT NULL, 
	version INTEGER DEFAULT '1' NOT NULL, 
	parameters JSON, 
	created_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_boltz_metric_level CHECK (level IN ('structure', 'pair')), 
	UNIQUE (name)
)"""),
    ('boltz_msa', """CREATE TABLE boltz_msa (
	id INTEGER NOT NULL, 
	input_sequence_id INTEGER, 
	sequence_key VARCHAR NOT NULL, 
	file_sha256 VARCHAR, 
	n_alignments INTEGER, 
	source VARCHAR, 
	file_path VARCHAR, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(input_sequence_id) REFERENCES boltz_input_sequence (id), 
	UNIQUE (sequence_key)
)"""),
    ('boltz_pair_metric', """CREATE TABLE "boltz_pair_metric" (
	id INTEGER NOT NULL, 
	metric_id INTEGER NOT NULL, 
	n_predictions INTEGER NOT NULL, 
	n INTEGER NOT NULL, 
	mean FLOAT NOT NULL, 
	sd FLOAT, 
	value_min FLOAT NOT NULL, 
	value_max FLOAT NOT NULL, 
	computed_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_boltz_pair_metric_id_metric UNIQUE (id, metric_id), 
	FOREIGN KEY(metric_id) REFERENCES boltz_metric (id) ON DELETE CASCADE
)"""),
    ('boltz_pair_metric_structure', """CREATE TABLE boltz_pair_metric_structure (
	pair_metric_id INTEGER NOT NULL, 
	structure_id INTEGER NOT NULL, 
	metric_id INTEGER NOT NULL, 
	PRIMARY KEY (pair_metric_id, structure_id), 
	CONSTRAINT fk_boltz_pair_metric_structure_pair_metric FOREIGN KEY(pair_metric_id, metric_id) REFERENCES boltz_pair_metric (id, metric_id) ON DELETE CASCADE, 
	FOREIGN KEY(structure_id) REFERENCES boltz_structure (id) ON DELETE CASCADE, 
	CONSTRAINT uq_boltz_pair_metric_structure_structure_metric UNIQUE (structure_id, metric_id)
)"""),
    ('boltz_pair_summary', """CREATE TABLE "boltz_pair_summary" (
	id INTEGER NOT NULL, 
	n_predictions INTEGER NOT NULL, 
	best_structure_id INTEGER, 
	confidence_score_mean FLOAT, 
	confidence_score_sd FLOAT, 
	iptm_mean FLOAT, 
	iptm_sd FLOAT, 
	ligand_iptm_mean FLOAT, 
	ligand_iptm_sd FLOAT, 
	complex_plddt_mean FLOAT, 
	complex_plddt_sd FLOAT, 
	n_affinity INTEGER DEFAULT '0' NOT NULL, 
	affinity_pred_value_mean FLOAT, 
	affinity_pred_value_sd FLOAT, 
	affinity_probability_binary_mean FLOAT, 
	computed_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(best_structure_id) REFERENCES boltz_structure (id) ON DELETE SET NULL
)"""),
    ('boltz_pair_summary_prediction', """CREATE TABLE boltz_pair_summary_prediction (
	pair_summary_id INTEGER NOT NULL, 
	prediction_id INTEGER NOT NULL, 
	PRIMARY KEY (pair_summary_id, prediction_id), 
	FOREIGN KEY(pair_summary_id) REFERENCES boltz_pair_summary (id) ON DELETE CASCADE, 
	FOREIGN KEY(prediction_id) REFERENCES boltz_prediction (id) ON DELETE CASCADE, 
	CONSTRAINT uq_boltz_pair_summary_prediction_prediction UNIQUE (prediction_id)
)"""),
    ('boltz_prediction', """CREATE TABLE boltz_prediction (
	id INTEGER NOT NULL, 
	job_id INTEGER NOT NULL, 
	seed INTEGER, 
	started_at DATETIME, 
	finished_at DATETIME, 
	duration_s FLOAT, 
	msa_used VARCHAR, 
	command JSON, 
	slurm_job_id VARCHAR, 
	slurm_node VARCHAR, 
	slurm_partition VARCHAR, 
	host VARCHAR, 
	source_dir VARCHAR, 
	imported_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(job_id) REFERENCES boltz_job (id) ON DELETE CASCADE, 
	CONSTRAINT uq_boltz_prediction_seed UNIQUE (job_id, seed)
)"""),
    ('boltz_structure', """CREATE TABLE boltz_structure (
	id INTEGER NOT NULL, 
	prediction_id INTEGER NOT NULL, 
	model_index INTEGER DEFAULT '0' NOT NULL, 
	confidence_score FLOAT, 
	ptm FLOAT, 
	iptm FLOAT, 
	ligand_iptm FLOAT, 
	protein_iptm FLOAT, 
	complex_plddt FLOAT, 
	complex_iplddt FLOAT, 
	complex_pde FLOAT, 
	complex_ipde FLOAT, 
	chains_ptm JSON, 
	pair_chains_iptm JSON, 
	structure_path VARCHAR NOT NULL, 
	structure_sha256 VARCHAR NOT NULL, 
	size_bytes INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(prediction_id) REFERENCES boltz_prediction (id) ON DELETE CASCADE, 
	CONSTRAINT uq_boltz_structure_model UNIQUE (prediction_id, model_index)
)"""),
    ('boltz_structure_metric', """CREATE TABLE boltz_structure_metric (
	id INTEGER NOT NULL, 
	structure_id INTEGER NOT NULL, 
	metric_id INTEGER NOT NULL, 
	value FLOAT NOT NULL, 
	detail JSON, 
	computed_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(metric_id) REFERENCES boltz_metric (id) ON DELETE CASCADE, 
	FOREIGN KEY(structure_id) REFERENCES boltz_structure (id) ON DELETE CASCADE, 
	CONSTRAINT uq_boltz_structure_metric UNIQUE (structure_id, metric_id)
)"""),
    ('parent_scaffold', """CREATE TABLE parent_scaffold (
	id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	organism VARCHAR, 
	oligomeric_state VARCHAR NOT NULL, 
	sequence_source VARCHAR, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_parent_scaffold_oligomeric_state CHECK (oligomeric_state IN ('monomer', 'dimer', 'trimer', 'tetramer'))
)"""),
    ('parent_scaffold_reference', """CREATE TABLE parent_scaffold_reference (
	parent_scaffold_id INTEGER NOT NULL, 
	reference_id INTEGER NOT NULL, 
	PRIMARY KEY (parent_scaffold_id, reference_id), 
	FOREIGN KEY(parent_scaffold_id) REFERENCES parent_scaffold (id) ON DELETE CASCADE, 
	FOREIGN KEY(reference_id) REFERENCES reference (id) ON DELETE CASCADE
)"""),
    ('parent_scaffold_trna', """CREATE TABLE parent_scaffold_trna (
	parent_scaffold_id INTEGER NOT NULL, 
	trna_id INTEGER NOT NULL, 
	basis VARCHAR, 
	PRIMARY KEY (parent_scaffold_id, trna_id), 
	FOREIGN KEY(parent_scaffold_id) REFERENCES parent_scaffold (id) ON DELETE CASCADE, 
	FOREIGN KEY(trna_id) REFERENCES trna (id) ON DELETE CASCADE
)"""),
    ('plasmid', """CREATE TABLE plasmid (
	id INTEGER NOT NULL, 
	synthetase_id INTEGER NOT NULL, 
	description VARCHAR, 
	antibiotic_resistance VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id) ON DELETE CASCADE
)"""),
    ('plasmid_map', """CREATE TABLE plasmid_map (
	id INTEGER NOT NULL, 
	path VARCHAR NOT NULL, 
	mtime VARCHAR, 
	topology VARCHAR, 
	sequence VARCHAR NOT NULL, 
	PRIMARY KEY (id)
)"""),
    ('plasmid_map_feature', """CREATE TABLE plasmid_map_feature (
	id INTEGER NOT NULL, 
	plasmid_map_id INTEGER NOT NULL, 
	name VARCHAR, 
	type VARCHAR, 
	strand INTEGER, 
	reading_frame INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(plasmid_map_id) REFERENCES plasmid_map (id) ON DELETE CASCADE
)"""),
    ('plasmid_map_feature_qualifier', """CREATE TABLE plasmid_map_feature_qualifier (
	plasmid_map_feature_id INTEGER NOT NULL, 
	qualifier_no INTEGER NOT NULL, 
	"key" VARCHAR NOT NULL, 
	value VARCHAR, 
	PRIMARY KEY (plasmid_map_feature_id, qualifier_no), 
	FOREIGN KEY(plasmid_map_feature_id) REFERENCES plasmid_map_feature (id) ON DELETE CASCADE
)"""),
    ('plasmid_map_feature_segment', """CREATE TABLE plasmid_map_feature_segment (
	plasmid_map_feature_id INTEGER NOT NULL, 
	segment_no INTEGER NOT NULL, 
	start INTEGER NOT NULL, 
	"end" INTEGER NOT NULL, 
	segment_type VARCHAR, 
	color VARCHAR, 
	translated INTEGER, 
	PRIMARY KEY (plasmid_map_feature_id, segment_no), 
	FOREIGN KEY(plasmid_map_feature_id) REFERENCES plasmid_map_feature (id) ON DELETE CASCADE
)"""),
    ('plasmid_map_primer', """CREATE TABLE plasmid_map_primer (
	id INTEGER NOT NULL, 
	plasmid_map_id INTEGER NOT NULL, 
	name VARCHAR, 
	sequence VARCHAR NOT NULL, 
	description VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(plasmid_map_id) REFERENCES plasmid_map (id) ON DELETE CASCADE
)"""),
    ('plasmid_map_primer_site', """CREATE TABLE plasmid_map_primer_site (
	plasmid_map_primer_id INTEGER NOT NULL, 
	site_no INTEGER NOT NULL, 
	start INTEGER NOT NULL, 
	"end" INTEGER NOT NULL, 
	strand INTEGER, 
	PRIMARY KEY (plasmid_map_primer_id, site_no), 
	FOREIGN KEY(plasmid_map_primer_id) REFERENCES plasmid_map_primer (id) ON DELETE CASCADE
)"""),
    ('plasmid_map_property', """CREATE TABLE plasmid_map_property (
	plasmid_map_id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	value VARCHAR, 
	PRIMARY KEY (plasmid_map_id, name), 
	FOREIGN KEY(plasmid_map_id) REFERENCES plasmid_map (id) ON DELETE CASCADE
)"""),
    ('plate', """CREATE TABLE "plate" (
	id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	abbreviation VARCHAR, 
	is_cryostock INTEGER DEFAULT '1' NOT NULL, 
	format INTEGER DEFAULT '96' NOT NULL, 
	created_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
	notes VARCHAR, 
	color VARCHAR, 
	show_in_upload INTEGER DEFAULT '1' NOT NULL, owner VARCHAR, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_plate_abbreviation UNIQUE (abbreviation), 
	CONSTRAINT ck_plate_color CHECK (color IS NULL OR color GLOB '#[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]'), 
	CONSTRAINT ck_plate_show_in_upload CHECK (show_in_upload IN (0, 1)), 
	UNIQUE (name)
)"""),
    ('plate_well', """CREATE TABLE plate_well (
	id INTEGER NOT NULL, 
	plate_id INTEGER NOT NULL, 
	well VARCHAR NOT NULL, 
	synthetase_id INTEGER, 
	control_label VARCHAR, 
	role VARCHAR NOT NULL, 
	control_rows VARCHAR, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_plate_well_role CHECK (role IN ('wt_control', 'assigned_construct', 'path_control', 'unmeasured', 'blank', 'other')), 
	FOREIGN KEY(plate_id) REFERENCES plate (id) ON DELETE CASCADE, 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id), 
	CONSTRAINT uq_plate_well UNIQUE (plate_id, well)
)"""),
    ('plate_well_reporter', """CREATE TABLE plate_well_reporter (
	plate_well_id INTEGER NOT NULL, 
	slot INTEGER NOT NULL, 
	reporter_plasmid_id INTEGER NOT NULL, 
	is_primary INTEGER NOT NULL, 
	PRIMARY KEY (plate_well_id, slot), 
	CONSTRAINT ck_plate_well_reporter_is_primary CHECK (is_primary IN (0, 1)), 
	FOREIGN KEY(plate_well_id) REFERENCES plate_well (id) ON DELETE CASCADE, 
	FOREIGN KEY(reporter_plasmid_id) REFERENCES reporter_plasmid (id)
)"""),
    ('plate_well_reporter_box', """CREATE TABLE plate_well_reporter_box (
	plate_well_id INTEGER NOT NULL, 
	slot INTEGER NOT NULL, 
	host_strain VARCHAR NOT NULL, 
	box VARCHAR, 
	PRIMARY KEY (plate_well_id, slot, host_strain), 
	FOREIGN KEY(plate_well_id) REFERENCES plate_well (id) ON DELETE CASCADE
)"""),
    ('reference', """CREATE TABLE reference (
	id INTEGER NOT NULL, 
	citation_type VARCHAR NOT NULL, 
	citation_text VARCHAR NOT NULL, 
	url_or_doi VARCHAR, 
	accession VARCHAR, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_reference_citation_type CHECK (citation_type IN ('paper', 'inventory', 'database', 'internal_doc', 'other'))
)"""),
    ('reporter_plasmid', """CREATE TABLE reporter_plasmid (
	id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	plasmid_list_id VARCHAR, 
	description VARCHAR, 
	plasmid_map_id INTEGER, 
	map_confidence VARCHAR, 
	trna_id INTEGER, 
	trna_feature_name VARCHAR, 
	trna_verified INTEGER, 
	notes VARCHAR, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_reporter_plasmid_trna_verified CHECK (trna_verified IS NULL OR trna_verified IN (0, 1)), 
	FOREIGN KEY(plasmid_map_id) REFERENCES plasmid_map (id), 
	FOREIGN KEY(trna_id) REFERENCES trna (id)
)"""),
    ('reporter_plasmid_alias', """CREATE TABLE reporter_plasmid_alias (
	reporter_plasmid_id INTEGER NOT NULL, 
	alias VARCHAR NOT NULL, 
	PRIMARY KEY (reporter_plasmid_id, alias), 
	FOREIGN KEY(reporter_plasmid_id) REFERENCES reporter_plasmid (id) ON DELETE CASCADE
)"""),
    ('run', """CREATE TABLE "run" (
	id INTEGER NOT NULL, 
	plate_id INTEGER NOT NULL, 
	substrate_id INTEGER, 
	condition_label VARCHAR NOT NULL, 
	run_date VARCHAR NOT NULL, 
	operator VARCHAR, 
	source_filename VARCHAR, 
	path_length_cm_used FLOAT, 
	wt_gfp_per_od600_1cm FLOAT, 
	culture_volume_ul FLOAT, 
	diluent_volume_ul FLOAT, 
	dilution_factor FLOAT, 
	ncaa_concentration_mm FLOAT, 
	shaking_between_reads_s INTEGER, 
	planned_repeated_reads_n INTEGER, 
	imported_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
	notes VARCHAR, 
	media VARCHAR DEFAULT '14 aa AI' NOT NULL, 
	plate_reader VARCHAR DEFAULT 'Spark' NOT NULL, 
	baseline_run_id INTEGER, 
	incubation_time VARCHAR DEFAULT '16-32 h' NOT NULL, 
	stored_filename VARCHAR, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_run_incubation_time CHECK (incubation_time IN ('16-32 h', '32-54 h')), 
	CONSTRAINT ck_run_media CHECK (media IN ('14 aa AI', '2xYT', 'TB')), 
	CONSTRAINT ck_run_plate_reader CHECK (plate_reader IN ('Spark', 'VarioSkan')), 
	CONSTRAINT fk_run_baseline_run FOREIGN KEY(baseline_run_id) REFERENCES run (id) ON DELETE SET NULL, 
	FOREIGN KEY(substrate_id) REFERENCES substrate (id), 
	FOREIGN KEY(plate_id) REFERENCES plate (id)
)"""),
    ('substrate', """CREATE TABLE substrate (
	id INTEGER NOT NULL, 
	abbreviation VARCHAR, 
	full_name VARCHAR NOT NULL, 
	cas_number VARCHAR, 
	smiles VARCHAR, 
	smiles_ncaa_amp VARCHAR, 
	alpha_configuration VARCHAR, 
	molecular_weight FLOAT, 
	structure_image_path VARCHAR, 
	pubchem_url VARCHAR, derived_from VARCHAR CONSTRAINT ck_substrate_derived_from CHECK (derived_from IS NULL OR derived_from IN ('lysine', 'phenylalanine', 'tyrosine', 'tryptophan', 'histidine', 'cysteine', 'methionine', 'aspartate', 'glutamate', 'aliphatic', 'arylalanine', 'not_amino_acid')), 
	PRIMARY KEY (id), 
	CONSTRAINT uq_substrate_full_name UNIQUE (full_name)
)"""),
    ('substrate_alias', """CREATE TABLE substrate_alias (
	substrate_id INTEGER NOT NULL, 
	alias VARCHAR NOT NULL, 
	PRIMARY KEY (substrate_id, alias), 
	FOREIGN KEY(substrate_id) REFERENCES substrate (id) ON DELETE CASCADE
)"""),
    ('substrate_cas_alternative', """CREATE TABLE substrate_cas_alternative (
	substrate_id INTEGER NOT NULL, 
	cas_number VARCHAR NOT NULL, 
	PRIMARY KEY (substrate_id, cas_number), 
	FOREIGN KEY(substrate_id) REFERENCES substrate (id) ON DELETE CASCADE
)"""),
    ('substrate_inventory', """CREATE TABLE substrate_inventory (
	substrate_id INTEGER NOT NULL, 
	ordering_tier VARCHAR, 
	stock_location_text VARCHAR, 
	inventory_match_result VARCHAR, 
	inventory_match_basis VARCHAR, 
	inventory_source VARCHAR, 
	PRIMARY KEY (substrate_id), 
	FOREIGN KEY(substrate_id) REFERENCES substrate (id) ON DELETE CASCADE
)"""),
    ('substrate_pylrs_system_reference', """CREATE TABLE substrate_pylrs_system_reference (
	substrate_id INTEGER NOT NULL, 
	reference_id INTEGER NOT NULL, 
	system VARCHAR, 
	used_concentration VARCHAR, 
	side_effects VARCHAR, 
	PRIMARY KEY (substrate_id, reference_id), 
	FOREIGN KEY(reference_id) REFERENCES reference (id) ON DELETE CASCADE, 
	FOREIGN KEY(substrate_id) REFERENCES substrate (id) ON DELETE CASCADE
)"""),
    ('substrate_reference', """CREATE TABLE substrate_reference (
	substrate_id INTEGER NOT NULL, 
	reference_id INTEGER NOT NULL, 
	PRIMARY KEY (substrate_id, reference_id), 
	FOREIGN KEY(reference_id) REFERENCES reference (id) ON DELETE CASCADE, 
	FOREIGN KEY(substrate_id) REFERENCES substrate (id) ON DELETE CASCADE
)"""),
    ('substrate_supplier_offer', """CREATE TABLE substrate_supplier_offer (
	id INTEGER NOT NULL, 
	substrate_id INTEGER NOT NULL, 
	vendor VARCHAR, 
	vendor_catalogue_number VARCHAR, 
	pack_size_mg FLOAT, 
	price_chf_per_g FLOAT, 
	vendor_url VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(substrate_id) REFERENCES substrate (id) ON DELETE CASCADE
)"""),
    ('synthetase', """CREATE TABLE synthetase (
	id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	parent_scaffold_id INTEGER NOT NULL, 
	scaffold_variant VARCHAR, 
	lab_comments VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(parent_scaffold_id) REFERENCES parent_scaffold (id), 
	UNIQUE (name)
)"""),
    ('synthetase_alias', """CREATE TABLE synthetase_alias (
	synthetase_id INTEGER NOT NULL, 
	alias VARCHAR NOT NULL, 
	PRIMARY KEY (synthetase_id, alias), 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id) ON DELETE CASCADE
)"""),
    ('synthetase_derived_from', """CREATE TABLE synthetase_derived_from (
	synthetase_id INTEGER NOT NULL, 
	source_synthetase_id INTEGER NOT NULL, 
	PRIMARY KEY (synthetase_id, source_synthetase_id), 
	CONSTRAINT ck_synthetase_derived_from_other CHECK (synthetase_id != source_synthetase_id), 
	FOREIGN KEY(source_synthetase_id) REFERENCES synthetase (id) ON DELETE CASCADE, 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id) ON DELETE CASCADE
)"""),
    ('synthetase_group', """CREATE TABLE synthetase_group (
	id INTEGER NOT NULL, 
	kind VARCHAR NOT NULL, 
	label VARCHAR NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_synthetase_group_kind CHECK (kind IN ('exact', 'active_site', 'lab_equivalent'))
)"""),
    ('synthetase_group_member', """CREATE TABLE synthetase_group_member (
	synthetase_id INTEGER NOT NULL, 
	synthetase_group_id INTEGER NOT NULL, 
	is_first_in_group INTEGER, 
	basis VARCHAR, 
	PRIMARY KEY (synthetase_id, synthetase_group_id), 
	CONSTRAINT ck_synthetase_group_member_first CHECK (is_first_in_group IS NULL OR is_first_in_group IN (0, 1)), 
	FOREIGN KEY(synthetase_group_id) REFERENCES synthetase_group (id) ON DELETE CASCADE, 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id) ON DELETE CASCADE
)"""),
    ('synthetase_intended_substrate', """CREATE TABLE synthetase_intended_substrate (
	id INTEGER NOT NULL, 
	synthetase_id INTEGER NOT NULL, 
	substrate_id INTEGER NOT NULL, 
	basis VARCHAR, 
	confidence VARCHAR, 
	mutation_check VARCHAR, 
	evidence VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(substrate_id) REFERENCES substrate (id) ON DELETE CASCADE, 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id) ON DELETE CASCADE
)"""),
    ('synthetase_intended_substrate_reference', """CREATE TABLE synthetase_intended_substrate_reference (
	synthetase_intended_substrate_id INTEGER NOT NULL, 
	reference_id INTEGER NOT NULL, 
	PRIMARY KEY (synthetase_intended_substrate_id, reference_id), 
	FOREIGN KEY(reference_id) REFERENCES reference (id) ON DELETE CASCADE, 
	FOREIGN KEY(synthetase_intended_substrate_id) REFERENCES synthetase_intended_substrate (id) ON DELETE CASCADE
)"""),
    ('synthetase_loop_replacement', """CREATE TABLE synthetase_loop_replacement (
	synthetase_id INTEGER NOT NULL, 
	start INTEGER NOT NULL, 
	"end" INTEGER NOT NULL, 
	motif VARCHAR NOT NULL, 
	PRIMARY KEY (synthetase_id, start), 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id) ON DELETE CASCADE
)"""),
    ('synthetase_mutation', """CREATE TABLE synthetase_mutation (
	synthetase_id INTEGER NOT NULL, 
	position INTEGER NOT NULL, 
	wildtype_residue VARCHAR, 
	mutant_residue VARCHAR NOT NULL, 
	is_designed INTEGER NOT NULL, 
	PRIMARY KEY (synthetase_id, position), 
	CONSTRAINT ck_synthetase_mutation_is_designed CHECK (is_designed IN (0, 1)), 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id) ON DELETE CASCADE
)"""),
    ('synthetase_plasmid_map', """CREATE TABLE synthetase_plasmid_map (
	synthetase_id INTEGER NOT NULL, 
	plasmid_map_id INTEGER NOT NULL, 
	is_primary INTEGER NOT NULL, 
	name_hint INTEGER NOT NULL, 
	PRIMARY KEY (synthetase_id, plasmid_map_id), 
	CONSTRAINT ck_synthetase_plasmid_map_is_primary CHECK (is_primary IN (0, 1)), 
	CONSTRAINT ck_synthetase_plasmid_map_name_hint CHECK (name_hint IN (0, 1)), 
	FOREIGN KEY(plasmid_map_id) REFERENCES plasmid_map (id) ON DELETE CASCADE, 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id) ON DELETE CASCADE
)"""),
    ('synthetase_reference', """CREATE TABLE synthetase_reference (
	synthetase_id INTEGER NOT NULL, 
	reference_id INTEGER NOT NULL, 
	role VARCHAR NOT NULL, 
	PRIMARY KEY (synthetase_id, reference_id, role), 
	FOREIGN KEY(reference_id) REFERENCES reference (id) ON DELETE CASCADE, 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id) ON DELETE CASCADE
)"""),
    ('synthetase_sequence', """CREATE TABLE synthetase_sequence (
	synthetase_id INTEGER NOT NULL, 
	sequence VARCHAR NOT NULL, 
	origin VARCHAR NOT NULL, 
	plasmid_map_id INTEGER, 
	PRIMARY KEY (synthetase_id), 
	CONSTRAINT ck_synthetase_sequence_origin CHECK (origin IN ('parent', 'plasmid_map')), 
	FOREIGN KEY(plasmid_map_id) REFERENCES plasmid_map (id), 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id) ON DELETE CASCADE
)"""),
    ('synthetase_substrate_activity', """CREATE TABLE synthetase_substrate_activity (
	id INTEGER NOT NULL, 
	synthetase_id INTEGER NOT NULL, 
	substrate_id INTEGER NOT NULL, 
	outcome VARCHAR NOT NULL, 
	reference_id INTEGER NOT NULL, 
	relative_activity FLOAT, 
	metric VARCHAR, 
	units VARCHAR, 
	temperature_c FLOAT, 
	source VARCHAR, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_synthetase_substrate_activity_outcome CHECK (outcome IN ('active', 'inactive')), 
	FOREIGN KEY(reference_id) REFERENCES reference (id) ON DELETE CASCADE, 
	FOREIGN KEY(substrate_id) REFERENCES substrate (id) ON DELETE CASCADE, 
	FOREIGN KEY(synthetase_id) REFERENCES synthetase (id) ON DELETE CASCADE
)"""),
    ('synthetase_substrate_activity_measurement', """CREATE TABLE synthetase_substrate_activity_measurement (
	id INTEGER NOT NULL, 
	activity_id INTEGER NOT NULL, 
	metric_name VARCHAR, 
	value FLOAT, 
	lower_value FLOAT, 
	upper_value FLOAT, 
	units VARCHAR, 
	assay_type VARCHAR, 
	assay_readout VARCHAR, 
	normalization_type VARCHAR, 
	normalization_reference VARCHAR, 
	figure_label VARCHAR, 
	is_approximate INTEGER, 
	notes VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(activity_id) REFERENCES synthetase_substrate_activity (id) ON DELETE CASCADE
)"""),
    ('trna', """CREATE TABLE trna (
	id INTEGER NOT NULL, 
	sequence VARCHAR NOT NULL, 
	lab_class VARCHAR, name VARCHAR, organism VARCHAR, source VARCHAR, 
	PRIMARY KEY (id)
)"""),
    ('well_measurement', """CREATE TABLE "well_measurement" (
	id INTEGER NOT NULL, 
	run_id INTEGER NOT NULL, 
	plate_well_id INTEGER NOT NULL, 
	valid_gfp_reads_n INTEGER, 
	valid_od600_reads_n INTEGER, 
	gfp_partially_saturated INTEGER NOT NULL, 
	gfp_mean_rfu FLOAT, 
	gfp_sd_rfu FLOAT, 
	od600_mean FLOAT, 
	od600_sd FLOAT, 
	od600_1cm FLOAT, 
	gfp_per_od600_1cm FLOAT, 
	relative_to_wt FLOAT, 
	relative_to_no_ncaa FLOAT, 
	relative_to_wt_minus_no_ncaa FLOAT, 
	a977_before FLOAT, 
	a900_before FLOAT, 
	a977_after FLOAT, 
	a900_after FLOAT, 
	in_analysis_set INTEGER NOT NULL, 
	comment VARCHAR, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_well_measurement_run_well UNIQUE (run_id, plate_well_id), 
	CONSTRAINT ck_well_measurement_gfp_saturated CHECK (gfp_partially_saturated IN (0, 1)), 
	CONSTRAINT ck_well_measurement_in_analysis_set CHECK (in_analysis_set IN (0, 1)), 
	FOREIGN KEY(plate_well_id) REFERENCES plate_well (id), 
	FOREIGN KEY(run_id) REFERENCES run (id) ON DELETE CASCADE
)"""),
    ('well_read', """CREATE TABLE well_read (
	id INTEGER NOT NULL, 
	well_measurement_id INTEGER NOT NULL, 
	read_kind VARCHAR NOT NULL, 
	"values" JSON NOT NULL, 
	over_flags JSON NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_well_read_kind CHECK (read_kind IN ('gfp', 'od600')), 
	FOREIGN KEY(well_measurement_id) REFERENCES well_measurement (id) ON DELETE CASCADE, 
	CONSTRAINT uq_well_read_kind UNIQUE (well_measurement_id, read_kind)
)"""),
]

INDEXES = [
    ('idx_activity_measurement_activity', """CREATE INDEX idx_activity_measurement_activity ON synthetase_substrate_activity_measurement (activity_id)"""),
    ('idx_boltz_job_pair', """CREATE INDEX idx_boltz_job_pair ON boltz_job (synthetase_id, substrate_id, substrate_form, oligomeric_state)"""),
    ('idx_boltz_job_substrate', """CREATE INDEX idx_boltz_job_substrate ON boltz_job (substrate_id)"""),
    ('idx_boltz_job_synthetase', """CREATE INDEX idx_boltz_job_synthetase ON boltz_job (synthetase_id)"""),
    ('idx_boltz_pair_metric_metric', """CREATE INDEX idx_boltz_pair_metric_metric ON boltz_pair_metric (metric_id)"""),
    ('idx_boltz_structure_metric_metric', """CREATE INDEX idx_boltz_structure_metric_metric ON boltz_structure_metric (metric_id)"""),
    ('idx_intended_substrate_substrate', """CREATE INDEX idx_intended_substrate_substrate ON synthetase_intended_substrate (substrate_id)"""),
    ('idx_intended_substrate_synthetase', """CREATE INDEX idx_intended_substrate_synthetase ON synthetase_intended_substrate (synthetase_id)"""),
    ('idx_plasmid_map_feature_map', """CREATE INDEX idx_plasmid_map_feature_map ON plasmid_map_feature (plasmid_map_id)"""),
    ('idx_plasmid_map_primer_map', """CREATE INDEX idx_plasmid_map_primer_map ON plasmid_map_primer (plasmid_map_id)"""),
    ('idx_plasmid_synthetase', """CREATE INDEX idx_plasmid_synthetase ON plasmid (synthetase_id)"""),
    ('idx_plate_well_synthetase', """CREATE INDEX idx_plate_well_synthetase ON plate_well (synthetase_id)"""),
    ('idx_run_plate', """CREATE INDEX idx_run_plate ON run (plate_id)"""),
    ('idx_run_substrate', """CREATE INDEX idx_run_substrate ON run (substrate_id)"""),
    ('idx_substrate_supplier_offer_substrate', """CREATE INDEX idx_substrate_supplier_offer_substrate ON substrate_supplier_offer (substrate_id)"""),
    ('idx_synthetase_group_member_group', """CREATE INDEX idx_synthetase_group_member_group ON synthetase_group_member (synthetase_group_id)"""),
    ('idx_synthetase_substrate_activity_substrate', """CREATE INDEX idx_synthetase_substrate_activity_substrate ON synthetase_substrate_activity (substrate_id)"""),
    ('idx_synthetase_substrate_activity_synthetase', """CREATE INDEX idx_synthetase_substrate_activity_synthetase ON synthetase_substrate_activity (synthetase_id)"""),
    ('idx_well_measurement_run', """CREATE INDEX idx_well_measurement_run ON well_measurement (run_id)"""),
    ('idx_well_read_measurement', """CREATE INDEX idx_well_read_measurement ON well_read (well_measurement_id)"""),
]


def upgrade() -> None:
    for _name, sql in TABLES:
        op.execute(sql)
    for _name, sql in INDEXES:
        op.execute(sql)


def downgrade() -> None:
    for name, _sql in INDEXES:
        op.execute(f'DROP INDEX IF EXISTS "{name}"')
    op.execute("PRAGMA foreign_keys=OFF")
    for name, _sql in reversed(TABLES):
        op.execute(f'DROP TABLE IF EXISTS "{name}"')
    op.execute("PRAGMA foreign_keys=ON")
