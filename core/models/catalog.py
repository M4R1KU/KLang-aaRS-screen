"""References, synthetases (with mutations, sequence, groups and intended substrates) and substrates (ncAAs).

Every table here is read-only in the app, changed only with migrations. The tables around them
(scaffolds, plasmids, tRNAs, reporters, suppliers ...) is in ``core.models.master`` and ``core.models.plasmids``.
What the JSON does not store is derived here: the mutation string, ``is_wildtype``, the organism and oligomeric state
(through the parent scaffold).
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint, and_
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.db import Base

# ─────────────────────────────────────────────────────────────────
# References
# ─────────────────────────────────────────────────────────────────


class Reference(Base):
    __tablename__ = "reference"
    __table_args__ = (
        CheckConstraint(
            "citation_type IN ('paper', 'inventory', 'database', 'internal_doc', 'other')",
            name="ck_reference_citation_type",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    citation_type: Mapped[str] = mapped_column(nullable=False)
    citation_text: Mapped[str] = mapped_column(nullable=False)
    url_or_doi: Mapped[str | None]
    accession: Mapped[str | None]

    synthetase_links: Mapped[list["SynthetaseReference"]] = relationship(
        back_populates="reference", cascade="all, delete-orphan"
    )
    substrate_links: Mapped[list["SubstrateReference"]] = relationship(
        back_populates="reference", cascade="all, delete-orphan"
    )


# ─────────────────────────────────────────────────────────────────
# Synthetases (PylRS variants)
# ─────────────────────────────────────────────────────────────────


# Oligomeric state -> number of protein chains in the functional assembly.
OLIGOMERIC_STATES = {"monomer": 1, "dimer": 2, "trimer": 3, "tetramer": 4}


class Synthetase(Base):
    __tablename__ = "synthetase"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(nullable=False, unique=True)
    parent_scaffold_id: Mapped[int] = mapped_column(ForeignKey("parent_scaffold.id"), nullable=False)
    scaffold_variant: Mapped[str | None]
    lab_comments: Mapped[str | None]

    parent_scaffold: Mapped["ParentScaffold"] = relationship(back_populates="synthetases")
    aliases: Mapped[list["SynthetaseAlias"]] = relationship(
        back_populates="synthetase", cascade="all, delete-orphan", order_by="SynthetaseAlias.alias"
    )
    mutations: Mapped[list["SynthetaseMutation"]] = relationship(
        back_populates="synthetase", cascade="all, delete-orphan", order_by="SynthetaseMutation.position"
    )
    loop_replacements: Mapped[list["SynthetaseLoopReplacement"]] = relationship(
        back_populates="synthetase", cascade="all, delete-orphan", order_by="SynthetaseLoopReplacement.start"
    )
    derived_from_links: Mapped[list["SynthetaseDerivedFrom"]] = relationship(
        back_populates="synthetase",
        foreign_keys="SynthetaseDerivedFrom.synthetase_id",
        cascade="all, delete-orphan",
    )
    sequence: Mapped["SynthetaseSequence | None"] = relationship(
        back_populates="synthetase", cascade="all, delete-orphan", uselist=False
    )
    plasmids: Mapped[list["Plasmid"]] = relationship(back_populates="synthetase", cascade="all, delete-orphan")
    plasmid_map_links: Mapped[list["SynthetasePlasmidMap"]] = relationship(
        back_populates="synthetase", cascade="all, delete-orphan"
    )
    reference_links: Mapped[list["SynthetaseReference"]] = relationship(
        back_populates="synthetase", cascade="all, delete-orphan"
    )
    intended_substrate_links: Mapped[list["SynthetaseIntendedSubstrate"]] = relationship(
        back_populates="synthetase", cascade="all, delete-orphan"
    )
    group_memberships: Mapped[list["SynthetaseGroupMember"]] = relationship(
        back_populates="synthetase", cascade="all, delete-orphan"
    )
    plate_wells: Mapped[list["PlateWell"]] = relationship(back_populates="synthetase")

    # What describes the parent scaffold, not the variant: the organism and the oligomeric state.
    @property
    def organism(self) -> str | None:
        return self.parent_scaffold.organism

    @property
    def scaffold_name(self) -> str:
        return self.parent_scaffold.name

    @property
    def oligomeric_state(self) -> str:
        return self.parent_scaffold.oligomeric_state

    @property
    def alias_names(self) -> str:
        return ", ".join(a.alias for a in self.aliases)

    @property
    def mutation_string(self) -> str:
        """The mutations as the lab writes them: the designed ones by position (``M241F;A267S``), the background
        ones in parentheses (``(M40L)``), then loop swaps (``loop 225-239>GPGKGPAW``); ``wt`` without any."""
        designed = [m.label for m in self.mutations if m.is_designed]
        background = [f"({m.label})" for m in self.mutations if not m.is_designed]
        loops = [loop.label for loop in self.loop_replacements]
        return ";".join(designed + background + loops) or "wt"

    @hybrid_property
    def is_wildtype(self) -> bool:
        """No mutation and no loop swap, and a sequence (a synthetase without a sequence has unknown mutations)."""
        return not self.mutations and not self.loop_replacements and self.sequence is not None

    @is_wildtype.inplace.expression
    @classmethod
    def _is_wildtype_expression(cls):
        return and_(~cls.mutations.any(), ~cls.loop_replacements.any(), cls.sequence.has())


class SynthetaseAlias(Base):
    """Another name the lab sheets use for a synthetase."""

    __tablename__ = "synthetase_alias"

    synthetase_id: Mapped[int] = mapped_column(ForeignKey("synthetase.id", ondelete="CASCADE"), primary_key=True)
    alias: Mapped[str] = mapped_column(primary_key=True)

    synthetase: Mapped["Synthetase"] = relationship(back_populates="aliases")


class SynthetaseMutation(Base):
    """One mutated position of a synthetase (numbering of its parent scaffold); ``is_designed`` = 1 for the designed
    active-site mutations, 0 for background mutations."""

    __tablename__ = "synthetase_mutation"
    __table_args__ = (CheckConstraint("is_designed IN (0, 1)", name="ck_synthetase_mutation_is_designed"),)

    synthetase_id: Mapped[int] = mapped_column(ForeignKey("synthetase.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    wildtype_residue: Mapped[str | None]  # unknown for a few mutations of the lab sheets
    mutant_residue: Mapped[str] = mapped_column(nullable=False)
    is_designed: Mapped[int] = mapped_column(nullable=False)

    synthetase: Mapped["Synthetase"] = relationship(back_populates="mutations")

    @property
    def label(self) -> str:
        return f"{self.wildtype_residue or ''}{self.position}{self.mutant_residue}"


class SynthetaseLoopReplacement(Base):
    """A loop swap: residues ``start``..``end`` replaced by ``motif``."""

    __tablename__ = "synthetase_loop_replacement"

    synthetase_id: Mapped[int] = mapped_column(ForeignKey("synthetase.id", ondelete="CASCADE"), primary_key=True)
    start: Mapped[int] = mapped_column(primary_key=True)
    end: Mapped[int] = mapped_column(nullable=False)
    motif: Mapped[str] = mapped_column(nullable=False)

    synthetase: Mapped["Synthetase"] = relationship(back_populates="loop_replacements")

    @property
    def label(self) -> str:
        return f"loop {self.start}-{self.end}>{self.motif}"


class SynthetaseDerivedFrom(Base):
    """The synthetase was made from another synthetase of this table (lab comment "derived from X")."""

    __tablename__ = "synthetase_derived_from"
    __table_args__ = (
        CheckConstraint("synthetase_id != source_synthetase_id", name="ck_synthetase_derived_from_other"),
    )

    synthetase_id: Mapped[int] = mapped_column(ForeignKey("synthetase.id", ondelete="CASCADE"), primary_key=True)
    source_synthetase_id: Mapped[int] = mapped_column(
        ForeignKey("synthetase.id", ondelete="CASCADE"), primary_key=True
    )

    synthetase: Mapped["Synthetase"] = relationship(back_populates="derived_from_links", foreign_keys=[synthetase_id])
    source_synthetase: Mapped["Synthetase"] = relationship(foreign_keys=[source_synthetase_id])


class SynthetaseSequence(Base):
    """The protein sequence of a synthetase (one per synthetase; a synthetase without a row has an unknown sequence).
    ``origin``: built from the parent scaffold and the mutations (``parent``) or the ORF of a plasmid map (``plasmid_map``,
    which wins where both exist)."""

    __tablename__ = "synthetase_sequence"
    __table_args__ = (
        CheckConstraint("origin IN ('parent', 'plasmid_map')", name="ck_synthetase_sequence_origin"),
    )

    synthetase_id: Mapped[int] = mapped_column(ForeignKey("synthetase.id", ondelete="CASCADE"), primary_key=True)
    sequence: Mapped[str] = mapped_column(nullable=False)
    origin: Mapped[str] = mapped_column(nullable=False)
    plasmid_map_id: Mapped[int | None] = mapped_column(ForeignKey("plasmid_map.id"))

    synthetase: Mapped["Synthetase"] = relationship(back_populates="sequence")
    plasmid_map: Mapped["PlasmidMap | None"] = relationship()

    @property
    def length(self) -> int:
        return len(self.sequence)


class SynthetaseReference(Base):
    __tablename__ = "synthetase_reference"

    synthetase_id: Mapped[int] = mapped_column(
        ForeignKey("synthetase.id", ondelete="CASCADE"), primary_key=True
    )
    reference_id: Mapped[int] = mapped_column(
        ForeignKey("reference.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(primary_key=True)

    synthetase: Mapped["Synthetase"] = relationship(back_populates="reference_links")
    reference: Mapped["Reference"] = relationship(back_populates="synthetase_links")


class SynthetaseGroup(Base):
    """A group of synthetases: ``exact`` (identical protein sequence), ``active_site`` (same designed mutations) or
    ``lab_equivalent`` (called equal by the lab sheets, whatever the sequences say). A synthetase is in one group per kind."""

    __tablename__ = "synthetase_group"
    __table_args__ = (
        CheckConstraint("kind IN ('exact', 'active_site', 'lab_equivalent')", name="ck_synthetase_group_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(nullable=False)
    label: Mapped[str] = mapped_column(nullable=False)

    members: Mapped[list["SynthetaseGroupMember"]] = relationship(
        back_populates="group", cascade="all, delete-orphan"
    )


class SynthetaseGroupMember(Base):
    __tablename__ = "synthetase_group_member"
    __table_args__ = (
        CheckConstraint(
            "is_first_in_group IS NULL OR is_first_in_group IN (0, 1)", name="ck_synthetase_group_member_first"
        ),
        Index("idx_synthetase_group_member_group", "synthetase_group_id"),
    )

    synthetase_id: Mapped[int] = mapped_column(ForeignKey("synthetase.id", ondelete="CASCADE"), primary_key=True)
    synthetase_group_id: Mapped[int] = mapped_column(
        ForeignKey("synthetase_group.id", ondelete="CASCADE"), primary_key=True
    )
    # exact groups: 1 marks the first member (natural name order) that the others are duplicates of; NULL for other kinds
    is_first_in_group: Mapped[int | None]
    basis: Mapped[str | None]  # exact groups: lab-noted / detected

    synthetase: Mapped["Synthetase"] = relationship(back_populates="group_memberships")
    group: Mapped["SynthetaseGroup"] = relationship(back_populates="members")


# ─────────────────────────────────────────────────────────────────
# Substrates (ncAAs)
# ─────────────────────────────────────────────────────────────────


# What a substrate is derived from: the amino acid (or kind of molecule) its structure is built on. Changing the list needs a migration.
SUBSTRATE_PARENTS = (
    "lysine", "phenylalanine", "tyrosine", "tryptophan", "histidine", "cysteine", "methionine", "aspartate", "glutamate",
    "aliphatic",  # Gly/Ala/Val/Leu-type side chains without a ring or a heteroatom group (norvaline, allylglycine, ...)
    "arylalanine",  # an aromatic ring other than phenyl on the beta carbon (thienyl-, pyridyl-, azulenyl-alanine ...)
    "not_amino_acid",  # no alpha amino (or hydroxy / thiol) group: the benzylmalonic acids, 3-phenylpropanoic acid ...
)


class Substrate(Base):
    __tablename__ = "substrate"
    __table_args__ = (
        UniqueConstraint("full_name", name="uq_substrate_full_name"),
        CheckConstraint(
            "derived_from IS NULL OR derived_from IN (" + ", ".join(f"'{p}'" for p in SUBSTRATE_PARENTS) + ")",
            name="ck_substrate_derived_from",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    abbreviation: Mapped[str | None]
    full_name: Mapped[str] = mapped_column(nullable=False)
    cas_number: Mapped[str | None]
    smiles: Mapped[str | None]
    smiles_ncaa_amp: Mapped[str | None]  # ncAA-AMP (aminoacyl adenylate); filled by scripts/generate_ncaa_amp_smiles.py
    alpha_configuration: Mapped[str | None]
    derived_from: Mapped[str | None]  # the parent amino acid, one of SUBSTRATE_PARENTS; empty when it is not clear (panels, classes)
    molecular_weight: Mapped[float | None]
    structure_image_path: Mapped[str | None]
    pubchem_url: Mapped[str | None]

    aliases: Mapped[list["SubstrateAlias"]] = relationship(
        back_populates="substrate", cascade="all, delete-orphan", order_by="SubstrateAlias.alias"
    )
    cas_alternatives: Mapped[list["SubstrateCasAlternative"]] = relationship(
        back_populates="substrate", cascade="all, delete-orphan", order_by="SubstrateCasAlternative.cas_number"
    )
    supplier_offers: Mapped[list["SubstrateSupplierOffer"]] = relationship(
        back_populates="substrate", cascade="all, delete-orphan", order_by="SubstrateSupplierOffer.id"
    )
    inventory: Mapped["SubstrateInventory | None"] = relationship(
        back_populates="substrate", cascade="all, delete-orphan", uselist=False
    )
    system_references: Mapped[list["SubstratePylrsSystemReference"]] = relationship(
        back_populates="substrate", cascade="all, delete-orphan"
    )
    reference_links: Mapped[list["SubstrateReference"]] = relationship(
        back_populates="substrate", cascade="all, delete-orphan"
    )
    intended_synthetase_links: Mapped[list["SynthetaseIntendedSubstrate"]] = relationship(
        back_populates="substrate", cascade="all, delete-orphan"
    )
    runs: Mapped[list["Run"]] = relationship(back_populates="substrate")

    @property
    def alias_names(self) -> list[str]:
        return [a.alias for a in self.aliases]

    @property
    def label(self) -> str:
        return self.abbreviation or self.full_name

    @property
    def first_offer(self) -> "SubstrateSupplierOffer | None":
        """The first supplier offer (the one lists show)."""
        return self.supplier_offers[0] if self.supplier_offers else None


class SubstrateReference(Base):
    """A publication about the substrate."""

    __tablename__ = "substrate_reference"

    substrate_id: Mapped[int] = mapped_column(
        ForeignKey("substrate.id", ondelete="CASCADE"), primary_key=True
    )
    reference_id: Mapped[int] = mapped_column(
        ForeignKey("reference.id", ondelete="CASCADE"), primary_key=True
    )

    substrate: Mapped["Substrate"] = relationship(back_populates="reference_links")
    reference: Mapped["Reference"] = relationship(back_populates="substrate_links")


class SynthetaseIntendedSubstrate(Base):
    """One source of evidence that a substrate is meant for / works with a synthetase. A (synthetase, substrate)
    pair can have several rows (different bases); the papers behind a row are ``references``."""

    __tablename__ = "synthetase_intended_substrate"
    __table_args__ = (
        Index("idx_intended_substrate_synthetase", "synthetase_id"),
        Index("idx_intended_substrate_substrate", "substrate_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    synthetase_id: Mapped[int] = mapped_column(ForeignKey("synthetase.id", ondelete="CASCADE"), nullable=False)
    substrate_id: Mapped[int] = mapped_column(ForeignKey("substrate.id", ondelete="CASCADE"), nullable=False)
    basis: Mapped[str | None]  # published_explicit, literature_curated, previous_database_link, lab_sheet_hint, ...
    confidence: Mapped[str | None]
    mutation_check: Mapped[str | None]
    evidence: Mapped[str | None]

    synthetase: Mapped["Synthetase"] = relationship(back_populates="intended_substrate_links")
    substrate: Mapped["Substrate"] = relationship(back_populates="intended_synthetase_links")
    reference_links: Mapped[list["SynthetaseIntendedSubstrateReference"]] = relationship(
        back_populates="intended_substrate", cascade="all, delete-orphan"
    )


class SynthetaseIntendedSubstrateReference(Base):
    __tablename__ = "synthetase_intended_substrate_reference"

    synthetase_intended_substrate_id: Mapped[int] = mapped_column(
        ForeignKey("synthetase_intended_substrate.id", ondelete="CASCADE"), primary_key=True
    )
    reference_id: Mapped[int] = mapped_column(ForeignKey("reference.id", ondelete="CASCADE"), primary_key=True)

    intended_substrate: Mapped["SynthetaseIntendedSubstrate"] = relationship(back_populates="reference_links")
    reference: Mapped["Reference"] = relationship()


class SynthetaseSubstrateActivity(Base):
    """A literature call on a (synthetase, substrate) pair: the paper says the substrate is incorporated (active) or is not (inactive) with this synthetase.
    One row per call and paper (a pair can have several, also with different outcomes). ``relative_activity`` and ``metric`` are the number the paper gives
    where there is one; the metrics differ from paper to paper and are not comparable. Our own plate measurements are in ``well_measurement``, not here."""

    __tablename__ = "synthetase_substrate_activity"
    __table_args__ = (
        CheckConstraint("outcome IN ('active', 'inactive')", name="ck_synthetase_substrate_activity_outcome"),
        Index("idx_synthetase_substrate_activity_synthetase", "synthetase_id"),
        Index("idx_synthetase_substrate_activity_substrate", "substrate_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    synthetase_id: Mapped[int] = mapped_column(ForeignKey("synthetase.id", ondelete="CASCADE"), nullable=False)
    substrate_id: Mapped[int] = mapped_column(ForeignKey("substrate.id", ondelete="CASCADE"), nullable=False)
    outcome: Mapped[str] = mapped_column(nullable=False)  # active / inactive
    reference_id: Mapped[int] = mapped_column(ForeignKey("reference.id", ondelete="CASCADE"), nullable=False)
    relative_activity: Mapped[float | None]
    metric: Mapped[str | None]  # what relative_activity is (log10 fluorescence, fold change over background, ...)
    units: Mapped[str | None]
    temperature_c: Mapped[float | None]
    source: Mapped[str | None]  # where the row was taken from (a catalogue, a figure of the paper)

    synthetase: Mapped["Synthetase"] = relationship()
    substrate: Mapped["Substrate"] = relationship()
    reference: Mapped["Reference"] = relationship()
    measurements: Mapped[list["SynthetaseSubstrateActivityMeasurement"]] = relationship(back_populates="activity", cascade="all, delete-orphan")


class SynthetaseSubstrateActivityMeasurement(Base):
    """A structured measurement behind an activity call (a figure value with its metric, units, range and how it was normalized)."""

    __tablename__ = "synthetase_substrate_activity_measurement"
    __table_args__ = (Index("idx_activity_measurement_activity", "activity_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    activity_id: Mapped[int] = mapped_column(ForeignKey("synthetase_substrate_activity.id", ondelete="CASCADE"), nullable=False)
    metric_name: Mapped[str | None]
    value: Mapped[float | None]
    lower_value: Mapped[float | None]
    upper_value: Mapped[float | None]
    units: Mapped[str | None]
    assay_type: Mapped[str | None]
    assay_readout: Mapped[str | None]
    normalization_type: Mapped[str | None]
    normalization_reference: Mapped[str | None]
    figure_label: Mapped[str | None]
    is_approximate: Mapped[int | None]
    notes: Mapped[str | None]

    activity: Mapped["SynthetaseSubstrateActivity"] = relationship(back_populates="measurements")
