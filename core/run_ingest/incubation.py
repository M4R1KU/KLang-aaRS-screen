"""The incubation time of a run: how long the cultures expressed in the presence of the ncAA. Two brackets for now: "16-32 h" (the default,
the overnight screen) and "32-54 h" (the 48 h runs). A no-ncAA run has the time its cultures were incubated, too, and a run is normalized
against a no-ncAA run of the same bracket (the automatic choice, the folder importer)."""

from __future__ import annotations

SHORT = "16-32 h"
LONG = "32-54 h"
DEFAULT_INCUBATION = SHORT
INCUBATION_TIMES = (SHORT, LONG)

# the bracket of a number of hours: 16 up to (not including) 32 is the first, 32 up to 54 the second
_BRACKET_LIMITS = ((16.0, 32.0, SHORT), (32.0, 54.0, LONG))


def incubation_from_hours(hours: float) -> str:
    """The bracket a number of hours falls into (24 -> 16-32 h, 48 -> 32-54 h; 32 belongs to the second). Raises ValueError outside 16-54 h."""
    for low, high, label in _BRACKET_LIMITS:
        if low <= hours < high or (label == LONG and hours == high):
            return label
    raise ValueError(f"{hours:g} h is outside the incubation times {' and '.join(INCUBATION_TIMES)}")
