"""What the atlas can colour its dots by besides the sequence data: the measured activity and the literature calls, per synthetase, for all substrates or one.

Both are read from the measurement and literature tables directly (``well_measurement`` through the plate wells and runs, ``synthetase_substrate_activity``), never from a
cached copy, so they are always current.

**Measured activity**: the plate-reader activity relative to the sfGFP WT of the measurements in the analysis set, the same definition as the analysis page
(``core.analysis.dataset.measured_activity``), as the *mean* of the measurements of a pair. For one substrate: that mean of the synthetase on it. For "all substrates": the
best of the synthetase's pair means (so the number says how well it does on its best substrate, not on which).

**Literature calls**: ``active`` / ``inactive`` as the papers say. For one substrate: active, inactive, or ``conflicting`` when papers disagree. For "any substrate": ``active``
if there is at least one active call, else ``inactive``. A synthetase without a call has no entry.
"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.analysis.dataset import measured_activity
from core.models import Substrate, SynthetaseSubstrateActivity

MODES = ("activity", "literature")


def _options(session: Session, per_substrate: dict[int, set[int]]) -> list[dict]:
    labels = {s.id: s.label for s in session.scalars(select(Substrate).where(Substrate.id.in_(list(per_substrate))))} if per_substrate else {}
    options = [{"id": sid, "label": labels.get(sid, f"substrate {sid}"), "n": len(found)} for sid, found in per_substrate.items()]
    return sorted(options, key=lambda o: o["label"].lower())


def activity_colours(session: Session, substrate_id: int | None) -> dict | None:
    """{"values": {synthetase id: activity}, "options": the substrates with measurements} or None if `substrate_id` has none."""
    pairs = measured_activity(session, "mean")  # (synthetase, substrate) -> (mean, n measurements)
    per_substrate: dict[int, set[int]] = defaultdict(set)
    for synthetase_id, sid in pairs:
        per_substrate[sid].add(synthetase_id)
    values: dict[int, float] = {}
    if substrate_id is None:
        for (synthetase_id, _), (mean, _n) in pairs.items():
            values[synthetase_id] = max(mean, values.get(synthetase_id, mean))
    else:
        if substrate_id not in per_substrate:
            return None
        values = {synthetase_id: mean for (synthetase_id, sid), (mean, _n) in pairs.items() if sid == substrate_id}
    return {"values": values, "options": _options(session, per_substrate)}


def literature_colours(session: Session, substrate_id: int | None) -> dict | None:
    """{"values": {synthetase id: "active" | "inactive" | "conflicting"}, "options": the substrates with calls} or None if `substrate_id` has none."""
    rows = session.execute(select(SynthetaseSubstrateActivity.synthetase_id, SynthetaseSubstrateActivity.substrate_id, SynthetaseSubstrateActivity.outcome)).all()
    per_substrate: dict[int, set[int]] = defaultdict(set)
    outcomes: dict[tuple[int, int], set[str]] = defaultdict(set)
    for synthetase_id, sid, outcome in rows:
        per_substrate[sid].add(synthetase_id)
        outcomes[(synthetase_id, sid)].add(outcome)
    values: dict[int, str] = {}
    if substrate_id is None:
        for (synthetase_id, _), found in outcomes.items():
            if "active" in found:
                values[synthetase_id] = "active"
            else:
                values.setdefault(synthetase_id, "inactive")
    else:
        if substrate_id not in per_substrate:
            return None
        for (synthetase_id, sid), found in outcomes.items():
            if sid == substrate_id:
                values[synthetase_id] = "conflicting" if len(found) > 1 else next(iter(found))
    return {"values": values, "options": _options(session, per_substrate)}


def colours(session: Session, mode: str, substrate_id: int | None) -> dict | None:
    """The values for `mode` (one of MODES), with the substrates to choose from; None if the substrate has no data."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    found = activity_colours(session, substrate_id) if mode == "activity" else literature_colours(session, substrate_id)
    if found is None:
        return None
    label = next((o["label"] for o in found["options"] if o["id"] == substrate_id), None)
    return {"mode": mode, "substrate": substrate_id, "substrate_label": label, **found}
