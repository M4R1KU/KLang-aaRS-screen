"""Load a stored run into plain, render-ready report data."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session, selectinload

from core.models import PlateWell, Run, WellMeasurement
from core.run_ingest import find_baseline_run


@dataclass
class WellReport:
    well: str
    role: str
    sample: str | None
    synthetase_id: int | None
    relative_to_wt: float | None
    relative_to_no_ncaa: float | None
    relative_to_wt_minus_no_ncaa: float | None
    gfp_per_od600_1cm: float | None
    gfp_partially_saturated: bool
    valid_gfp_reads_n: int | None


@dataclass
class RunReport:
    run_id: int
    plate_name: str
    condition_label: str
    run_date: str
    operator: str | None
    substrate_abbreviation: str | None
    has_substrate: bool
    path_length_cm: float | None
    culture_volume_ul: float | None
    diluent_volume_ul: float | None
    reads_per_well: int | None
    shaking_s: int | None
    baseline_run_id: int | None = None  # the plate's no-ncAA run that relative_to_no_ncaa refers to
    baseline_label: str | None = None  # that run's date
    od_normalized: bool = True  # False: the run had no absorbance (VarioSkan), gfp_per_od600_1cm is the plain fluorescence
    wells: dict[str, WellReport] = field(default_factory=dict)

    @property
    def has_baseline_activity(self) -> bool:
        return any(
            w.relative_to_no_ncaa is not None or w.relative_to_wt_minus_no_ncaa is not None for w in self.wells.values()
        )

    @property
    def title_stem(self) -> str:
        return f"{self.plate_name} - {self.condition_label}"


def load_run_report(db: Session, run_id: int) -> RunReport | None:
    run = db.get(
        Run,
        run_id,
        options=[
            selectinload(Run.plate),
            selectinload(Run.substrate),
            selectinload(Run.measurements)
            .selectinload(WellMeasurement.plate_well)
            .selectinload(PlateWell.synthetase),
        ],
    )
    if run is None:
        return None

    report = RunReport(
        run_id=run.id,
        plate_name=run.plate.name,
        condition_label=run.condition_label,
        run_date=run.run_date,
        operator=run.operator,
        substrate_abbreviation=run.substrate.abbreviation if run.substrate else None,
        has_substrate=run.substrate_id is not None,
        path_length_cm=run.path_length_cm_used,
        culture_volume_ul=run.culture_volume_ul,
        diluent_volume_ul=run.diluent_volume_ul,
        reads_per_well=run.planned_repeated_reads_n,
        shaking_s=run.shaking_between_reads_s,
        od_normalized=any(m.od600_mean is not None for m in run.measurements),
    )
    baseline = find_baseline_run(db, run)
    if baseline is not None:
        report.baseline_run_id, report.baseline_label = baseline.id, baseline.run_date
    for m in run.measurements:
        well = m.plate_well
        synthetase = well.synthetase
        report.wells[well.well] = WellReport(
            well=well.well,
            role=well.role,
            sample=synthetase.name if synthetase else well.control_label,  # control wells have a label, no synthetase
            synthetase_id=synthetase.id if synthetase else None,
            relative_to_wt=m.relative_to_wt,
            relative_to_no_ncaa=m.relative_to_no_ncaa,
            relative_to_wt_minus_no_ncaa=m.relative_to_wt_minus_no_ncaa,
            gfp_per_od600_1cm=m.gfp_per_od600_1cm,
            gfp_partially_saturated=bool(m.gfp_partially_saturated),
            valid_gfp_reads_n=m.valid_gfp_reads_n,
        )
    return report
