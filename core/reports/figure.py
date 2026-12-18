"""A tiny vector-figure recorder with two renderers.

Figures are described once as a list of primitives in PDF points with a
bottom-left origin (the same geometry the original publication scripts
draw with). The very same list is rendered to inline SVG for the web view
and to a reportlab canvas for the PDF download, so the download is exactly
what is shown on screen.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

SVG_FONT_STACK = "Arial, Helvetica, sans-serif"

_FONT_CANDIDATES = [
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    (
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ),
    (
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ),
]
_fonts: tuple[str, str] | None = None


def pdf_fonts() -> tuple[str, str]:
    """(regular, bold) font names for the PDF; embeds Arial (or a metric
    clone) when found, else falls back to the built-in Helvetica."""
    global _fonts
    if _fonts is None:
        _fonts = ("Helvetica", "Helvetica-Bold")
        for regular_path, bold_path in _FONT_CANDIDATES:
            if Path(regular_path).exists() and Path(bold_path).exists():
                pdfmetrics.registerFont(TTFont("ReportRegular", regular_path))
                pdfmetrics.registerFont(TTFont("ReportBold", bold_path))
                _fonts = ("ReportRegular", "ReportBold")
                break
    return _fonts


def _fmt(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".")


@dataclass
class Rect:
    x: float
    y: float
    w: float
    h: float
    fill: str | None = None
    stroke: str | None = None
    stroke_width: float = 0.25
    title: str | None = None


@dataclass
class Circle:
    x: float
    y: float
    r: float
    fill: str | None = None
    stroke: str | None = None
    stroke_width: float = 0.35
    title: str | None = None
    href: str | None = None


@dataclass
class Line:
    x1: float
    y1: float
    x2: float
    y2: float
    stroke: str
    stroke_width: float = 0.25
    dash: tuple[float, float] | None = None


@dataclass
class Text:
    x: float
    y: float
    text: str
    size: float = 6
    bold: bool = False
    color: str = "#111111"
    anchor: str = "start"  # start | middle | end
    href: str | None = None
    rotate: float = 0  # degrees counter-clockwise around (x, y): 90 reads from bottom to top


@dataclass
class Figure:
    width: float
    height: float
    title: str = ""
    items: list = field(default_factory=list)

    def rect(self, *args, **kwargs) -> None:
        self.items.append(Rect(*args, **kwargs))

    def circle(self, *args, **kwargs) -> None:
        self.items.append(Circle(*args, **kwargs))

    def line(self, *args, **kwargs) -> None:
        self.items.append(Line(*args, **kwargs))

    def text(self, *args, **kwargs) -> None:
        self.items.append(Text(*args, **kwargs))

    # ── SVG ──────────────────────────────────────────────────────────

    def to_svg(self, *, css_class: str = "report-figure", style: str = "") -> str:
        h = self.height
        style_attr = f' style="{style}"' if style else ""
        parts = [
            f'<svg class="{css_class}"{style_attr} xmlns="http://www.w3.org/2000/svg" '
            f'viewBox="0 0 {_fmt(self.width)} {_fmt(h)}" role="img" '
            f"aria-label={quoteattr(self.title)} "
            f'font-family="{SVG_FONT_STACK}">'
        ]
        for item in self.items:
            parts.append(self._svg_item(item, h))
        parts.append("</svg>")
        return "".join(parts)

    @staticmethod
    def _svg_item(item, h: float) -> str:
        if isinstance(item, Rect):
            attrs = (
                f'x="{_fmt(item.x)}" y="{_fmt(h - item.y - item.h)}" '
                f'width="{_fmt(item.w)}" height="{_fmt(item.h)}" '
                f'fill="{item.fill or "none"}"'
            )
            if item.stroke:
                attrs += f' stroke="{item.stroke}" stroke-width="{_fmt(item.stroke_width)}"'
            title = f"<title>{escape(item.title)}</title>" if item.title else ""
            return f"<rect {attrs}>{title}</rect>" if title else f"<rect {attrs}/>"
        if isinstance(item, Circle):
            attrs = (
                f'cx="{_fmt(item.x)}" cy="{_fmt(h - item.y)}" r="{_fmt(item.r)}" '
                f'fill="{item.fill or "none"}"'
            )
            if item.stroke:
                attrs += f' stroke="{item.stroke}" stroke-width="{_fmt(item.stroke_width)}"'
            title = f"<title>{escape(item.title)}</title>" if item.title else ""
            element = f"<circle {attrs}>{title}</circle>" if title else f"<circle {attrs}/>"
            if item.href:
                return f'<a href={quoteattr(item.href)} class="report-link">{element}</a>'
            return element
        if isinstance(item, Line):
            attrs = (
                f'x1="{_fmt(item.x1)}" y1="{_fmt(h - item.y1)}" '
                f'x2="{_fmt(item.x2)}" y2="{_fmt(h - item.y2)}" '
                f'stroke="{item.stroke}" stroke-width="{_fmt(item.stroke_width)}"'
            )
            if item.dash:
                attrs += f' stroke-dasharray="{_fmt(item.dash[0])} {_fmt(item.dash[1])}"'
            return f"<line {attrs}/>"
        if isinstance(item, Text):
            weight = ' font-weight="bold"' if item.bold else ""
            turned = (
                f' transform="rotate({_fmt(-item.rotate)} {_fmt(item.x)} {_fmt(h - item.y)})"' if item.rotate else ""
            )
            element = (
                f'<text x="{_fmt(item.x)}" y="{_fmt(h - item.y)}" font-size="{_fmt(item.size)}"'
                f'{weight} fill="{item.color}" text-anchor="{item.anchor}"{turned}>'
                f"{escape(item.text)}</text>"
            )
            if item.href:
                return f'<a href={quoteattr(item.href)} class="report-link">{element}</a>'
            return element
        raise TypeError(f"unknown primitive: {item!r}")

    # ── PDF ──────────────────────────────────────────────────────────

    def draw_pdf(self, c, x: float = 0, y: float = 0) -> None:
        """Draw onto a reportlab canvas with the figure's origin at (x, y)."""
        regular, bold = pdf_fonts()
        c.saveState()
        c.translate(x, y)
        for item in self.items:
            if isinstance(item, (Rect, Circle)):
                if item.fill:
                    c.setFillColor(colors.HexColor(item.fill))
                if item.stroke:
                    c.setStrokeColor(colors.HexColor(item.stroke))
                    c.setLineWidth(item.stroke_width)
                fill, stroke = int(bool(item.fill)), int(bool(item.stroke))
                if isinstance(item, Rect):
                    c.rect(item.x, item.y, item.w, item.h, fill=fill, stroke=stroke)
                else:
                    c.circle(item.x, item.y, item.r, fill=fill, stroke=stroke)
            elif isinstance(item, Line):
                c.setStrokeColor(colors.HexColor(item.stroke))
                c.setLineWidth(item.stroke_width)
                if item.dash:
                    c.setDash(*item.dash)
                c.line(item.x1, item.y1, item.x2, item.y2)
                if item.dash:
                    c.setDash()
            elif isinstance(item, Text):
                c.setFillColor(colors.HexColor(item.color))
                c.setFont(bold if item.bold else regular, item.size)
                x, y = (0, 0) if item.rotate else (item.x, item.y)
                if item.rotate:
                    c.saveState()
                    c.translate(item.x, item.y)
                    c.rotate(item.rotate)
                if item.anchor == "middle":
                    c.drawCentredString(x, y, item.text)
                elif item.anchor == "end":
                    c.drawRightString(x, y, item.text)
                else:
                    c.drawString(x, y, item.text)
                if item.rotate:
                    c.restoreState()
        c.restoreState()


# Figure block on the A4-landscape page: 183 x 150 mm, centred, never stretched.
FIGURE_WIDTH = 183 * mm
FIGURE_HEIGHT = 150 * mm
MM = mm
