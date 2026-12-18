"""The colour of an origin organism, the same everywhere in the app (plate page, synthetase pages, dashboard filter).

The organisms of the parent scaffolds have a colour of their own (the built-in ones are in ``core.organism_defaults``; the settings ``organisms.colors``, ``organisms.spare_colors`` and
``organisms.unknown_color`` change them); an organism that is added later gets one of the spare colours (by name, so it never changes between page loads), and a synthetase
without a recorded organism has the colour for "unknown" (grey).
The colours are pastel versions of a categorical set (the Tableau 10 hues, lightened so the dark text on a well reads), kept apart from the report palette's teal and coral, which
carry magnitude and warnings, not identity."""

from __future__ import annotations

import zlib

from core.appsettings import get
from core.organism_defaults import ORGANISM_COLORS, SPARE_COLORS, UNKNOWN_COLOR  # noqa: F401 (the built-in colours; the settings change them)

# the organism of a tRNA, by its lab class (Trna.lab_class); the reporter page colours a reporter by its tRNA
TRNA_CLASS_ORGANISMS: dict[str, str] = {
    "Mb": "Methanosarcina barkeri",
    "Ma": "Methanomethylophilus alvus",
    "Mj": "Methanocaldococcus jannaschii",
    "G1": "methanogenic archaeon ISO4-G1",
}


def trna_organism(lab_class: str | None) -> str | None:
    """The organism a tRNA of this lab class comes from; None when the class is unknown or missing."""
    return TRNA_CLASS_ORGANISMS.get(lab_class or "")


def spare_color(organism: str) -> str:
    """The spare colour of an organism that has none of its own (the same one every time: chosen by its name)."""
    palette = get("organisms.spare_colors")
    return palette[zlib.crc32(organism.encode("utf-8")) % len(palette)]


def base_color(organism: str) -> str:
    """The colour of an organism without the setting that changes it: its built-in one, else its spare one."""
    return ORGANISM_COLORS.get(organism) or spare_color(organism)


def organism_color(organism: str | None) -> str:
    """The colour of an organism (a hex string); the colour for "unknown" for none."""
    if not organism:
        return get("organisms.unknown_color")
    return get("organisms.colors").get(organism) or base_color(organism)


def _relative_luminance(hex_color: str) -> float:
    """WCAG relative luminance of a "#RRGGBB" colour."""
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def organism_text_color(organism: str | None) -> str:
    """Black or white, whichever has the higher contrast on the organism's colour."""
    luminance = _relative_luminance(organism_color(organism))
    contrast_with_white = 1.05 / (luminance + 0.05)
    contrast_with_black = (luminance + 0.05) / 0.05
    return "#FFFFFF" if contrast_with_white >= contrast_with_black else "#111111"
