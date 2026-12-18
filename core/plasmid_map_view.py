"""What the circular plasmid map draws: the backbone with its ruler, every annotated feature of the map file as an arc
(stacked into lanes where they share bases, with an arrowhead for the strand) with its name written on it when it fits,
the primer binding sites as thinner chevrons, and the other labels around the circle with radial leader lines. Plain data (SVG path strings and coordinates); the template draws it, a small script
makes it clickable. Positions are those of the SnapGene file: 1-based, inclusive; a segment whose end is before its
start wraps over the origin."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from core.models import PlasmidMap

WIDTH, HEIGHT = 760, 620
CX, CY = WIDTH / 2, HEIGHT / 2
R_BACKBONE = 160.0
R_INNER = R_BACKBONE - 3  # the inner of the two backbone rings (the two strands)
LANE_WIDTH = 13.0
LANE_GAP = 4.0
LANE_OFFSET = 15.0  # backbone to the middle of lane 0
PRIMER_WIDTH = LANE_WIDTH / 2  # a primer is a chevron half as thick as a feature
PRIMER_LANE = PRIMER_WIDTH + 5.0  # radial distance of stacked primer sites (with a clear gap between them)
PRIMER_MIN_PX = 9.0  # a primer site is drawn at least this long, so its arrow can be seen
LABEL_FONT = 10.5  # px of the outside labels (style.css .pm-label text)
LABEL_PAD = 3.0  # space between two outside labels
ARC_FONT = 9.0  # px of a name written on its feature (style.css .pm-arc-label)
LABEL_MAX_CHARS = 26
MARGIN = 10.0

# colour of a feature whose file colour is missing or white (SnapGene leaves many features white)
TYPE_COLORS = {
    "CDS": "#f0b44c",
    "gene": "#f0b44c",
    "promoter": "#7cc576",
    "terminator": "#d9645f",
    "rep_origin": "#f2dc4d",
    "RBS": "#b9bfc6",
    "primer_bind": "#a020f0",
    "tRNA": "#4a86e8",
    "protein_bind": "#5bc0de",
    "regulatory": "#9fd3a0",
    "misc_feature": "#b9bfc6",
}
DEFAULT_COLOR = "#b9bfc6"
PRIMER_COLOR = "#8e3fd6"

_COMPLEMENT = str.maketrans("ACGTUNacgtun", "TGCAANtgcaan")


def reverse_complement(seq: str) -> str:
    return seq.translate(_COMPLEMENT)[::-1]


@dataclass
class MapLabel:
    text: str
    full_text: str
    target: str  # "f<id>" / "p<id>" (the element it belongs to)
    kind: str  # "feature" / "primer"
    angle: float  # where the leader leaves the element (radially outwards)
    anchor_r: float  # radius the leader starts at
    side: int = 0  # 1 = right column, -1 = left column (set from the angle)
    text_anchor: str = "start"  # "start" on the right, "end" on the left (set with the side)
    x: float = 0.0  # the end of the text that faces the circle (text-anchor start on the right, end on the left)
    y: float = 0.0
    width: float = 0.0  # estimated, for the viewBox
    leader: str = ""


@dataclass
class ArcLabel:
    """A feature name written along the feature itself (when the arc is long enough)."""

    target: str
    path_id: str
    path: str
    text: str
    color: str


@dataclass
class MapShape:
    target: str
    kind: str  # "feature" / "primer"
    paths: list[str]
    gap_paths: list[str]
    color: str
    title: str


@dataclass
class MapTick:
    pos: int
    x1: float
    y1: float
    x2: float
    y2: float
    lx: float
    ly: float


@dataclass
class MapLayout:
    """What depends on which of the optional parts are shown (the primers, the labels outside the ring): the labels that are drawn and where, and the visible part of the
    drawing (the viewBox), so the ring is drawn as large as what is shown allows."""

    labels: list[MapLabel] = field(default_factory=list)
    vb_x: float = 0.0
    vb_y: float = 0.0
    vb_w: float = WIDTH
    vb_h: float = HEIGHT


def layout_key(primers: bool, labels: bool) -> str:
    """The key of a layout: "<primers shown><labels shown>" as 1 / 0 (the viewer builds it from its two check boxes)."""
    return f"{int(primers)}{int(labels)}"


@dataclass
class PlasmidMapView:
    width: int
    height: int
    cx: float
    cy: float
    r_backbone: float
    r_inner: float
    bp: int
    topology: str | None
    shapes: list[MapShape] = field(default_factory=list)
    arc_labels: list[ArcLabel] = field(default_factory=list)
    ticks: list[MapTick] = field(default_factory=list)
    details: dict = field(default_factory=dict)  # "f<id>" / "p<id>" -> what the side panel shows when it is clicked
    n_lanes: int = 0
    layouts: dict[str, MapLayout] = field(default_factory=lambda: {layout_key(p, lab): MapLayout() for p in (True, False) for lab in (True, False)})  # by layout_key(primers shown, labels shown)


def _pt(r: float, theta: float) -> tuple[float, float]:
    return CX + r * math.sin(theta), CY - r * math.cos(theta)


def _fmt(x: float, y: float) -> str:
    return f"{x:.2f} {y:.2f}"


def _arc(r: float, t0: float, t1: float, sweep: int) -> str:
    """SVG arc command from the current point to angle t1 on radius r (the path is at t0 already)."""
    large = 1 if abs(t1 - t0) > math.pi else 0
    x, y = _pt(r, t1)
    return f"A {r:.2f} {r:.2f} 0 {large} {sweep} {_fmt(x, y)}"


def _block(r: float, width: float, t0: float, t1: float, arrow: str | None) -> str:
    """A curved block from t0 to t1 (clockwise) on radius r; arrow 'end' / 'start' puts the arrowhead at that end."""
    if t1 - t0 >= 2 * math.pi - 1e-6:  # a whole circle: two half arcs, no arrow
        ro, ri = r + width / 2, r - width / 2
        return (
            f"M {_fmt(*_pt(ro, 0))} {_arc(ro, 0, math.pi, 1)} {_arc(ro, math.pi, 2 * math.pi, 1)} "
            f"M {_fmt(*_pt(ri, 0))} {_arc(ri, 0, math.pi, 1)} {_arc(ri, math.pi, 2 * math.pi, 1)} Z"
        )
    ro, ri = r + width / 2, r - width / 2
    head = min(9.0 / r, 0.6 * (t1 - t0)) if arrow else 0.0
    a0, a1 = (t0 + head, t1) if arrow == "start" else (t0, t1 - head)
    parts = []
    if arrow == "start":
        parts.append(f"M {_fmt(*_pt(r, t0))} L {_fmt(*_pt(ro, a0))}")
    else:
        parts.append(f"M {_fmt(*_pt(ro, a0))}")
    parts.append(_arc(ro, a0, a1, 1))
    if arrow == "end":
        parts.append(f"L {_fmt(*_pt(r, t1))} L {_fmt(*_pt(ri, a1))}")
    else:
        parts.append(f"L {_fmt(*_pt(ri, a1))}")
    parts.append(_arc(ri, a1, a0, 0))
    parts.append("Z")
    return " ".join(parts)


def _interval(start: int, end: int, bp: int) -> tuple[int, int]:
    """[a, b) in 0-based bp; b > bp when the segment wraps over the origin."""
    a = start - 1
    b = end if end >= start else end + bp
    return a, b


def _overlaps(x: tuple[float, float], y: tuple[float, float], bp: int) -> bool:
    return any(x[0] < y[1] + s and y[0] + s < x[1] for s in (-bp, 0, bp))


def _theta(pos: float, bp: int) -> float:
    return 2 * math.pi * pos / bp


def _color(color: str | None, ftype: str | None) -> str:
    if color and color.lower() not in ("#ffffff", "#fff", "white"):
        return color
    return TYPE_COLORS.get(ftype or "", DEFAULT_COLOR)


def _region(seq: str, a: int, b: int) -> str:
    bp = len(seq)
    return seq[a:b] if b <= bp else seq[a:] + seq[: b - bp]


def _tick_step(bp: int) -> int:
    for step in (50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 20000, 50000):
        if bp / step <= 12:
            return step
    return 100000


def _text_width(text: str, font: float) -> float:
    return len(text) * font * 0.56


def _text_color(fill: str) -> str:
    """Dark or white text on a feature, by the brightness of its colour."""
    try:
        r, g, b = (int(fill.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return "#1a1d21"
    return "#1a1d21" if 0.299 * r + 0.587 * g + 0.114 * b > 140 else "#ffffff"


def _arc_text_path(r: float, t0: float, t1: float) -> str:
    """The path a name is written on: clockwise on the upper half, counter-clockwise on the lower half, so it reads
    left to right and upright everywhere."""
    if math.cos((t0 + t1) / 2) >= 0:
        return f"M {_fmt(*_pt(r, t0))} {_arc(r, t0, t1, 1)}"
    return f"M {_fmt(*_pt(r, t1))} {_arc(r, t1, t0, 0)}"


def _spread(want: list[float], gap: float) -> list[float]:
    """1-D positions as close to ``want`` (sorted) as possible with at least ``gap`` between neighbours: neighbours
    that would collide form a group, and a group sits centred on the mean of where its members want to be."""
    groups: list[list[float]] = []  # [first, last, start]
    for i, w in enumerate(want):
        groups.append([i, i, w])
        while len(groups) > 1:
            prev, cur = groups[-2], groups[-1]
            if prev[2] + (prev[1] - prev[0] + 1) * gap <= cur[2]:
                break
            first, last = prev[0], cur[1]
            start = sum(want[k] - (k - first) * gap for k in range(first, last + 1)) / (last - first + 1)
            groups[-2:] = [[first, last, start]]
    pos = [0.0] * len(want)
    for first, last, start in groups:
        for k in range(first, last + 1):
            pos[k] = start + (k - first) * gap
    return pos


def _place_labels(labels: list[MapLabel], r_label: float, r_knee: float) -> None:
    """Labels in two columns, right and left of the circle, in the order of the elements they name. In each column the
    labels are spread vertically just enough not to overlap, each as close to its element as the others allow, and sit
    against the circle (beyond its top / bottom they stack next to the vertical axis). A leader runs radially out of
    the element to a common bend radius, then straight to its label, so leaders keep the order and do not cross."""
    two_pi = 2 * math.pi
    for lab in labels:
        lab.angle %= two_pi
        lab.width = _text_width(lab.text, LABEL_FONT)
    for lab in labels:
        if not lab.side:
            lab.side = 1 if lab.angle < math.pi else -1
        lab.text_anchor = "start" if lab.side == 1 else "end"
    for side in (1, -1):
        col = [lab for lab in labels if lab.side == side]
        if not col:
            continue
        # top to bottom: on the right the angle grows downwards, on the left it shrinks
        col.sort(key=lambda lab: lab.angle if side == 1 else -lab.angle)
        want = [CY - r_label * math.cos(lab.angle) for lab in col]
        ys = _spread(want, LABEL_FONT + LABEL_PAD)
        for lab, y in zip(col, ys):
            dy = y - CY
            dx = math.sqrt(max(r_label * r_label - dy * dy, 0.0))
            knee = _pt(r_knee, lab.angle)
            # against the circle, but never nearer the vertical axis than the bend of its own leader (above / below
            # the circle the leader then goes straight up / down instead of folding back across its neighbours)
            lab.x = CX + side * max(dx, 6.0, side * (knee[0] - CX) + 4.0)
            lab.y = y
            lab.leader = f"M {_fmt(*_pt(lab.anchor_r, lab.angle))} L {_fmt(*knee)} L {_fmt(lab.x - side * 2, y)}"


def build_map_view(m: PlasmidMap, highlight_names: set[str] | None = None) -> PlasmidMapView:
    """The drawing of map ``m`` (its features, segments, qualifiers, primers and sites loaded)."""
    seq = m.sequence
    bp = len(seq)
    view = PlasmidMapView(WIDTH, HEIGHT, CX, CY, R_BACKBONE, R_INNER, bp, m.topology)
    if bp == 0:
        return view
    highlight_names = {n.strip().lower() for n in (highlight_names or set()) if n}

    # features: their span (first to last segment), stacked into lanes, longest first
    items = []
    for f in m.features:
        if not f.segments or (f.type or "") == "source":
            continue
        segs = [(s, *_interval(s.start, s.end, bp)) for s in f.segments]
        a0 = segs[0][1]
        b_last = segs[-1][2]
        if b_last < a0:
            b_last += bp
        span = (a0, max(b_last, a0 + 1))
        items.append((f, segs, span))
    items.sort(key=lambda it: (-(it[2][1] - it[2][0]), it[2][0]))
    lanes: list[list[tuple[float, float]]] = []
    lane_of: dict[int, int] = {}
    # only features that share a base go into different lanes; exactly adjacent ones ([a, b) and [b, c)) share a lane
    for f, _segs, span in items:
        for i, lane in enumerate(lanes):
            if not any(_overlaps(span, other, bp) for other in lane):
                lane.append(span)
                lane_of[f.id] = i
                break
        else:
            lanes.append([span])
            lane_of[f.id] = len(lanes) - 1
    view.n_lanes = len(lanes)
    lane_r = lambda i: R_BACKBONE + LANE_OFFSET + i * (LANE_WIDTH + LANE_GAP)  # noqa: E731
    r_outer = lane_r(max(len(lanes) - 1, 0)) + LANE_WIDTH / 2
    r_primer = r_outer + 5 + PRIMER_WIDTH / 2
    min_angle = 0.012  # very short features (a few bp) still get a visible sliver

    labels: list[MapLabel] = []
    for f, segs, span in sorted(items, key=lambda it: it[2][0]):
        key = f"f{f.id}"
        r = lane_r(lane_of[f.id])
        color = _color(next((s.color for s, *_ in segs if s.color), None), f.type)
        paths, gap_paths = [], []
        body = [(s, a, b) for s, a, b in segs if (s.segment_type or "standard") != "gap"] or segs
        for s, a, b in segs:
            if a < span[0]:
                a, b = a + bp, b + bp
            t0, t1 = _theta(a, bp), _theta(b, bp)
            if t1 - t0 < min_angle:
                mid = (t0 + t1) / 2
                t0, t1 = mid - min_angle / 2, mid + min_angle / 2
            if (s.segment_type or "standard") == "gap":
                gap_paths.append(f"M {_fmt(*_pt(r, t0))} {_arc(r, t0, t1, 1)}")
                continue
            arrow = None
            if f.strand == 1 and s is body[-1][0]:
                arrow = "end"
            elif f.strand == -1 and s is body[0][0]:
                arrow = "start"
            paths.append(_block(r, LANE_WIDTH, t0, t1, arrow))
        length = sum(b - a for _s, a, b in body)
        segs = [[a + bp if a < span[0] else a, b + bp if a < span[0] else b, f.strand or 0] for _s, a, b in body]
        location = ", ".join(f"{s.start}–{s.end}" for s, *_ in body)
        dna = "".join(_region(seq, a, b) for _s, a, b in body)
        if f.strand == -1:
            dna = reverse_complement(dna)
        quals = [(q.key, q.value) for q in f.qualifiers]
        translation = next((v for k, v in quals if k == "translation"), None)
        name = f.name or f.type or "feature"
        view.shapes.append(MapShape(key, "feature", paths, gap_paths, color, f"{name} ({f.type or 'feature'}) {location}"))
        view.details[key] = {
            "kind": "feature",
            "name": name,
            "type": f.type,
            "strand": {1: "+ (forward)", -1: "− (reverse)"}.get(f.strand or 0, "none"),
            "location": location,
            "span": f"{body[0][0].start}–{body[-1][0].end}",  # first to last base (the feature list)
            "wraps": span[1] > bp,
            "length": length,
            "color": color,
            "reading_frame": f.reading_frame,
            "qualifiers": [(k, v) for k, v in quals if k not in ("translation", "label") and not k.startswith("ApEinfo")],
            "translation": translation,
            "sequence": dna,
            "is_trna": name.strip().lower() in highlight_names,
            "segs": segs,  # [a, b, strand]: 0-based, end exclusive, b > bp across the origin (the sequence viewer)
        }
        t_span0, t_span1 = _theta(span[0], bp), _theta(span[1], bp)
        room = r * (t_span1 - t_span0) - (9.0 if f.strand in (1, -1) else 0.0) - 8.0
        if len(body) == 1 and _text_width(name, ARC_FONT) <= room:
            # long enough: the name goes on the feature itself (centred on the part without the arrowhead)
            head = 9.0 / r if f.strand in (1, -1) else 0.0
            a0, a1 = (t_span0 + head, t_span1) if f.strand == -1 else (t_span0, t_span1 - head)
            view.arc_labels.append(ArcLabel(key, f"pm-arc-{key}", _arc_text_path(r, a0, a1), name, _text_color(color)))
        else:
            text = name if len(name) <= LABEL_MAX_CHARS else name[: LABEL_MAX_CHARS - 1] + "…"
            labels.append(MapLabel(text, name, key, "feature", (t_span0 + t_span1) / 2, r + LANE_WIDTH / 2 + 1))

    # primer sites get lanes of their own (outside the features), by the same rule: only sites that overlap stack
    primer_lanes: list[list[tuple[int, int]]] = []
    site_lane: dict[tuple[int, int], int] = {}
    min_bp = PRIMER_MIN_PX / r_primer / (2 * math.pi) * bp  # a short site is drawn this long, so stack by the drawn length
    for p in m.primers:
        for site in p.sites:
            a, b = _interval(site.start, site.end, bp)
            if b - a < min_bp:
                mid = (a + b) / 2
                a, b = mid - min_bp / 2, mid + min_bp / 2
            iv = (a, b)
            for i, lane in enumerate(primer_lanes):
                if not any(_overlaps(iv, other, bp) for other in lane):
                    lane.append(iv)
                    site_lane[(p.id, site.site_no)] = i
                    break
            else:
                primer_lanes.append([iv])
                site_lane[(p.id, site.site_no)] = len(primer_lanes) - 1
    primer_r = lambda i: r_primer + i * PRIMER_LANE  # noqa: E731
    r_primer_outer = primer_r(max(len(primer_lanes) - 1, 0))

    for p in m.primers:
        key = f"p{p.id}"
        paths = []
        sites = []
        segs = []
        for site in p.sites:
            a, b = _interval(site.start, site.end, bp)
            segs.append([a, b, -1 if site.strand == -1 else 1])
            t0, t1 = _theta(a, bp), _theta(b, bp)
            rp = primer_r(site_lane[(p.id, site.site_no)])
            if rp * (t1 - t0) < PRIMER_MIN_PX:
                mid, half = (t0 + t1) / 2, PRIMER_MIN_PX / rp / 2
                t0, t1 = mid - half, mid + half
            paths.append(_block(rp, PRIMER_WIDTH, t0, t1, "start" if site.strand == -1 else "end"))
            sites.append(f"{site.start}–{site.end} ({'−' if site.strand == -1 else '+'})")
            text = p.name or "primer"
            labels.append(MapLabel(
                text if len(text) <= LABEL_MAX_CHARS else text[: LABEL_MAX_CHARS - 1] + "…",
                text, key, "primer", (t0 + t1) / 2, rp + PRIMER_WIDTH / 2 + 1,
            ))
        if not paths:
            continue
        view.shapes.append(MapShape(key, "primer", paths, [], PRIMER_COLOR, f"primer {p.name or ''} {', '.join(sites)}"))
        view.details[key] = {
            "kind": "primer",
            "name": p.name or "primer",
            "type": "primer",
            "location": ", ".join(sites),
            "span": f"{p.sites[0].start}–{p.sites[0].end}" + (f" (+{len(p.sites) - 1})" if len(p.sites) > 1 else ""),
            "length": len(p.sequence),
            "color": PRIMER_COLOR,
            "description": p.description,
            "sequence": p.sequence,
            "segs": segs,
        }

    # one layout for each of the four ways to show the map (primers and outside labels on or off): the labels are placed round the outermost thing that is drawn and the
    # drawing is cropped to what is in it, so with less shown the ring itself is drawn larger
    r_with_primers = r_primer_outer + PRIMER_WIDTH / 2 if m.primers else r_outer
    for show_primers in (True, False):
        for show_labels in (True, False):
            r_top = r_with_primers if show_primers else r_outer
            chosen = [replace(lab) for lab in labels if show_labels and (show_primers or lab.kind != "primer")]
            _place_labels(chosen, r_label=r_top + 22, r_knee=r_top + 8)
            xs = [CX - r_top - 4, CX + r_top + 4]
            ys = [CY - r_top - 4, CY + r_top + 4]
            for lab in chosen:
                xs += [lab.x, lab.x + lab.side * lab.width]
                ys += [lab.y - LABEL_FONT / 2, lab.y + LABEL_FONT / 2]
            x0, y0 = min(xs) - MARGIN, min(ys) - MARGIN
            view.layouts[layout_key(show_primers, show_labels)] = MapLayout(chosen, x0, y0, max(xs) - x0 + MARGIN, max(ys) - y0 + MARGIN)

    step = _tick_step(bp)
    for pos in [1] + list(range(step, bp, step)):
        if pos != 1 and bp - pos < step * 0.4:
            continue  # too close to the origin label
        t = _theta(pos - 1, bp)
        x1, y1 = _pt(R_INNER, t)  # from the inner ring inwards, never into the gap between the two rings
        x2, y2 = _pt(R_INNER - 6, t)
        lx, ly = _pt(R_INNER - 18, t)
        view.ticks.append(MapTick(pos, x1, y1, x2, y2, lx, ly + 3.5))
    return view
