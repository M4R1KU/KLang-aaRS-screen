"""Plasmid maps (SnapGene / GenBank files on the group drive, with their annotated features and primers) and the
plasmids of the synthetases. Read-only in the app."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.db import Base


class PlasmidMap(Base):
    """A map file; one row however many synthetases or reporters use it. ``sequence`` is its DNA."""

    __tablename__ = "plasmid_map"

    id: Mapped[int] = mapped_column(primary_key=True)
    path: Mapped[str] = mapped_column(nullable=False)
    mtime: Mapped[str | None]
    topology: Mapped[str | None]  # circular / linear
    sequence: Mapped[str] = mapped_column(nullable=False)

    properties: Mapped[list["PlasmidMapProperty"]] = relationship(
        back_populates="plasmid_map", cascade="all, delete-orphan", order_by="PlasmidMapProperty.name"
    )
    features: Mapped[list["PlasmidMapFeature"]] = relationship(
        back_populates="plasmid_map", cascade="all, delete-orphan", order_by="PlasmidMapFeature.id"
    )
    primers: Mapped[list["PlasmidMapPrimer"]] = relationship(
        back_populates="plasmid_map", cascade="all, delete-orphan", order_by="PlasmidMapPrimer.id"
    )

    @property
    def bp(self) -> int:
        return len(self.sequence)


class PlasmidMapProperty(Base):
    """A note of the map file (name / value)."""

    __tablename__ = "plasmid_map_property"

    plasmid_map_id: Mapped[int] = mapped_column(ForeignKey("plasmid_map.id", ondelete="CASCADE"), primary_key=True)
    name: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str | None]

    plasmid_map: Mapped["PlasmidMap"] = relationship(back_populates="properties")


class PlasmidMapFeature(Base):
    __tablename__ = "plasmid_map_feature"
    __table_args__ = (Index("idx_plasmid_map_feature_map", "plasmid_map_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    plasmid_map_id: Mapped[int] = mapped_column(ForeignKey("plasmid_map.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str | None]
    type: Mapped[str | None]
    strand: Mapped[int | None]
    reading_frame: Mapped[int | None]

    plasmid_map: Mapped["PlasmidMap"] = relationship(back_populates="features")
    segments: Mapped[list["PlasmidMapFeatureSegment"]] = relationship(
        back_populates="feature", cascade="all, delete-orphan", order_by="PlasmidMapFeatureSegment.segment_no"
    )
    qualifiers: Mapped[list["PlasmidMapFeatureQualifier"]] = relationship(
        back_populates="feature", cascade="all, delete-orphan", order_by="PlasmidMapFeatureQualifier.qualifier_no"
    )


class PlasmidMapFeatureSegment(Base):
    __tablename__ = "plasmid_map_feature_segment"

    plasmid_map_feature_id: Mapped[int] = mapped_column(
        ForeignKey("plasmid_map_feature.id", ondelete="CASCADE"), primary_key=True
    )
    segment_no: Mapped[int] = mapped_column(primary_key=True)
    start: Mapped[int] = mapped_column(nullable=False)
    end: Mapped[int] = mapped_column(nullable=False)
    segment_type: Mapped[str | None]
    color: Mapped[str | None]
    translated: Mapped[int | None]

    feature: Mapped["PlasmidMapFeature"] = relationship(back_populates="segments")


class PlasmidMapFeatureQualifier(Base):
    __tablename__ = "plasmid_map_feature_qualifier"

    plasmid_map_feature_id: Mapped[int] = mapped_column(
        ForeignKey("plasmid_map_feature.id", ondelete="CASCADE"), primary_key=True
    )
    qualifier_no: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(nullable=False)
    value: Mapped[str | None]

    feature: Mapped["PlasmidMapFeature"] = relationship(back_populates="qualifiers")


class PlasmidMapPrimer(Base):
    __tablename__ = "plasmid_map_primer"
    __table_args__ = (Index("idx_plasmid_map_primer_map", "plasmid_map_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    plasmid_map_id: Mapped[int] = mapped_column(ForeignKey("plasmid_map.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str | None]
    sequence: Mapped[str] = mapped_column(nullable=False)
    description: Mapped[str | None]

    plasmid_map: Mapped["PlasmidMap"] = relationship(back_populates="primers")
    sites: Mapped[list["PlasmidMapPrimerSite"]] = relationship(
        back_populates="primer", cascade="all, delete-orphan", order_by="PlasmidMapPrimerSite.site_no"
    )


class PlasmidMapPrimerSite(Base):
    __tablename__ = "plasmid_map_primer_site"

    plasmid_map_primer_id: Mapped[int] = mapped_column(
        ForeignKey("plasmid_map_primer.id", ondelete="CASCADE"), primary_key=True
    )
    site_no: Mapped[int] = mapped_column(primary_key=True)
    start: Mapped[int] = mapped_column(nullable=False)
    end: Mapped[int] = mapped_column(nullable=False)
    strand: Mapped[int | None]

    primer: Mapped["PlasmidMapPrimer"] = relationship(back_populates="sites")


class Plasmid(Base):
    """The lab plasmid of a synthetase."""

    __tablename__ = "plasmid"
    __table_args__ = (Index("idx_plasmid_synthetase", "synthetase_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    synthetase_id: Mapped[int] = mapped_column(ForeignKey("synthetase.id", ondelete="CASCADE"), nullable=False)
    description: Mapped[str | None]
    antibiotic_resistance: Mapped[str | None]  # Kan / Amp

    synthetase: Mapped["Synthetase"] = relationship(back_populates="plasmids")


class SynthetasePlasmidMap(Base):
    """Maps whose aaRS ORF equals the sequence of a synthetase (``is_primary``: the one the sequence was read from)."""

    __tablename__ = "synthetase_plasmid_map"
    __table_args__ = (
        CheckConstraint("is_primary IN (0, 1)", name="ck_synthetase_plasmid_map_is_primary"),
        CheckConstraint("name_hint IN (0, 1)", name="ck_synthetase_plasmid_map_name_hint"),
    )

    synthetase_id: Mapped[int] = mapped_column(ForeignKey("synthetase.id", ondelete="CASCADE"), primary_key=True)
    plasmid_map_id: Mapped[int] = mapped_column(ForeignKey("plasmid_map.id", ondelete="CASCADE"), primary_key=True)
    is_primary: Mapped[int] = mapped_column(nullable=False)
    name_hint: Mapped[int] = mapped_column(nullable=False)  # the file name contains the synthetase name

    synthetase: Mapped["Synthetase"] = relationship(back_populates="plasmid_map_links")
    plasmid_map: Mapped["PlasmidMap"] = relationship()
