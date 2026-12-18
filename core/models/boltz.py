"""The boltz_* tables: Boltz-2 predictions (campaign, MSA, job, chain, prediction, structure, affinity, pair summary)
and the metrics calculated from the structures (core.boltz.metrics)."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.db import Base

# ─────────────────────────────────────────────────────────────────
# Boltz-2 predictions
# ─────────────────────────────────────────────────────────────────


class BoltzCampaign(Base):
    """One batch of Boltz jobs: an Euler campaign (one creator run / manifest),
    or the locally run predictions ('local')."""

    __tablename__ = "boltz_campaign"
    __table_args__ = (
        CheckConstraint("source IN ('euler', 'local')", name="ck_boltz_campaign_source"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(nullable=False, unique=True)
    source: Mapped[str] = mapped_column(nullable=False)
    settings: Mapped[dict | None] = mapped_column(JSON)  # selector, predictions per pair, sampling steps, ...
    boltz_version: Mapped[str | None]
    created_at: Mapped[dt.datetime | None]  # when the jobs were made (manifest)
    imported_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    notes: Mapped[str | None]

    jobs: Mapped[list["BoltzJob"]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan"
    )


class BoltzInputSequence(Base):
    """A sequence a Boltz job was run with: a protein sequence of a synthetase or the tRNA (RNA). This is the provenance of
    the job: a synthetase can get another sequence or a reporter another tRNA, and the job keeps what it ran with.
    ``BoltzJob.outdated_reason`` records where a job no longer matched the synthetase."""

    __tablename__ = "boltz_input_sequence"
    __table_args__ = (
        CheckConstraint("kind IN ('protein', 'rna')", name="ck_boltz_input_sequence_kind"),
        UniqueConstraint("kind", "sequence", name="uq_boltz_input_sequence"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(nullable=False)
    sequence: Mapped[str] = mapped_column(nullable=False)
    sequence_key: Mapped[str | None]  # protein: the hash that names the cached MSA file (core.prediction.msa)

    @property
    def length(self) -> int:
        return len(self.sequence)


class BoltzMsa(Base):
    """A cached MSA of a protein sequence (the files in the MSA cache, named by a hash of the sequence)."""

    __tablename__ = "boltz_msa"

    id: Mapped[int] = mapped_column(primary_key=True)
    input_sequence_id: Mapped[int | None] = mapped_column(ForeignKey("boltz_input_sequence.id"))
    sequence_key: Mapped[str] = mapped_column(nullable=False, unique=True)  # the cache's hash of the sequence
    file_sha256: Mapped[str | None]
    n_alignments: Mapped[int | None]
    source: Mapped[str | None]  # e.g. colabfold-server
    file_path: Mapped[str | None]
    created_at: Mapped[dt.datetime | None]

    input_sequence: Mapped["BoltzInputSequence | None"] = relationship()
    jobs: Mapped[list["BoltzJob"]] = relationship(back_populates="msa")


class BoltzJob(Base):
    """The exact conditions of one Boltz job: a synthetase / substrate pair in one
    substrate form and oligomeric state, with the seeds of its predictions. A job can also have **no substrate** (the synthetase and its
    tRNA alone): then ``substrate_form`` is "none" and ``substrate_id`` / ``ligand_smiles`` are NULL (``ck_boltz_job_no_substrate``)."""

    __tablename__ = "boltz_job"
    __table_args__ = (
        UniqueConstraint("campaign_id", "job_name", name="uq_boltz_job_name"),
        CheckConstraint("substrate_form IN ('free', 'amp', 'none')", name="ck_boltz_job_substrate_form"),
        CheckConstraint("(substrate_form = 'none') = (substrate_id IS NULL)", name="ck_boltz_job_no_substrate"),
        CheckConstraint(
            "oligomeric_state IN ('monomer', 'dimer', 'trimer', 'tetramer')",
            name="ck_boltz_job_oligomeric_state",
        ),
        CheckConstraint(
            "msa_mode IN ('cached', 'server', 'single-sequence')", name="ck_boltz_job_msa_mode"
        ),
        CheckConstraint("use_potentials IN (0, 1)", name="ck_boltz_job_use_potentials"),
        Index("idx_boltz_job_synthetase", "synthetase_id"),
        Index("idx_boltz_job_substrate", "substrate_id"),
        Index(
            "idx_boltz_job_pair",
            "synthetase_id",
            "substrate_id",
            "substrate_form",
            "oligomeric_state",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("boltz_campaign.id", ondelete="CASCADE"), nullable=False
    )
    job_name: Mapped[str] = mapped_column(nullable=False)  # the job / run folder name
    synthetase_id: Mapped[int] = mapped_column(ForeignKey("synthetase.id"), nullable=False)
    substrate_id: Mapped[int | None] = mapped_column(ForeignKey("substrate.id"))  # NULL: a job without any substrate (substrate_form "none")
    protein_sequence_id: Mapped[int] = mapped_column(ForeignKey("boltz_input_sequence.id"), nullable=False)
    trna_sequence_id: Mapped[int] = mapped_column(ForeignKey("boltz_input_sequence.id"), nullable=False)
    msa_id: Mapped[int | None] = mapped_column(ForeignKey("boltz_msa.id"))
    substrate_form: Mapped[str] = mapped_column(nullable=False)
    oligomeric_state: Mapped[str] = mapped_column(nullable=False)  # the state that was predicted
    oligomeric_state_recorded: Mapped[str | None]  # the synthetase's recorded state at that time
    ligand_smiles: Mapped[str | None]  # snapshot: substrate.smiles may change later
    ligand_smiles_by_chain: Mapped[dict | None] = mapped_column(JSON)
    msa_mode: Mapped[str] = mapped_column(nullable=False)
    sampling_steps: Mapped[int | None]
    diffusion_samples: Mapped[int | None]
    use_potentials: Mapped[int] = mapped_column(default=0, server_default="0")
    boltz_args: Mapped[list | None] = mapped_column(JSON)
    seeds: Mapped[list | None] = mapped_column(JSON)  # the planned seeds (none for the old local runs)
    input_yaml: Mapped[str | None]
    conditions: Mapped[dict | None] = mapped_column(JSON)  # the full run.json
    selection_reason: Mapped[str | None]
    # Why the job no longer matches the synthetase (its protein sequence or tRNA differs from the synthetase's now);
    # NULL = current. Worked out once (2026-11-06; not recalculated since). Its predictions are kept,
    # the dashboard can leave them out and the pair counts as having no job.
    outdated_reason: Mapped[str | None]
    imported_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())

    campaign: Mapped["BoltzCampaign"] = relationship(back_populates="jobs")
    synthetase: Mapped["Synthetase"] = relationship()
    substrate: Mapped["Substrate | None"] = relationship()
    protein_sequence: Mapped["BoltzInputSequence"] = relationship(foreign_keys=[protein_sequence_id])
    trna_sequence: Mapped["BoltzInputSequence"] = relationship(foreign_keys=[trna_sequence_id])
    msa: Mapped["BoltzMsa | None"] = relationship(back_populates="jobs")
    chains: Mapped[list["BoltzChain"]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    predictions: Mapped[list["BoltzPrediction"]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )


class BoltzChain(Base):
    """What a chain id of a job's results stands for (needed to read chains_ptm /
    pair_chains_iptm)."""

    __tablename__ = "boltz_chain"
    __table_args__ = (
        UniqueConstraint("job_id", "chain_id", name="uq_boltz_chain"),
        CheckConstraint(
            "role IN ('protein', 'trna', 'atp', 'mg', 'substrate')", name="ck_boltz_chain_role"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("boltz_job.id", ondelete="CASCADE"), nullable=False
    )
    chain_id: Mapped[str] = mapped_column(nullable=False)
    role: Mapped[str] = mapped_column(nullable=False)
    protomer_index: Mapped[int | None]  # 0-based; the protomer an ATP / Mg / substrate belongs to

    job: Mapped["BoltzJob"] = relationship(back_populates="chains")


class BoltzPrediction(Base):
    """One finished prediction (one seed) of a job, with how it was run. Only
    finished predictions are stored, not failed attempts."""

    __tablename__ = "boltz_prediction"
    __table_args__ = (UniqueConstraint("job_id", "seed", name="uq_boltz_prediction_seed"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("boltz_job.id", ondelete="CASCADE"), nullable=False
    )
    seed: Mapped[int | None]  # none for the old local runs (no explicit seed)
    started_at: Mapped[dt.datetime | None]
    finished_at: Mapped[dt.datetime | None]
    duration_s: Mapped[float | None]
    msa_used: Mapped[str | None]
    command: Mapped[list | None] = mapped_column(JSON)
    slurm_job_id: Mapped[str | None]
    slurm_node: Mapped[str | None]
    slurm_partition: Mapped[str | None]
    host: Mapped[str | None]
    source_dir: Mapped[str | None]  # where it was imported from
    imported_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())

    job: Mapped["BoltzJob"] = relationship(back_populates="predictions")
    structures: Mapped[list["BoltzStructure"]] = relationship(
        back_populates="prediction", cascade="all, delete-orphan"
    )


class BoltzStructure(Base):
    """One predicted model with its confidence scores. The structure file is not in
    the database: structure_path is relative to the structure store (data/boltz_structures/)."""

    __tablename__ = "boltz_structure"
    __table_args__ = (
        UniqueConstraint("prediction_id", "model_index", name="uq_boltz_structure_model"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(
        ForeignKey("boltz_prediction.id", ondelete="CASCADE"), nullable=False
    )
    model_index: Mapped[int] = mapped_column(default=0, server_default="0")
    confidence_score: Mapped[float | None]
    ptm: Mapped[float | None]
    iptm: Mapped[float | None]
    ligand_iptm: Mapped[float | None]
    protein_iptm: Mapped[float | None]
    complex_plddt: Mapped[float | None]
    complex_iplddt: Mapped[float | None]
    complex_pde: Mapped[float | None]
    complex_ipde: Mapped[float | None]
    chains_ptm: Mapped[dict | None] = mapped_column(JSON)  # {chain id: value}
    pair_chains_iptm: Mapped[dict | None] = mapped_column(JSON)  # {chain id: {chain id: value}}
    structure_path: Mapped[str] = mapped_column(nullable=False)  # gzipped .cif, relative to the structure store
    structure_sha256: Mapped[str] = mapped_column(nullable=False)  # of the uncompressed .cif
    size_bytes: Mapped[int | None]  # of the uncompressed .cif

    prediction: Mapped["BoltzPrediction"] = relationship(back_populates="structures")
    affinity: Mapped["BoltzAffinity | None"] = relationship(
        back_populates="structure", cascade="all, delete-orphan", uselist=False
    )


class BoltzAffinity(Base):
    """Boltz-2 affinity of the binder ligand of a structure (only for inputs that asked
    for it). affinity_pred_value is log10(IC50) with IC50 in uM."""

    __tablename__ = "boltz_affinity"

    id: Mapped[int] = mapped_column(primary_key=True)
    structure_id: Mapped[int] = mapped_column(
        ForeignKey("boltz_structure.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    binder_chain_id: Mapped[str | None]
    affinity_pred_value: Mapped[float | None]
    affinity_probability_binary: Mapped[float | None]
    affinity_pred_value1: Mapped[float | None]
    affinity_probability_binary1: Mapped[float | None]
    affinity_pred_value2: Mapped[float | None]
    affinity_probability_binary2: Mapped[float | None]

    structure: Mapped["BoltzStructure"] = relationship(back_populates="affinity")


class BoltzPairSummary(Base):
    """Derived, rebuildable cache (like boltz_pair_metric): the predictions of one synthetase / substrate
    pair in one campaign, one substrate form and one oligomeric state, summarised over their seeds.
    Each prediction counts once, with its top-ranked model (model_index 0). Rebuilt by
    core.boltz.summary.rebuild_pair_summary after every import.

    The row has no key of its own: the predictions it summarises are listed in boltz_pair_summary_prediction, and the
    campaign, synthetase, substrate, substrate form and oligomeric state of the pair are those of the jobs of these
    predictions (core.boltz.pair_keys)."""

    __tablename__ = "boltz_pair_summary"

    id: Mapped[int] = mapped_column(primary_key=True)
    n_predictions: Mapped[int] = mapped_column(nullable=False)  # = the number of rows in boltz_pair_summary_prediction
    best_structure_id: Mapped[int | None] = mapped_column(
        ForeignKey("boltz_structure.id", ondelete="SET NULL")
    )  # the prediction with the highest confidence_score
    confidence_score_mean: Mapped[float | None]
    confidence_score_sd: Mapped[float | None]
    iptm_mean: Mapped[float | None]
    iptm_sd: Mapped[float | None]
    ligand_iptm_mean: Mapped[float | None]
    ligand_iptm_sd: Mapped[float | None]
    complex_plddt_mean: Mapped[float | None]
    complex_plddt_sd: Mapped[float | None]
    n_affinity: Mapped[int] = mapped_column(default=0, server_default="0")
    affinity_pred_value_mean: Mapped[float | None]  # log10(IC50), IC50 in uM
    affinity_pred_value_sd: Mapped[float | None]
    affinity_probability_binary_mean: Mapped[float | None]
    computed_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())

    best_structure: Mapped["BoltzStructure | None"] = relationship()
    predictions: Mapped[list["BoltzPairSummaryPrediction"]] = relationship(
        back_populates="pair_summary", cascade="all, delete-orphan", passive_deletes=True
    )


class BoltzPairSummaryPrediction(Base):
    """The predictions a boltz_pair_summary row summarises. A prediction is in at most one summary row; the rows of a
    deleted prediction or summary go with it."""

    __tablename__ = "boltz_pair_summary_prediction"
    __table_args__ = (UniqueConstraint("prediction_id", name="uq_boltz_pair_summary_prediction_prediction"),)

    pair_summary_id: Mapped[int] = mapped_column(
        ForeignKey("boltz_pair_summary.id", ondelete="CASCADE"), primary_key=True
    )
    prediction_id: Mapped[int] = mapped_column(
        ForeignKey("boltz_prediction.id", ondelete="CASCADE"), primary_key=True
    )

    pair_summary: Mapped["BoltzPairSummary"] = relationship(back_populates="predictions")
    prediction: Mapped["BoltzPrediction"] = relationship()


class BoltzMetric(Base):
    """Definition of a metric calculated from the Boltz structures (see the package core.boltz.metrics, the registry
    in code). `level` 'structure': one value per structure, stored in boltz_structure_metric only (a summary per pair
    is a query over it); 'pair': calculated for a whole pair of predictions (e.g. the RMSD between its
    seeds) and stored in boltz_pair_metric only. `version` is the version of the method that made the
    stored values; a newer method recomputes them."""

    __tablename__ = "boltz_metric"
    __table_args__ = (CheckConstraint("level IN ('structure', 'pair')", name="ck_boltz_metric_level"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(nullable=False, unique=True)
    description: Mapped[str | None]
    unit: Mapped[str | None]
    level: Mapped[str] = mapped_column(nullable=False)
    version: Mapped[int] = mapped_column(default=1, server_default="1")
    parameters: Mapped[dict | None] = mapped_column(JSON)  # e.g. the distance cutoff
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class BoltzStructureMetric(Base):
    """The value of a metric for one structure (the top-ranked model of a prediction)."""

    __tablename__ = "boltz_structure_metric"
    __table_args__ = (
        UniqueConstraint("structure_id", "metric_id", name="uq_boltz_structure_metric"),
        Index("idx_boltz_structure_metric_metric", "metric_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    structure_id: Mapped[int] = mapped_column(
        ForeignKey("boltz_structure.id", ondelete="CASCADE"), nullable=False
    )
    metric_id: Mapped[int] = mapped_column(
        ForeignKey("boltz_metric.id", ondelete="CASCADE"), nullable=False
    )
    value: Mapped[float] = mapped_column(nullable=False)
    detail: Mapped[dict | None] = mapped_column(JSON)  # e.g. the residues behind a count
    computed_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())

    structure: Mapped["BoltzStructure"] = relationship()
    metric: Mapped["BoltzMetric"] = relationship()


class BoltzPairMetric(Base):
    """The values of a pair-level metric (boltz_metric.level 'pair') for the predictions of one synthetase / substrate pair (e.g. the RMSD
    between each two of its seeds): n, mean, SD, min and max of the values the method calculated. Only pair-level metrics have rows here;
    the values of a structure-level metric are in boltz_structure_metric. Rebuildable cache.

    The row has no key of its own: the structures (the top-ranked model of each prediction) the values were calculated from are listed in
    boltz_pair_metric_structure, and the campaign, synthetase, substrate, substrate form and oligomeric state of the pair are those of
    their jobs. The row is current while its structures are exactly those the pair has now (`n_predictions` is their number when it was made)."""

    __tablename__ = "boltz_pair_metric"
    __table_args__ = (
        UniqueConstraint("id", "metric_id", name="uq_boltz_pair_metric_id_metric"),  # the target of the foreign key of boltz_pair_metric_structure
        Index("idx_boltz_pair_metric_metric", "metric_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    metric_id: Mapped[int] = mapped_column(
        ForeignKey("boltz_metric.id", ondelete="CASCADE"), nullable=False
    )
    n_predictions: Mapped[int] = mapped_column(nullable=False)  # = the number of rows in boltz_pair_metric_structure
    n: Mapped[int] = mapped_column(nullable=False)  # number of values the statistics are over
    mean: Mapped[float] = mapped_column(nullable=False)
    sd: Mapped[float | None]  # sample SD; empty for a single value
    value_min: Mapped[float] = mapped_column(nullable=False)
    value_max: Mapped[float] = mapped_column(nullable=False)
    computed_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())

    metric: Mapped["BoltzMetric"] = relationship()
    structures: Mapped[list["BoltzPairMetricStructure"]] = relationship(
        back_populates="pair_metric", cascade="all, delete-orphan", passive_deletes=True
    )


class BoltzPairMetricStructure(Base):
    """The structures a boltz_pair_metric row was calculated from. `metric_id` repeats the metric of the row (a foreign key to both
    columns) so that a structure can be in only one row per metric, as a pair only has one value set per metric. The rows of a deleted
    structure or pair row go with it."""

    __tablename__ = "boltz_pair_metric_structure"
    __table_args__ = (
        ForeignKeyConstraint(
            ["pair_metric_id", "metric_id"], ["boltz_pair_metric.id", "boltz_pair_metric.metric_id"],
            ondelete="CASCADE", name="fk_boltz_pair_metric_structure_pair_metric",
        ),
        UniqueConstraint("structure_id", "metric_id", name="uq_boltz_pair_metric_structure_structure_metric"),
    )

    pair_metric_id: Mapped[int] = mapped_column(primary_key=True)
    structure_id: Mapped[int] = mapped_column(
        ForeignKey("boltz_structure.id", ondelete="CASCADE"), primary_key=True
    )
    metric_id: Mapped[int] = mapped_column(nullable=False)

    pair_metric: Mapped["BoltzPairMetric"] = relationship(back_populates="structures", foreign_keys=[pair_metric_id, metric_id])
    structure: Mapped["BoltzStructure"] = relationship()
