"""Finding a synthetase from what a person types (for scripts)."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.models import Synthetase
from core.prediction.errors import BoltzError


def resolve_synthetase(session: Session, text: str) -> Synthetase:
    """A synthetase by database id or exact (case-insensitive) name."""
    if text.isdigit():
        found = session.get(Synthetase, int(text))
        matches = [found] if found else []
    else:
        matches = session.scalars(select(Synthetase).where(func.lower(Synthetase.name) == text.lower())).all()
    if len(matches) != 1:
        raise BoltzError(f"synthetase '{text}' matches {len(matches)} records")
    return matches[0]
