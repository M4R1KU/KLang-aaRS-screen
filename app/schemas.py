"""Pydantic response/request models for the API.

The synthetases, substrates, scaffolds, plasmids ... are read-only here.
Nested lists are built explicitly by the routers (``app/routers/synthetases.py`` ...), the plain models by attributes.
"""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict

# ─────────────────────────────────────────────────────────────────
# Synthetases
# ─────────────────────────────────────────────────────────────────


class SynthetaseRef(BaseModel):
    """A synthetase named inside another object."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class ScaffoldOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    organism: str | None
    oligomeric_state: str
    sequence_source: str | None


class MutationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    position: int
    wildtype_residue: str | None
    mutant_residue: str
    is_designed: bool
    label: str


class LoopReplacementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    start: int
    end: int
    motif: str


class SequenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sequence: str
    length: int
    origin: str  # parent (built from the parent scaffold and the mutations) / plasmid_map
    plasmid_map_id: int | None


class GroupOut(BaseModel):
    id: int
    kind: str  # exact / active_site / lab_equivalent
    label: str
    is_first_in_group: bool | None
    basis: str | None
    members: list[SynthetaseRef]


class SynthetaseOut(BaseModel):
    id: int
    name: str
    aliases: list[str]
    parent_scaffold_id: int
    scaffold_name: str
    organism: str | None  # of the parent scaffold
    oligomeric_state: str  # of the parent scaffold
    scaffold_variant: str | None
    mutation_string: str  # e.g. "M241F;A267S;(M40L)": designed mutations, background ones in brackets, "wt" for none
    is_wildtype: bool  # no mutation, no loop swap, and a sequence
    has_sequence: bool


class SynthetaseDetail(SynthetaseOut):
    lab_comments: str | None
    scaffold: ScaffoldOut
    mutations: list[MutationOut]
    loop_replacements: list[LoopReplacementOut]
    derived_from: list[SynthetaseRef]
    sequence: SequenceOut | None
    groups: list[GroupOut]
    reporters: list[WellReporterOut]


# ─────────────────────────────────────────────────────────────────
# Substrates
# ─────────────────────────────────────────────────────────────────


class SupplierOfferOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    vendor: str | None
    vendor_catalogue_number: str | None
    pack_size_mg: float | None
    price_chf_per_g: float | None
    price_chf_for_pack: float | None
    vendor_url: str | None


class InventoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ordering_tier: str | None
    stock_location_text: str | None
    inventory_match_result: str | None
    inventory_match_basis: str | None
    inventory_source: str | None


class ReferenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    citation_type: str
    citation_text: str
    url_or_doi: str | None
    accession: str | None


class SubstrateLiteratureOut(BaseModel):
    reference: ReferenceOut
    system: str | None  # the published PylRS system of the paper
    used_concentration: str | None
    side_effects: str | None


class IntendedLinkOut(BaseModel):
    """One source of evidence that a substrate is meant for / works with a synthetase."""

    id: int
    synthetase: SynthetaseRef
    substrate_id: int
    substrate_label: str
    basis: str | None
    confidence: str | None
    mutation_check: str | None
    evidence: str | None
    references: list[ReferenceOut]


class SubstrateOut(BaseModel):
    id: int
    abbreviation: str | None
    full_name: str
    cas_number: str | None
    smiles: str | None
    smiles_ncaa_amp: str | None
    derived_from: str | None  # the parent amino acid (core.models.catalog.SUBSTRATE_PARENTS)
    molecular_weight: float | None
    ordering_tier: str | None  # from substrate_inventory


class SubstrateDetail(SubstrateOut):
    aliases: list[str]
    cas_alternatives: list[str]
    alpha_configuration: str | None
    structure_image_path: str | None
    pubchem_url: str | None
    supplier_offers: list[SupplierOfferOut]
    inventory: InventoryOut | None
    literature: list[SubstrateLiteratureOut]
    intended_for: list[IntendedLinkOut]


# ─────────────────────────────────────────────────────────────────
# Plates, reporters, plasmid maps
# ─────────────────────────────────────────────────────────────────


class TrnaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    lab_class: str | None
    sequence: str
    length: int | None = None


class ReporterBoxOut(BaseModel):
    host_strain: str
    box: str | None


class WellReporterOut(BaseModel):
    slot: int  # the reporter of slot 2 is the primary one
    is_primary: bool
    reporter_id: int
    reporter_name: str
    trna: TrnaOut | None
    boxes: list[ReporterBoxOut]


class ReporterOut(BaseModel):
    id: int
    name: str
    aliases: list[str]
    plasmid_list_id: str | None
    description: str | None
    map_confidence: str | None
    plasmid_map_id: int | None
    trna: TrnaOut | None
    trna_feature_name: str | None
    trna_verified: bool | None
    notes: str | None
    n_wells: int  # plate wells that carry it


class PlateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    abbreviation: str | None
    is_cryostock: bool
    format: int
    color: str | None  # "#rrggbb"
    show_in_upload: bool  # False: the upload form does not offer the plate
    owner: str | None  # initials of the person who made the plate, or LAB
    created_at: dt.datetime
    notes: str | None


class PlateWellOut(BaseModel):
    id: int
    well: str
    role: str  # app data: wt_control / assigned_construct / path_control / unmeasured / blank / other
    control_rows: str | None  # path- and wt-control wells only: the plate rows they serve (None = every row)
    control_label: str | None  # "sfGFP ctrl" for the wild-type reporter control
    synthetase: SynthetaseRef | None
    reporters: list[WellReporterOut]


class PlateDetail(PlateOut):
    wells: list[PlateWellOut]


class PlasmidMapFeatureOut(BaseModel):
    id: int
    name: str | None
    type: str | None
    strand: int | None
    reading_frame: int | None
    segments: list[tuple[int, int]]  # (start, end) of each segment


class PlasmidMapPrimerOut(BaseModel):
    id: int
    name: str | None
    sequence: str
    description: str | None
    sites: list[tuple[int, int, int | None]]  # (start, end, strand)


class PlasmidMapOut(BaseModel):
    id: int
    path: str
    mtime: str | None
    topology: str | None
    bp: int
    properties: dict[str, str | None]
    synthetases: list[SynthetaseRef]  # whose sequence this map encodes
    reporters: list[SynthetaseRef]  # reporter plasmids drawn from it (id = reporter id, name = reporter name)


class PlasmidMapDetail(PlasmidMapOut):
    sequence: str
    features: list[PlasmidMapFeatureOut]
    primers: list[PlasmidMapPrimerOut]


# ─────────────────────────────────────────────────────────────────
# Runs (app data)
# ─────────────────────────────────────────────────────────────────


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    plate_id: int
    substrate_id: int | None
    condition_label: str
    run_date: str
    operator: str | None
    source_filename: str | None
    stored_filename: str | None
    path_length_cm_used: float | None
    wt_gfp_per_od600_1cm: float | None
    culture_volume_ul: float | None
    diluent_volume_ul: float | None
    dilution_factor: float | None
    ncaa_concentration_mm: float | None
    media: str
    incubation_time: str  # "16-32 h" or "32-54 h": how long the cultures expressed in the presence of the ncAA
    plate_reader: str  # "Spark" or "VarioSkan"
    notes: str | None = None  # e.g. "Not OD normalized: ..." for a VarioSkan run without absorbance
    baseline_run_id: int | None = None  # the no-ncAA run chosen to normalize against; none = the plate's most recent one
    imported_at: dt.datetime


class WellReadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    read_kind: str
    values: list[float | None]
    over_flags: list[bool]


class WellMeasurementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    well: str
    role: str
    control_label: str | None
    synthetase: SynthetaseRef | None
    gfp_mean_rfu: float | None
    gfp_sd_rfu: float | None
    od600_mean: float | None
    od600_sd: float | None
    od600_1cm: float | None
    gfp_per_od600_1cm: float | None
    relative_to_wt: float | None
    relative_to_no_ncaa: float | None  # relative_to_wt over the same well's value in the plate's most recent no-ncAA run
    relative_to_wt_minus_no_ncaa: float | None  # relative_to_wt minus the same well's value in that run
    gfp_partially_saturated: bool
    in_analysis_set: bool
    comment: str | None
    reads: list[WellReadOut]


class RunDetail(RunOut):
    measurements: list[WellMeasurementOut]


class RunUploadResult(BaseModel):
    run: RunOut
    wells_measured: int
    path_before_cm: float | None  # no path length (None, no rows) for a VarioSkan export
    path_after_cm: float | None
    path_used_by_row_cm: dict[str, float]  # per plate row (all equal unless path controls are limited to rows)
    wt_by_row: dict[str, float]  # the wild-type GFP/OD600 per plate row (all equal unless wt controls are limited to rows)
