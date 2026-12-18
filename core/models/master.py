"""Parent scaffolds, tRNAs and reporter plasmids (with the reporters of the plate
wells), and the names, suppliers, inventory and literature of a substrate. Read-only in the app, except the app-owned
columns of a well (``core.models.plates``). Synthetases, substrates, references and
groups are in ``core.models.catalog``, the plasmid maps in ``core.models.plasmids``.

Every property sits on the entity it describes; something used in several places is one row that is linked.
"""

from __future__ import annotations


from sqlalchemy import CheckConstraint, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.db import Base

# ─────────────────────────────────────────────────────────────────
# Parent scaffolds, tRNAs, reporter plasmids
# ─────────────────────────────────────────────────────────────────


class ParentScaffold(Base):
    """The parent enzyme a synthetase is derived from (a PylRS of one organism, a TyrRS, a chimera).
    The organism and the oligomeric state (number of protein chains of the functional assembly) belong here."""

    __tablename__ = "parent_scaffold"
    __table_args__ = (
        CheckConstraint(
            "oligomeric_state IN ('monomer', 'dimer', 'trimer', 'tetramer')",
            name="ck_parent_scaffold_oligomeric_state",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(nullable=False)
    organism: Mapped[str | None]
    oligomeric_state: Mapped[str] = mapped_column(nullable=False)
    sequence_source: Mapped[str | None]  # UniProt id, PDB chain, lab map or chimera definition

    synthetases: Mapped[list["Synthetase"]] = relationship(back_populates="parent_scaffold")
    reference_links: Mapped[list["ParentScaffoldReference"]] = relationship(
        back_populates="parent_scaffold", cascade="all, delete-orphan"
    )
    trna_links: Mapped[list["ParentScaffoldTrna"]] = relationship(
        back_populates="parent_scaffold", cascade="all, delete-orphan"
    )


class ParentScaffoldReference(Base):
    """Where the parent sequence comes from (UniProt, PDB ...)."""

    __tablename__ = "parent_scaffold_reference"

    parent_scaffold_id: Mapped[int] = mapped_column(
        ForeignKey("parent_scaffold.id", ondelete="CASCADE"), primary_key=True
    )
    reference_id: Mapped[int] = mapped_column(ForeignKey("reference.id", ondelete="CASCADE"), primary_key=True)

    parent_scaffold: Mapped["ParentScaffold"] = relationship(back_populates="reference_links")
    reference: Mapped["Reference"] = relationship()


class ParentScaffoldTrna(Base):
    """The tRNA a parent scaffold is used with. Synthetases screened on plates get theirs from the primary reporter of their wells
    (core/prediction/trna.py); a synthetase that was never on a plate (the ones taken over from the aaRS ML database) gets the tRNA of its scaffold.
    A scaffold can have several; the smallest tRNA id is used."""

    __tablename__ = "parent_scaffold_trna"

    parent_scaffold_id: Mapped[int] = mapped_column(ForeignKey("parent_scaffold.id", ondelete="CASCADE"), primary_key=True)
    trna_id: Mapped[int] = mapped_column(ForeignKey("trna.id", ondelete="CASCADE"), primary_key=True)
    basis: Mapped[str | None]  # where the pairing comes from (plate reporters; the old database's tRNA label and how close the tRNA is)

    parent_scaffold: Mapped["ParentScaffold"] = relationship(back_populates="trna_links")
    trna: Mapped["Trna"] = relationship()


class Trna(Base):
    """A tRNA sequence (RNA, 5'->3'), carried by reporter plasmids."""

    __tablename__ = "trna"

    id: Mapped[int] = mapped_column(primary_key=True)
    sequence: Mapped[str] = mapped_column(nullable=False)
    lab_class: Mapped[str | None]  # Mb / Ma / Mj / G1 (the tRNAs of the reporter plasmids; the ones of the scaffolds taken over from the ML database have none)
    name: Mapped[str | None]  # 'tRNA-Tyr(GUA)'; empty for the four lab tRNAs (their lab_class names them)
    organism: Mapped[str | None]  # the organism the tRNA comes from
    source: Mapped[str | None]  # where the sequence comes from (genome accession and loci, or the paper)


class ReporterPlasmid(Base):
    """A reporter plasmid of the screen (carries the tRNA of the synthetases that are screened with it)."""

    __tablename__ = "reporter_plasmid"
    __table_args__ = (
        CheckConstraint("trna_verified IS NULL OR trna_verified IN (0, 1)", name="ck_reporter_plasmid_trna_verified"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(nullable=False)
    plasmid_list_id: Mapped[str | None]
    description: Mapped[str | None]
    plasmid_map_id: Mapped[int | None] = mapped_column(ForeignKey("plasmid_map.id"))
    map_confidence: Mapped[str | None]
    trna_id: Mapped[int | None] = mapped_column(ForeignKey("trna.id"))
    trna_feature_name: Mapped[str | None]
    trna_verified: Mapped[int | None]  # 1 = the tRNA was compared with the Mb / Ma PylT of the synthetase maps
    notes: Mapped[str | None]

    aliases: Mapped[list["ReporterPlasmidAlias"]] = relationship(
        back_populates="reporter_plasmid", cascade="all, delete-orphan", order_by="ReporterPlasmidAlias.alias"
    )
    plasmid_map: Mapped["PlasmidMap | None"] = relationship()
    trna: Mapped["Trna | None"] = relationship()


class ReporterPlasmidAlias(Base):
    __tablename__ = "reporter_plasmid_alias"

    reporter_plasmid_id: Mapped[int] = mapped_column(
        ForeignKey("reporter_plasmid.id", ondelete="CASCADE"), primary_key=True
    )
    alias: Mapped[str] = mapped_column(primary_key=True)

    reporter_plasmid: Mapped["ReporterPlasmid"] = relationship(back_populates="aliases")


class PlateWellReporter(Base):
    """The reporter plasmid of slot 1 / 2 of the cryostock sheet in a plate well; slot 2 is the primary reporter."""

    __tablename__ = "plate_well_reporter"
    __table_args__ = (CheckConstraint("is_primary IN (0, 1)", name="ck_plate_well_reporter_is_primary"),)

    plate_well_id: Mapped[int] = mapped_column(ForeignKey("plate_well.id", ondelete="CASCADE"), primary_key=True)
    slot: Mapped[int] = mapped_column(primary_key=True)
    reporter_plasmid_id: Mapped[int] = mapped_column(ForeignKey("reporter_plasmid.id"), nullable=False)
    is_primary: Mapped[int] = mapped_column(nullable=False)

    plate_well: Mapped["PlateWell"] = relationship(back_populates="reporters")
    reporter_plasmid: Mapped["ReporterPlasmid"] = relationship()


class PlateWellReporterBox(Base):
    """The storage box of the reporter strain (host strain K12 / DH10b) of a well's reporter slot."""

    __tablename__ = "plate_well_reporter_box"

    plate_well_id: Mapped[int] = mapped_column(ForeignKey("plate_well.id", ondelete="CASCADE"), primary_key=True)
    slot: Mapped[int] = mapped_column(primary_key=True)
    host_strain: Mapped[str] = mapped_column(primary_key=True)
    box: Mapped[str | None]

    plate_well: Mapped["PlateWell"] = relationship(back_populates="reporter_boxes")


# ─────────────────────────────────────────────────────────────────
# Substrates: names, suppliers, inventory, stock, literature
# ─────────────────────────────────────────────────────────────────


class SubstrateAlias(Base):
    """Another name of a compound; the run importer matches folder names against the abbreviation and these."""

    __tablename__ = "substrate_alias"

    substrate_id: Mapped[int] = mapped_column(ForeignKey("substrate.id", ondelete="CASCADE"), primary_key=True)
    alias: Mapped[str] = mapped_column(primary_key=True)

    substrate: Mapped["Substrate"] = relationship(back_populates="aliases")


class SubstrateCasAlternative(Base):
    """CAS numbers other than ``substrate.cas_number`` that were found."""

    __tablename__ = "substrate_cas_alternative"

    substrate_id: Mapped[int] = mapped_column(ForeignKey("substrate.id", ondelete="CASCADE"), primary_key=True)
    cas_number: Mapped[str] = mapped_column(primary_key=True)

    substrate: Mapped["Substrate"] = relationship(back_populates="cas_alternatives")


class SubstrateSupplierOffer(Base):
    """One offer of a vendor for a substrate (catalogue number, pack size, price)."""

    __tablename__ = "substrate_supplier_offer"
    __table_args__ = (Index("idx_substrate_supplier_offer_substrate", "substrate_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    substrate_id: Mapped[int] = mapped_column(ForeignKey("substrate.id", ondelete="CASCADE"), nullable=False)
    vendor: Mapped[str | None]
    vendor_catalogue_number: Mapped[str | None]
    pack_size_mg: Mapped[float | None]
    price_chf_per_g: Mapped[float | None]
    vendor_url: Mapped[str | None]

    substrate: Mapped["Substrate"] = relationship(back_populates="supplier_offers")

    @property
    def price_chf_for_pack(self) -> float | None:
        """Price of a full pack, computed from the price per g; None if either value is missing."""
        if self.price_chf_per_g is None or self.pack_size_mg is None:
            return None
        return round(self.price_chf_per_g * self.pack_size_mg / 1000, 2)


class SubstrateInventory(Base):
    """The lab's inventory check of a substrate."""

    __tablename__ = "substrate_inventory"

    substrate_id: Mapped[int] = mapped_column(ForeignKey("substrate.id", ondelete="CASCADE"), primary_key=True)
    ordering_tier: Mapped[str | None]
    stock_location_text: Mapped[str | None]
    inventory_match_result: Mapped[str | None]
    inventory_match_basis: Mapped[str | None]
    inventory_source: Mapped[str | None]

    substrate: Mapped["Substrate"] = relationship(back_populates="inventory")


class SubstratePylrsSystemReference(Base):
    """The published PylRS system of a paper that used the substrate (system, concentration, side effects)."""

    __tablename__ = "substrate_pylrs_system_reference"

    substrate_id: Mapped[int] = mapped_column(ForeignKey("substrate.id", ondelete="CASCADE"), primary_key=True)
    reference_id: Mapped[int] = mapped_column(ForeignKey("reference.id", ondelete="CASCADE"), primary_key=True)
    system: Mapped[str | None]
    used_concentration: Mapped[str | None]
    side_effects: Mapped[str | None]

    substrate: Mapped["Substrate"] = relationship(back_populates="system_references")
    reference: Mapped["Reference"] = relationship()
