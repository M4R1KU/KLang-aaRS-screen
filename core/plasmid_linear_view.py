"""What the linear plasmid map draws (the reporter page's "linear" view, beside the circular one in plasmid_map_view):
the sequence as a horizontal backbone with a ruler under it, the features as bars above it (stacked into lanes where
they share bases, arrowheads for the strand, the name inside the bar when it fits), the primer sites as thinner bars
above the features, and the other names on rows above everything with vertical leaders. A feature that wraps over
the origin is drawn as two pieces, at the end and at the start. Plain data; the template draws it."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from core.models import PlasmidMap
from core.plasmid_map_view import (
    ARC_FONT,
    LABEL_FONT,
    LABEL_MAX_CHARS,
    LANE_GAP,
    LANE_WIDTH,
    PRIMER_COLOR,
    PRIMER_WIDTH,
    MapShape,
    _color,
    _interval,
    _text_color,
    _text_width,
    _tick_step,
    layout_key,
)

WIDTH = 720.0  # about the width of the map panel on a wide screen, so the labels keep their size
MARGIN = 16.0
BACKBONE_GAP = 10.0  # backbone to the bottom of lane 0
PRIMER_GAP = 5.0  # between the features and the primers, and between stacked primers
ROW_HEIGHT = LABEL_FONT + 3.5  # one row of outside labels
MIN_FEATURE_PX = 2.0
MIN_PRIMER_PX = 6.0
HEAD_PX = 7.0


@dataclass
class LinearLabel:
    text: str
    full_text: str
    target: str
    kind: str  # "feature" / "primer"
    mid: float  # x of the element (the leader is vertical there)
    top: float  # y of the element's top edge (the leader starts there)
    width: float
    x: float = 0.0  # where the text starts (anchor "start") or ends (anchor "end"), right beside its leader
    y: float = 0.0
    anchor: str = "start"  # the preferred reading direction ("start": to the right of the leader)
    placed_anchor: str = "start"  # the one it got
    leader: str = ""


@dataclass
class InlineLabel:
    target: str
    x: float
    y: float
    text: str
    color: str


@dataclass
class LinearTick:
    pos: int
    x: float


@dataclass
class LinearLayout:
    """What depends on which of the optional parts are shown (the primers, the labels above the map): the labels that are drawn and where, and the visible part of the drawing
    (the viewBox), so nothing is left empty above the map."""

    labels: list[LinearLabel] = field(default_factory=list)
    vb_x: float = 0.0
    vb_y: float = 0.0
    vb_w: float = WIDTH
    vb_h: float = 100.0


@dataclass
class LinearMapView:
    bp: int
    x0: float = MARGIN
    x1: float = WIDTH - MARGIN
    shapes: list[MapShape] = field(default_factory=list)
    inline_labels: list[InlineLabel] = field(default_factory=list)
    ticks: list[LinearTick] = field(default_factory=list)
    layouts: dict[str, LinearLayout] = field(default_factory=lambda: {layout_key(p, lab): LinearLayout() for p in (True, False) for lab in (True, False)})  # by layout_key(primers, labels)


def _pieces(a: float, b: float, bp: int) -> list[tuple[float, float, bool, bool]]:
    """[a, b) (b > bp across the origin) as linear pieces, each with whether it holds the real start / end."""
    if b <= bp:
        return [(a, b, True, True)]
    return [(a, bp, True, False), (0, b - bp, False, True)]


def _bar(x0: float, x1: float, yc: float, h: float, arrow: str | None) -> str:
    """A horizontal bar; arrow 'end' / 'start' puts the arrowhead at the right / left end."""
    head = min(HEAD_PX, 0.6 * (x1 - x0)) if arrow else 0.0
    t, b = yc - h / 2, yc + h / 2
    if arrow == "end":
        return f"M {x0:.2f} {t:.2f} L {x1 - head:.2f} {t:.2f} L {x1:.2f} {yc:.2f} L {x1 - head:.2f} {b:.2f} L {x0:.2f} {b:.2f} Z"
    if arrow == "start":
        return f"M {x0:.2f} {yc:.2f} L {x0 + head:.2f} {t:.2f} L {x1:.2f} {t:.2f} L {x1:.2f} {b:.2f} L {x0 + head:.2f} {b:.2f} Z"
    return f"M {x0:.2f} {t:.2f} L {x1:.2f} {t:.2f} L {x1:.2f} {b:.2f} L {x0:.2f} {b:.2f} Z"


def _lanes(items: list[tuple[str, list[tuple[float, float]]]]) -> dict[str, int]:
    """Lane of every item (a key and its pieces), in the given order: the first lane where none of its pieces shares a
    position with what is already there (exactly adjacent pieces share a lane)."""
    lanes: list[list[tuple[float, float]]] = []
    lane_of: dict[str, int] = {}
    for key, pieces in items:
        for i, lane in enumerate(lanes):
            if not any(a < d and c < b for a, b in pieces for c, d in lane):
                lane.extend(pieces)
                lane_of[key] = i
                break
        else:
            lanes.append(list(pieces))
            lane_of[key] = len(lanes) - 1
    return lane_of


def _text_box(lab: LinearLabel, anchor: str) -> tuple[float, float, float]:
    """x of the text and its box for a reading direction; the box starts just beside the leader, so labels at the same
    place can share the leader's line."""
    if anchor == "start":
        return lab.mid + 2, lab.mid + 1, lab.mid + 2 + lab.width + 4
    return lab.mid - 2, lab.mid - 2 - lab.width - 4, lab.mid - 1


def _place_labels(labels: list[LinearLabel], y_first_row: float) -> None:
    """Labels on rows above the map, each beside its own vertical leader (the text reads to the right of it, or to the
    left near the right edge or where that keeps the rows lower).

    The x of every leader is known before anything is placed, so a leader can only end up running through a label if
    that label's text covers its x and sits on a lower row. To rule that out, the next label placed is always one whose
    text (in one of its two reading directions, the preferred first) covers the x of no label that is still unplaced:
    the leaders under it are then all known, and it goes on the lowest row where it overlaps no label and no leader.
    Right-reading labels are preferred from right to left, which builds crowded stretches into a staircase rising to
    the left. Only if no label qualifies (texts that cover each other's leaders in both directions) one is placed
    anyway and its leader may cross."""
    for lab in labels:
        lab.anchor = "start" if lab.mid + 2 + lab.width <= WIDTH - MARGIN / 2 else "end"
    order = sorted((lab for lab in labels if lab.anchor == "start"), key=lambda lab: -lab.mid)
    order += sorted((lab for lab in labels if lab.anchor == "end"), key=lambda lab: lab.mid)
    rows: list[dict[str, list]] = []

    def free(r: int, lo: float, hi: float) -> bool:
        if r >= len(rows):
            return True
        row = rows[r]
        return not any(lo < b and a < hi for a, b in row["labels"]) and not any(lo <= x <= hi for x in row["leaders"])

    def directions(lab: LinearLabel) -> list[str]:
        return [a for a in (lab.anchor, "end" if lab.anchor == "start" else "start")
                if MARGIN / 2 <= _text_box(lab, a)[1] and _text_box(lab, a)[2] <= WIDTH - MARGIN / 2]

    unplaced = list(order)
    while unplaced:
        pick = None
        for lab in unplaced:
            for anchor in directions(lab):
                _x, lo, hi = _text_box(lab, anchor)
                if not any(other is not lab and lo <= other.mid <= hi for other in unplaced):
                    pick = (lab, anchor)
                    break
            if pick:
                break
        if pick is None:  # every remaining text covers another remaining leader: accept a crossing
            pick = (unplaced[0], (directions(unplaced[0]) or [unplaced[0].anchor])[0])
        lab, anchor = pick
        unplaced.remove(lab)
        x, lo, hi = _text_box(lab, anchor)
        # below the first row (from below) that has a label over this leader, if any
        blocked = next((k for k in range(len(rows)) if any(a <= lab.mid <= b for a, b in rows[k]["labels"])), None)
        r = next((k for k in range(len(rows) + 1 if blocked is None else blocked) if free(k, lo, hi)), None)
        if r is None:
            r = next(k for k in range(len(rows) + 1) if free(k, lo, hi))
        while r >= len(rows):
            rows.append({"labels": [], "leaders": []})
        rows[r]["labels"].append((lo, hi))
        for k in range(r):
            rows[k]["leaders"].append(lab.mid)
        lab.x, lab.placed_anchor = x, anchor
        lab.y = y_first_row - r * ROW_HEIGHT
        lab.leader = f"M {lab.mid:.2f} {lab.top:.2f} L {lab.mid:.2f} {lab.y + LABEL_FONT / 2:.2f}"


def build_linear_view(m: PlasmidMap) -> LinearMapView:
    """The linear drawing of map ``m`` (its features, segments and primers loaded); the targets ("f<id>" / "p<id>")
    are those of build_map_view, so both views share one selection."""
    seq = m.sequence
    bp = len(seq)
    view = LinearMapView(bp)
    if bp == 0:
        return view
    scale = (WIDTH - 2 * MARGIN) / bp
    X = lambda pos: MARGIN + pos * scale  # noqa: E731

    # features: every non-gap segment as pieces; one lane per feature, longest first
    feats = []
    for f in m.features:
        if not f.segments or (f.type or "") == "source":
            continue
        segs = [s for s in f.segments if (s.segment_type or "standard") != "gap"] or list(f.segments)
        parts = []
        for i, s in enumerate(segs):
            a, b = _interval(s.start, s.end, bp)
            for pa, pb, has_start, has_end in _pieces(a, b, bp):
                parts.append((pa, pb, has_start and i == 0, has_end and i == len(segs) - 1))
        color = _color(next((s.color for s in f.segments if s.color), None), f.type)
        feats.append((f, parts, color))
    feats.sort(key=lambda it: -sum(b - a for a, b, *_ in it[1]))
    lane_of = _lanes([(f"f{f.id}", [(a, b) for a, b, *_ in parts]) for f, parts, _c in feats])
    n_lanes = max(lane_of.values(), default=-1) + 1
    lane_y = lambda i: -(BACKBONE_GAP + LANE_WIDTH / 2 + i * (LANE_WIDTH + LANE_GAP))  # noqa: E731
    top_features = -(BACKBONE_GAP + n_lanes * (LANE_WIDTH + LANE_GAP)) + LANE_GAP if n_lanes else -BACKBONE_GAP

    labels: list[LinearLabel] = []
    for f, parts, color in sorted(feats, key=lambda it: it[1][0][0]):
        key = f"f{f.id}"
        yc = lane_y(lane_of[key])
        paths = []
        drawn = []
        for a, b, has_start, has_end in parts:
            x0, x1 = X(a), X(b)
            if x1 - x0 < MIN_FEATURE_PX:
                mid = (x0 + x1) / 2
                x0, x1 = mid - MIN_FEATURE_PX / 2, mid + MIN_FEATURE_PX / 2
            arrow = "end" if f.strand == 1 and has_end else "start" if f.strand == -1 and has_start else None
            paths.append(_bar(x0, x1, yc, LANE_WIDTH, arrow))
            drawn.append((x0, x1, arrow))
        name = f.name or f.type or "feature"
        location = ", ".join(f"{s.start}–{s.end}" for s in f.segments if (s.segment_type or "standard") != "gap")
        view.shapes.append(MapShape(key, "feature", paths, [], color, f"{name} ({f.type or 'feature'}) {location}"))
        x0, x1, arrow = max(drawn, key=lambda d: d[1] - d[0])
        head = min(HEAD_PX, 0.6 * (x1 - x0)) if arrow else 0.0
        body0, body1 = (x0 + head, x1) if arrow == "start" else (x0, x1 - head)
        if _text_width(name, ARC_FONT) + 8 <= body1 - body0:
            view.inline_labels.append(InlineLabel(key, (body0 + body1) / 2, yc, name, _text_color(color)))
        else:
            text = name if len(name) <= LABEL_MAX_CHARS else name[: LABEL_MAX_CHARS - 1] + "…"
            labels.append(LinearLabel(text, name, key, "feature", (x0 + x1) / 2, yc - LANE_WIDTH / 2, _text_width(text, LABEL_FONT)))

    # primers: above the features, stacked by their drawn length
    sites = []
    for p in m.primers:
        for site in p.sites:
            a, b = _interval(site.start, site.end, bp)
            for pa, pb, has_start, has_end in _pieces(a, b, bp):
                x0, x1 = X(pa), X(pb)
                if x1 - x0 < MIN_PRIMER_PX:
                    mid = (x0 + x1) / 2
                    x0, x1 = mid - MIN_PRIMER_PX / 2, mid + MIN_PRIMER_PX / 2
                arrow = "start" if site.strand == -1 and has_start else "end" if site.strand != -1 and has_end else None
                sites.append((p, f"p{p.id}:{site.site_no}:{pa}", x0, x1, arrow))
    primer_lane = _lanes([(k, [(x0, x1)]) for _p, k, x0, x1, _a in sites])
    n_primer_lanes = max(primer_lane.values(), default=-1) + 1
    primer_y = lambda j: top_features - PRIMER_GAP - PRIMER_WIDTH / 2 - j * (PRIMER_WIDTH + PRIMER_GAP)  # noqa: E731
    by_primer: dict[int, list] = {}
    for p, k, x0, x1, arrow in sites:
        yc = primer_y(primer_lane[k])
        by_primer.setdefault(p.id, [p, []])[1].append(_bar(x0, x1, yc, PRIMER_WIDTH, arrow))
        text = p.name or "primer"
        labels.append(LinearLabel(
            text if len(text) <= LABEL_MAX_CHARS else text[: LABEL_MAX_CHARS - 1] + "…",
            text, f"p{p.id}", "primer", (x0 + x1) / 2, yc - PRIMER_WIDTH / 2, _text_width(text, LABEL_FONT),
        ))
    for p, paths in by_primer.values():
        where = ", ".join(f"{s.start}–{s.end}" for s in p.sites)
        view.shapes.append(MapShape(f"p{p.id}", "primer", paths, [], PRIMER_COLOR, f"primer {p.name or ''} {where}"))

    # one layout for each of the four ways to show the map (primers and labels on or off): the label rows start above what is drawn, and the drawing is cropped to it
    top_with_primers = primer_y(n_primer_lanes - 1) - PRIMER_WIDTH / 2 if n_primer_lanes else top_features
    for show_primers in (True, False):
        for show_labels in (True, False):
            top = top_with_primers if show_primers else top_features
            chosen = [replace(lab) for lab in labels if show_labels and (show_primers or lab.kind != "primer")]
            _place_labels(chosen, top - 10 - LABEL_FONT / 2)
            y_min = min([lab.y - LABEL_FONT for lab in chosen] + [top - 4])
            vb_y = y_min - 8
            view.layouts[layout_key(show_primers, show_labels)] = LinearLayout(chosen, 0.0, vb_y, WIDTH, 30 - vb_y)  # the ruler numbers end at about y = 24

    step = _tick_step(bp)
    view.ticks = [LinearTick(pos, X(pos - 1)) for pos in [1] + list(range(step, bp + 1, step))]
    return view
