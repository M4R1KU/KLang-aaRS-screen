"""The tRNA a synthetase is predicted with: the tRNA of the primary reporter plasmid of its plate wells.

A synthetase has no tRNA of its own; it reaches one through the reporter plasmids of the wells it was screened in
(``plate_well_reporter`` with ``is_primary`` = slot 2 of the cryostock sheet -> ``reporter_plasmid.trna_id``). If the
wells point at several tRNAs (a synthetase on several plates with different reporters) the one with the smallest id is
used, so the choice is the same every time.

A synthetase that was never on a plate gets the tRNA of its parent scaffold (``parent_scaffold_trna``; the smallest tRNA id
if the scaffold has several). The wells always win: a scaffold's tRNA is only the default for synthetases without wells.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.models import ParentScaffoldTrna, PlateWell, PlateWellReporter, ReporterPlasmid, Synthetase, Trna
from core.prediction.errors import BoltzError

def _reporter_trnas(session: Session, synthetase_id: int | None = None):
    stmt = (
        select(PlateWell.synthetase_id, ReporterPlasmid.trna_id, ReporterPlasmid.name)
        .select_from(PlateWellReporter)
        .join(PlateWell, PlateWell.id == PlateWellReporter.plate_well_id)
        .join(ReporterPlasmid, ReporterPlasmid.id == PlateWellReporter.reporter_plasmid_id)
        .where(
            PlateWellReporter.is_primary == 1,
            ReporterPlasmid.trna_id.isnot(None),
            PlateWell.synthetase_id.isnot(None),
        )
        .distinct()
        .order_by(PlateWell.synthetase_id, ReporterPlasmid.trna_id, ReporterPlasmid.name)
    )
    if synthetase_id is not None:
        stmt = stmt.where(PlateWell.synthetase_id == synthetase_id)
    return session.execute(stmt).all()


def _scaffold_trnas(session: Session, synthetase_id: int | None = None):
    """(synthetase id, tRNA id, scaffold name) of the synthetases whose parent scaffold has a tRNA."""
    from core.models import ParentScaffold

    stmt = (
        select(Synthetase.id, ParentScaffoldTrna.trna_id, ParentScaffold.name)
        .join(ParentScaffold, ParentScaffold.id == Synthetase.parent_scaffold_id)
        .join(ParentScaffoldTrna, ParentScaffoldTrna.parent_scaffold_id == ParentScaffold.id)
        .order_by(Synthetase.id, ParentScaffoldTrna.trna_id)
    )
    if synthetase_id is not None:
        stmt = stmt.where(Synthetase.id == synthetase_id)
    return session.execute(stmt).all()


def synthetases_with_trna(session: Session) -> set[int]:
    """Ids of the synthetases that reach a tRNA: through a primary reporter of their wells, else through their parent scaffold."""
    return {row[0] for row in _reporter_trnas(session)} | {row[0] for row in _scaffold_trnas(session)}


def trna_for_synthetase(session: Session, synthetase_id: int) -> tuple[Trna, str]:
    """(tRNA, where it comes from) of a synthetase; BoltzError if neither its wells nor its parent scaffold have one."""
    rows = _reporter_trnas(session, synthetase_id)
    if rows:
        trna_id = rows[0][1]
        trna = session.get(Trna, trna_id)
        reporters = ", ".join(sorted({row[2] for row in rows if row[1] == trna_id}))
        return trna, f"primary reporter {reporters}"
    scaffold_rows = _scaffold_trnas(session, synthetase_id)
    if scaffold_rows:
        return session.get(Trna, scaffold_rows[0][1]), f"parent scaffold {scaffold_rows[0][2]}"
    raise BoltzError("this synthetase has no tRNA (no plate well with a primary reporter plasmid that carries one, and its parent scaffold has none)")
