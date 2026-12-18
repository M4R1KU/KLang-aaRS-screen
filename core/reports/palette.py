"""Colour palette and activity gradient for the publication figures.

Colours follow the project palette (dark/deep teal, teal, coral, neutral
greys). Coral is reserved for references, warnings and contrasting series;
relative activity itself is always drawn on the white -> dark-teal gradient.
"""

from __future__ import annotations

PALETTE = {
    "dark_teal": "#022733",
    "deep_teal": "#024D54",
    "teal": "#188388",
    "coral": "#EF9E8D",
    "light_coral": "#F9CDC0",
    "black": "#111111",
    "dark_grey": "#50555A",
    "mid_grey": "#9AA0A4",
    "light_grey": "#D9DDDF",
    "row_grey": "#F3F4F4",
    "path_grey": "#ECEEEF",
    "white": "#FFFFFF",
}

# 0-1 relative-activity gradient (value 1.0 = same-plate sfGFP WT).
ACTIVITY_STOPS = [
    (0.00, PALETTE["white"]),
    (0.18, "#DCEBED"),
    (0.42, PALETTE["teal"]),
    (0.72, PALETTE["deep_teal"]),
    (1.00, PALETTE["dark_teal"]),
]

# Bar colour per condition in the ranked chart. Known substrates keep the
# colours of the original comparison figure; a run without a substrate is
# the -ncAA control (neutral grey); anything else uses the base teal.
SUBSTRATE_BAR_COLORS = {
    "BocK": PALETTE["dark_teal"],
    "CbzK": PALETTE["teal"],
    "CisoK": PALETTE["coral"],
}
CONTROL_BAR_COLOR = PALETTE["mid_grey"]
DEFAULT_BAR_COLOR = PALETTE["teal"]


def hex_to_rgb(value: str) -> tuple[float, float, float]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{round(max(0.0, min(1.0, channel)) * 255):02X}" for channel in rgb)


def interpolate(left: str, right: str, fraction: float) -> str:
    lrgb, rrgb = hex_to_rgb(left), hex_to_rgb(right)
    return rgb_to_hex(tuple(l + fraction * (r - l) for l, r in zip(lrgb, rrgb)))  # type: ignore[arg-type]


def activity_color(value: float) -> str:
    """Hex colour for a relative-activity value, clipped to the 0-1 scale."""
    value = max(0.0, min(1.0, value))
    for (lx, lc), (rx, rc) in zip(ACTIVITY_STOPS[:-1], ACTIVITY_STOPS[1:]):
        if value <= rx:
            return interpolate(lc, rc, (value - lx) / (rx - lx))
    return ACTIVITY_STOPS[-1][1]


def text_color_on(fill: str) -> str:
    """White text on dark fills, near-black text on light fills."""
    r, g, b = hex_to_rgb(fill)
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return PALETTE["white"] if luminance < 0.48 else PALETTE["black"]


def bar_color(substrate_abbreviation: str | None, has_substrate: bool) -> str:
    if not has_substrate:
        return CONTROL_BAR_COLOR
    return SUBSTRATE_BAR_COLORS.get(substrate_abbreviation or "", DEFAULT_BAR_COLOR)
