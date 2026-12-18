"""Editing the layout of a plate: which synthetase (if any), which role, which reporters and which rows a control serves for every well, and the plate's own properties.

The layout used to be fixed data with the roles of the wells as the only thing the app wrote; the plate editor writes all of it, so a plate that was never in the cryostock sheet
(a new screening plate) can be made in the app and chosen when a run is uploaded. What keeps the stored runs right:

* a well with measurements keeps its synthetase (a changed synthetase would give the stored activities to another one) and stays in the layout;
* a plate with runs cannot be deleted;
* a well's role has to agree with what it holds: a synthetase well is a construct (or unmeasured) well, a well without one is a control, blank, unmeasured or other;
* a plate is **ready for an upload** when ``plate_problems`` finds nothing: a wild-type control and a path control that serve every row that has constructs (core/run_ingest/ingest.py).

Plain functions over a session; nothing here commits (the caller does).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from core.models import Plate, PlateWell, PlateWellReporter, PlateWellReporterBox, ReporterPlasmid, Run, Synthetase, WellMeasurement
from core.plate_reader import PlateReaderParseError, parse_control_rows

ROWS = "ABCDEFGH"
WELL_NAMES = [f"{row}{column}" for row in ROWS for column in range(1, 13)]  # a plate of 96 wells, in reading order
ROLES_WITH_SYNTHETASE = ("assigned_construct", "unmeasured")
ROLES_WITHOUT_SYNTHETASE = ("wt_control", "path_control", "unmeasured", "blank", "other")
CONTROL_ROLES = ("wt_control", "path_control")
REPORTER_SLOTS = (1, 2)  # slot 2 is the primary reporter (the one whose tRNA a synthetase is predicted with)
ABBREVIATION = re.compile(r"[A-Za-z0-9]{1,20}")  # the token of the run folder names (Kan1, Amp1 ...): letters and digits, so it is one token
# the colours a new plate is offered (the first one no plate has yet); the migration that added plate.color uses the same list. Any "#rrggbb" is allowed.
PLATE_COLORS = ("#2f9e44", "#1c7ed6", "#e8590c", "#ae3ec9", "#0c8599", "#d6336c", "#f08c00", "#495057")
NO_PLATE_COLOR = "#8a8f98"  # shown for a plate that has none
COLOR = re.compile(r"#[0-9a-fA-F]{6}")


class PlateEditError(ValueError):
    """A change the editor refuses (said to the user as it is; nothing is changed)."""


@dataclass
class WellSpec:
    """What one well of the plate should be."""

    well: str
    role: str
    synthetase_id: int | None = None
    control_label: str | None = None
    control_rows: str | None = None
    reporters: dict[int, int] = field(default_factory=dict)  # slot -> reporter plasmid id


def roles_for(has_synthetase: bool) -> tuple[str, ...]:
    return ROLES_WITH_SYNTHETASE if has_synthetase else ROLES_WITHOUT_SYNTHETASE


def plate_color(color: str | None) -> str:
    """The colour a plate is shown in (grey when it has none)."""
    return color or NO_PLATE_COLOR


def check_owner(owner: str | None) -> str | None:
    """The owner as it is stored: trimmed text of at most 20 characters; None for no text. Raises PlateEditError."""
    owner = (owner or "").strip()
    if len(owner) > 20:
        raise PlateEditError("Owner: at most 20 characters (initials or a group such as LAB).")
    return owner or None


def check_color(color: str | None) -> str | None:
    """A colour as it is stored (``#rrggbb``, lower case); None for no text. Raises PlateEditError for anything else."""
    color = (color or "").strip()
    if not color:
        return None
    if not COLOR.fullmatch(color):
        raise PlateEditError("Colour: use six hexadecimal digits with a #, e.g. #2f9e44.")
    return color.lower()


def next_plate_color(db: Session) -> str:
    """The first colour of the palette that no plate has; once they are all taken, the one that the fewest plates have."""
    used = [c for c in db.scalars(select(Plate.color)) if c]
    for color in PLATE_COLORS:
        if color not in used:
            return color
    return min(PLATE_COLORS, key=used.count)


def _clean(text: str | None) -> str | None:
    text = (text or "").strip()
    return text or None


def check_spec(spec: WellSpec) -> WellSpec:
    """The spec as it will be stored (a role that does not fit is refused, rows and label only for controls); raises PlateEditError."""
    well = spec.well.strip().upper()
    if well not in WELL_NAMES:
        raise PlateEditError(f"'{spec.well}' is not a well of a 96-well plate (A1 to H12).")
    if spec.role not in roles_for(spec.synthetase_id is not None):
        have = "with" if spec.synthetase_id is not None else "without"
        raise PlateEditError(f"{well}: a well {have} a synthetase can be {', '.join(r.replace('_', ' ') for r in roles_for(spec.synthetase_id is not None))}, not '{spec.role.replace('_', ' ')}'.")
    rows = _clean(spec.control_rows)
    try:
        parse_control_rows(rows)
    except PlateReaderParseError as exc:
        raise PlateEditError(f"{well}: {exc}") from exc
    is_control = spec.role in CONTROL_ROLES
    for slot in spec.reporters:
        if slot not in REPORTER_SLOTS:
            raise PlateEditError(f"{well}: there is no reporter slot {slot} (1 or 2).")
    if spec.reporters and not needs_primary_reporter(spec.role, spec.synthetase_id is not None):
        raise PlateEditError(f"{well}: a {spec.role.replace('_', ' ')} well holds no reporter strain, so it has no reporters (only synthetase wells and wild-type controls do).")
    return WellSpec(well, spec.role, spec.synthetase_id, _clean(spec.control_label) if is_control else None, rows.upper().replace(" ", "") if rows and is_control else None, dict(spec.reporters))


def plate_problems(plate: Plate) -> list[str]:
    """Why a run cannot be uploaded to the plate yet (empty = ready). The upload needs a wild-type control and a path control, and each of them has to serve every row that
    has construct wells (a control without rows serves every row); a plate without constructs has nothing to measure."""
    wells = plate.wells
    constructs = [w for w in wells if w.role == "assigned_construct"]
    if not constructs:
        return ["no construct wells: assign synthetases to wells"]
    rows_needed = sorted({w.well[0] for w in constructs})
    problems = []
    for role, label in (("wt_control", "wild-type control"), ("path_control", "path-control")):
        controls = []
        for w in wells:
            if w.role == role:
                try:
                    controls.append(parse_control_rows(w.control_rows))
                except PlateReaderParseError:
                    problems.append(f"a {label} well has rows that are not valid")
        if not controls:
            problems.append(f"no {label} well" + (" (a run on a VarioSkan does not need path controls)" if role == "path_control" else ""))
            continue
        uncovered = [r for r in rows_needed if not any(rows is None or r in rows for rows in controls)]
        if uncovered:
            problems.append(f"no {label} well serves row{'s' if len(uncovered) > 1 else ''} {', '.join(uncovered)}")
    return problems


def needs_primary_reporter(role: str, has_synthetase: bool) -> bool:
    """Whether a well holds a reporter strain, so it should have a primary reporter: a synthetase well (the tRNA of its Boltz predictions comes from the primary reporter) and a
    wild-type control. Path controls, blanks and empty wells hold none."""
    return has_synthetase or role == "wt_control"


def wells_without_primary_reporter(plate: Plate, db: Session) -> list[str]:
    """The wells of the plate that should have a primary reporter (slot 2) and have none, in reading order."""
    primary = set(db.scalars(select(PlateWell.well).join(PlateWellReporter, PlateWellReporter.plate_well_id == PlateWell.id).where(PlateWell.plate_id == plate.id, PlateWellReporter.slot == 2)))
    return [w.well for w in sorted(plate.wells, key=lambda w: WELL_NAMES.index(w.well)) if needs_primary_reporter(w.role, w.synthetase_id is not None) and w.well not in primary]


WILD_TYPE_KEY = 0  # the key of the wild-type controls (no synthetase) in the result of reporters_on_other_plates


def reporters_on_other_plates(db: Session, synthetase_ids: list[int], exclude_plate_id: int | None = None, *, wild_type: bool = False) -> dict[int, list[dict]]:
    """For each synthetase, the reporter combinations it was screened with on other plates: [{"primary": id | None, "secondary": id | None, "plates": [{"id", "name", "abbreviation"}]}], one entry
    per different combination (a synthetase that was on several plates with different reporters has several). Synthetases that are on no other plate, or whose wells there
    have no reporter, are missing from the result. `wild_type`: also the combinations of the wild-type control wells (no synthetase) of the other plates, under WILD_TYPE_KEY."""
    if not synthetase_ids and not wild_type:
        return {}
    condition = PlateWell.synthetase_id.in_(set(synthetase_ids))
    if wild_type:
        condition = condition | ((PlateWell.role == "wt_control") & PlateWell.synthetase_id.is_(None))
    wells = db.execute(
        select(PlateWell.id, PlateWell.synthetase_id, Plate.id, Plate.name, Plate.abbreviation)
        .join(Plate, Plate.id == PlateWell.plate_id)
        .where(condition, Plate.id != (exclude_plate_id or -1))
    ).all()
    by_well: dict[int, dict[int, int]] = {}
    for well_id, slot, reporter_id in db.execute(select(PlateWellReporter.plate_well_id, PlateWellReporter.slot, PlateWellReporter.reporter_plasmid_id).where(PlateWellReporter.plate_well_id.in_([w[0] for w in wells]))):
        by_well.setdefault(well_id, {})[slot] = reporter_id
    combos: dict[int, dict[tuple, dict]] = {}
    for well_id, synthetase_id, plate_id, plate_name, plate_abbreviation in wells:
        slots = by_well.get(well_id)
        if not slots:
            continue
        key = (slots.get(2), slots.get(1))
        entry = combos.setdefault(synthetase_id if synthetase_id is not None else WILD_TYPE_KEY, {}).setdefault(key, {"primary": key[0], "secondary": key[1], "plates": {}})
        entry["plates"][plate_id] = (plate_name, plate_abbreviation)
    return {
        sid: [{"primary": e["primary"], "secondary": e["secondary"], "plates": [{"id": i, "name": n, "abbreviation": a} for i, (n, a) in sorted(e["plates"].items(), key=lambda x: x[1][0])]}
              for e in sorted(by_key.values(), key=lambda e: (-len(e["plates"]), str(e["primary"]), str(e["secondary"])))]
        for sid, by_key in combos.items()
    }


def load_plate(db: Session, plate_id: int) -> Plate:
    plate = db.get(
        Plate, plate_id,
        options=[selectinload(Plate.wells).selectinload(PlateWell.synthetase).selectinload(Synthetase.parent_scaffold), selectinload(Plate.wells).selectinload(PlateWell.reporters)],
    )
    if plate is None:
        raise PlateEditError("Plate not found")
    return plate


def measured_wells(db: Session, plate_id: int) -> set[str]:
    """The wells of the plate that have measurement rows (in any run)."""
    return set(db.scalars(select(PlateWell.well).join(WellMeasurement, WellMeasurement.plate_well_id == PlateWell.id).where(PlateWell.plate_id == plate_id).distinct()))


def _plate_fields(db: Session, plate: Plate | None, name: str, abbreviation: str | None, notes: str | None) -> tuple[str, str | None, str | None]:
    name = (name or "").strip()
    if not name:
        raise PlateEditError("Name: enter a name for the plate.")
    if len(name) > 100:
        raise PlateEditError("Name: at most 100 characters.")
    abbreviation = _clean(abbreviation)
    if abbreviation is not None and not ABBREVIATION.fullmatch(abbreviation):
        raise PlateEditError("Abbreviation: letters and digits only, at most 20 (it is the plate's token in run folder names, e.g. Kan1).")
    other = db.scalar(select(Plate).where(Plate.name == name))
    if other is not None and (plate is None or other.id != plate.id):
        raise PlateEditError(f"Name: there is a plate called '{name}' already.")
    if abbreviation is not None:
        other = db.scalar(select(Plate).where(Plate.abbreviation == abbreviation))
        if other is not None and (plate is None or other.id != plate.id):
            raise PlateEditError(f"Abbreviation: '{abbreviation}' belongs to the plate '{other.name}'.")
    return name, abbreviation, _clean(notes)


def create_plate(db: Session, name: str, abbreviation: str | None = None, notes: str | None = None, *, is_cryostock: bool = False, copy_from: int | None = None, color: str | None = None, show_in_upload: bool = True, owner: str | None = None) -> Plate:
    """A new plate of 96 wells, empty or with the layout of `copy_from` (synthetases, roles, rows and reporters; not the storage boxes; the colour is its own).
    Without a `color` the plate gets the next colour of the palette that no plate has. Raises PlateEditError."""
    name, abbreviation, notes = _plate_fields(db, None, name, abbreviation, notes)
    color = check_color(color) or next_plate_color(db)
    owner = check_owner(owner)
    plate = Plate(name=name, abbreviation=abbreviation, notes=notes, is_cryostock=int(is_cryostock), format=96, color=color, show_in_upload=int(show_in_upload), owner=owner)
    db.add(plate)
    db.flush()
    if copy_from is not None:
        source = load_plate(db, copy_from)
        for w in source.wells:
            copy = PlateWell(plate_id=plate.id, well=w.well, synthetase_id=w.synthetase_id, control_label=w.control_label, role=w.role, control_rows=w.control_rows)
            copy.reporters = [PlateWellReporter(slot=r.slot, reporter_plasmid_id=r.reporter_plasmid_id, is_primary=r.is_primary) for r in w.reporters]
            db.add(copy)
        db.flush()
    return plate


def update_plate(db: Session, plate: Plate, name: str, abbreviation: str | None, notes: str | None, is_cryostock: bool, color: str | None = None, show_in_upload: bool | None = None, owner: str | None = None) -> None:
    """Change the plate's properties; with no `color` the plate keeps its colour (a plate that has none gets the next one of the palette), with no `show_in_upload` it keeps that too; `owner` None keeps the owner, "" clears it."""
    fields = _plate_fields(db, plate, name, abbreviation, notes)
    chosen = check_color(color) or plate.color or next_plate_color(db)
    new_owner = check_owner(owner) if owner is not None else plate.owner
    plate.name, plate.abbreviation, plate.notes = fields
    plate.is_cryostock = int(is_cryostock)
    plate.color = chosen
    plate.owner = new_owner
    if show_in_upload is not None:
        plate.show_in_upload = int(show_in_upload)


def delete_plate(db: Session, plate: Plate) -> None:
    runs = db.scalar(select(Run.id).where(Run.plate_id == plate.id).limit(1))
    if runs is not None:
        raise PlateEditError(f"'{plate.name}' has runs and cannot be deleted (delete its runs first).")
    db.delete(plate)


def apply_layout(db: Session, plate: Plate, specs: list[WellSpec]) -> None:
    """Make the layout of `plate` the wells of `specs`: wells that are not in them are removed, the others changed or added. Everything is checked first (PlateEditError, nothing
    changed); the caller commits."""
    checked: dict[str, WellSpec] = {}
    for spec in specs:
        item = check_spec(spec)
        if item.well in checked:
            raise PlateEditError(f"{item.well} is in the layout twice.")
        checked[item.well] = item
    synthetase_ids = {s.synthetase_id for s in checked.values() if s.synthetase_id is not None}
    if synthetase_ids:
        found = set(db.scalars(select(Synthetase.id).where(Synthetase.id.in_(synthetase_ids))))
        if synthetase_ids - found:
            raise PlateEditError(f"There is no synthetase with id {sorted(synthetase_ids - found)[0]}.")
    reporter_ids = {r for s in checked.values() for r in s.reporters.values()}
    if reporter_ids:
        found = set(db.scalars(select(ReporterPlasmid.id).where(ReporterPlasmid.id.in_(reporter_ids))))
        if reporter_ids - found:
            raise PlateEditError(f"There is no reporter plasmid with id {sorted(reporter_ids - found)[0]}.")

    existing = {w.well: w for w in plate.wells}
    measured = measured_wells(db, plate.id) if plate.id is not None else set()
    for well in sorted(set(existing) - set(checked)):
        if well in measured:
            raise PlateEditError(f"{well} has measurements and cannot be removed from the layout.")
    for well, spec in checked.items():
        row = existing.get(well)
        if row is not None and well in measured and row.synthetase_id != spec.synthetase_id:
            raise PlateEditError(f"{well} has measurements: its synthetase cannot be changed (the stored activities would belong to another one).")

    for well in set(existing) - set(checked):
        db.delete(existing[well])
    for well, spec in checked.items():
        row = existing.get(well)
        if row is None:
            row = PlateWell(plate_id=plate.id, well=well, role=spec.role, synthetase_id=spec.synthetase_id, control_label=spec.control_label, control_rows=spec.control_rows)
            db.add(row)
            db.flush()
        else:
            row.role, row.synthetase_id, row.control_label, row.control_rows = spec.role, spec.synthetase_id, spec.control_label, spec.control_rows
        _set_reporters(db, row, spec.reporters)
    db.flush()


def _set_reporters(db: Session, row: PlateWell, wanted: dict[int, int]) -> None:
    """The reporters of a well: the slots of `wanted` (slot -> reporter id); a slot whose reporter changed or went also loses its storage box rows (they belong to that strain)."""
    current = {r.slot: r for r in db.scalars(select(PlateWellReporter).where(PlateWellReporter.plate_well_id == row.id))}
    for slot, link in current.items():
        if slot not in wanted:
            db.delete(link)
            _drop_boxes(db, row.id, slot)
        elif link.reporter_plasmid_id != wanted[slot]:
            link.reporter_plasmid_id = wanted[slot]
            _drop_boxes(db, row.id, slot)
    for slot, reporter_id in wanted.items():
        if slot not in current:
            db.add(PlateWellReporter(plate_well_id=row.id, slot=slot, reporter_plasmid_id=reporter_id, is_primary=1 if slot == 2 else 0))


def _drop_boxes(db: Session, well_id: int, slot: int) -> None:
    for box in db.scalars(select(PlateWellReporterBox).where(PlateWellReporterBox.plate_well_id == well_id, PlateWellReporterBox.slot == slot)):
        db.delete(box)
