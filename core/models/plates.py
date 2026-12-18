"""Plates and their wells, plate-reader runs, well measurements and reads (app data; the plate and well identity is fixed)."""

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
# Plates and wells
# ─────────────────────────────────────────────────────────────────


class Plate(Base):
    """A plate of the screen. The cryostock plates (``is_cryostock`` = 1, with an ``abbreviation`` such as ``Kan1``) are part of
    the fixed layout; a plate that only exists for runs (e.g. the PCC-only plate) is app data."""

    __tablename__ = "plate"
    __table_args__ = (
        UniqueConstraint("abbreviation", name="uq_plate_abbreviation"),
        CheckConstraint("show_in_upload IN (0, 1)", name="ck_plate_show_in_upload"),
        CheckConstraint("color IS NULL OR color GLOB '#[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]'", name="ck_plate_color"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(nullable=False, unique=True)
    abbreviation: Mapped[str | None]  # the token of the run folder names: Kan1, Kan2, Kan3, Amp1
    is_cryostock: Mapped[int] = mapped_column(default=1, server_default="1")
    format: Mapped[int] = mapped_column(default=96, server_default="96")  # number of wells
    owner: Mapped[str | None]  # who the plate belongs to: the initials of the person who made it (or LAB for the lab's cryostock plates); app data
    show_in_upload: Mapped[int] = mapped_column(default=1, server_default="1")  # 0: the upload form does not offer the plate (its runs and the importers are not affected); app data
    color: Mapped[str | None]  # "#rrggbb" (lower case): the plate's colour wherever it is shown (core.plate_editor.PLATE_COLORS); app data
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())  # app data
    notes: Mapped[str | None]  # app data

    wells: Mapped[list["PlateWell"]] = relationship(
        back_populates="plate", cascade="all, delete-orphan"
    )
    runs: Mapped[list["Run"]] = relationship(back_populates="plate")


class PlateWell(Base):
    """A well of a plate. ``plate``, ``well``, ``synthetase`` and ``control_label`` (``sfGFP ctrl`` for the wild-type
    reporter control, no synthetase) are fixed; ``role`` and ``control_rows`` belong to the app (which rows a control
    serves in a plate-reader run). A well that is not in the layout (path controls, empty wells, the PCC-only plate)
    is app data."""

    __tablename__ = "plate_well"
    __table_args__ = (
        UniqueConstraint("plate_id", "well", name="uq_plate_well"),
        CheckConstraint(
            "role IN ('wt_control', 'assigned_construct', 'path_control', 'unmeasured', 'blank', 'other')",
            name="ck_plate_well_role",
        ),
        Index("idx_plate_well_synthetase", "synthetase_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plate_id: Mapped[int] = mapped_column(ForeignKey("plate.id", ondelete="CASCADE"))
    well: Mapped[str] = mapped_column(nullable=False)
    synthetase_id: Mapped[int | None] = mapped_column(ForeignKey("synthetase.id"))
    control_label: Mapped[str | None]
    role: Mapped[str] = mapped_column(nullable=False)  # app data
    # Only for path_control and wt_control wells: the plate rows this control serves (the rows whose path length /
    # wild-type reference it provides), as a comma-separated list of row letters ("A,B,C,D"). NULL = every row. App data.
    control_rows: Mapped[str | None]

    plate: Mapped["Plate"] = relationship(back_populates="wells")
    synthetase: Mapped["Synthetase | None"] = relationship(back_populates="plate_wells")
    measurements: Mapped[list["WellMeasurement"]] = relationship(back_populates="plate_well")
    reporters: Mapped[list["PlateWellReporter"]] = relationship(
        back_populates="plate_well", cascade="all, delete-orphan", order_by="PlateWellReporter.slot"
    )
    reporter_boxes: Mapped[list["PlateWellReporterBox"]] = relationship(
        back_populates="plate_well", cascade="all, delete-orphan", order_by="PlateWellReporterBox.slot"
    )


# ─────────────────────────────────────────────────────────────────
# Runs
# ─────────────────────────────────────────────────────────────────


class Run(Base):
    __tablename__ = "run"
    __table_args__ = (
        Index("idx_run_plate", "plate_id"),
        Index("idx_run_substrate", "substrate_id"),
        CheckConstraint("media IN ('14 aa AI', '2xYT', 'TB')", name="ck_run_media"),
        CheckConstraint("plate_reader IN ('Spark', 'VarioSkan')", name="ck_run_plate_reader"),
        CheckConstraint("incubation_time IN ('16-32 h', '32-54 h')", name="ck_run_incubation_time"),
        # the no-ncAA run chosen for this run's relative_to_no_ncaa; a chosen run that is deleted first has to be replaced (the delete route refuses)
        ForeignKeyConstraint(["baseline_run_id"], ["run.id"], name="fk_run_baseline_run", ondelete="SET NULL"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plate_id: Mapped[int] = mapped_column(ForeignKey("plate.id"), nullable=False)
    substrate_id: Mapped[int | None] = mapped_column(ForeignKey("substrate.id"))
    condition_label: Mapped[str] = mapped_column(nullable=False)
    run_date: Mapped[str] = mapped_column(nullable=False)
    operator: Mapped[str | None]
    source_filename: Mapped[str | None]  # the name the plate reader gave the xlsx
    stored_filename: Mapped[str | None]  # the name of its copy in platereader_files/ of the data folder (core.run_ingest.files); none for a run stored before the copies were made
    path_length_cm_used: Mapped[float | None]
    wt_gfp_per_od600_1cm: Mapped[float | None]
    culture_volume_ul: Mapped[float | None]
    diluent_volume_ul: Mapped[float | None]
    dilution_factor: Mapped[float | None]
    ncaa_concentration_mm: Mapped[float | None]  # ncAA concentration of the run (mM); 2 mM is the baseline; none without a substrate
    media: Mapped[str] = mapped_column(nullable=False, server_default="14 aa AI")  # growth medium: "14 aa AI", "2xYT" or "TB" (core.run_ingest.media)
    incubation_time: Mapped[str] = mapped_column(nullable=False, server_default="16-32 h")  # how long the cultures expressed with the ncAA: "16-32 h" or "32-54 h" (core.run_ingest.incubation)
    plate_reader: Mapped[str] = mapped_column(nullable=False, server_default="Spark")  # the reader that measured the run: "Spark" or "VarioSkan" (core.plate_reader.PLATE_READERS)
    shaking_between_reads_s: Mapped[int | None]
    planned_repeated_reads_n: Mapped[int | None]
    # The no-ncAA run this run is normalized against (WellMeasurement.relative_to_no_ncaa): set on every run with a substrate (stored with
    # the run: chosen, or the plate's most recent no-ncAA run), empty on runs without one (core/run_ingest/baseline.py). Only a run stored
    # before the column existed on a plate without a no-ncAA run has a substrate and none.
    baseline_run_id: Mapped[int | None]
    imported_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    notes: Mapped[str | None]

    plate: Mapped["Plate"] = relationship(back_populates="runs")
    substrate: Mapped["Substrate | None"] = relationship(back_populates="runs")
    measurements: Mapped[list["WellMeasurement"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


# ─────────────────────────────────────────────────────────────────
# Well-level measurements and individual reads
# ─────────────────────────────────────────────────────────────────


class WellMeasurement(Base):
    __tablename__ = "well_measurement"
    __table_args__ = (
        UniqueConstraint("run_id", "plate_well_id", name="uq_well_measurement_run_well"),
        CheckConstraint(
            "gfp_partially_saturated IN (0, 1)", name="ck_well_measurement_gfp_saturated"
        ),
        CheckConstraint(
            "in_analysis_set IN (0, 1)",
            name="ck_well_measurement_in_analysis_set",
        ),
        Index("idx_well_measurement_run", "run_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"), nullable=False)
    plate_well_id: Mapped[int] = mapped_column(ForeignKey("plate_well.id"), nullable=False)
    valid_gfp_reads_n: Mapped[int | None]
    valid_od600_reads_n: Mapped[int | None]
    gfp_partially_saturated: Mapped[int] = mapped_column(default=0)
    gfp_mean_rfu: Mapped[float | None]
    gfp_sd_rfu: Mapped[float | None]
    od600_mean: Mapped[float | None]
    od600_sd: Mapped[float | None]
    od600_1cm: Mapped[float | None]
    gfp_per_od600_1cm: Mapped[float | None]
    relative_to_wt: Mapped[float | None]
    # relative_to_wt divided by the same well's relative_to_wt in the plate's most recent no-ncAA run (the fold change
    # over the background without substrate); NULL for no-ncAA runs and where it cannot be calculated
    # (core/run_ingest/baseline.py)
    relative_to_no_ncaa: Mapped[float | None]
    # relative_to_wt minus the same well's relative_to_wt in that no-ncAA run (the activity the substrate adds, in units of
    # the WT); NULL where relative_to_no_ncaa is, except that a baseline activity of 0 or less does not matter
    relative_to_wt_minus_no_ncaa: Mapped[float | None]
    a977_before: Mapped[float | None]
    a900_before: Mapped[float | None]
    a977_after: Mapped[float | None]
    a900_after: Mapped[float | None]
    in_analysis_set: Mapped[int] = mapped_column(default=0)
    comment: Mapped[str | None]

    run: Mapped["Run"] = relationship(back_populates="measurements")
    plate_well: Mapped["PlateWell"] = relationship(back_populates="measurements")
    reads: Mapped[list["WellRead"]] = relationship(
        back_populates="well_measurement", cascade="all, delete-orphan"
    )


class WellRead(Base):
    """All per-cycle reads for one well_measurement x read_kind, packed into
    a single row (one JSON array of values, one of over-range flags - both
    indexed by cycle, 1-based cycle N at list index N-1). Kept as one row
    per kind rather than one row per cycle: the per-cycle numbers are raw
    instrument output that's read as a whole for QA/derivative calculations
    and essentially never queried cycle-by-cycle, so a fully normalized
    table was mostly ballooning row count (8640 rows for 768 measurements
    on 8 runs) for no query benefit.
    """

    __tablename__ = "well_read"
    __table_args__ = (
        UniqueConstraint("well_measurement_id", "read_kind", name="uq_well_read_kind"),
        CheckConstraint("read_kind IN ('gfp', 'od600')", name="ck_well_read_kind"),
        Index("idx_well_read_measurement", "well_measurement_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    well_measurement_id: Mapped[int] = mapped_column(
        ForeignKey("well_measurement.id", ondelete="CASCADE"), nullable=False
    )
    read_kind: Mapped[str] = mapped_column(nullable=False)
    values: Mapped[list[float | None]] = mapped_column(JSON, nullable=False)
    over_flags: Mapped[list[bool]] = mapped_column(JSON, nullable=False)

    well_measurement: Mapped["WellMeasurement"] = relationship(back_populates="reads")
