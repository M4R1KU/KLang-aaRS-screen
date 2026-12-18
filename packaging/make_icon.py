"""Draws the icon of the app: a microplate that fills the whole icon (16 wells, some of them lit like GFP). With ``AMINO_ACID = True`` the skeletal formula of an amino
acid (phenylalanine) is drawn in black in front of it (the icon had that for a while; it was too busy at small sizes).

    uv run python packaging/make_icon.py

Writes packaging/icon.ico (16 to 256 px, for the Windows exe, the installer and the shortcuts), packaging/icon.icns (the macOS app), packaging/icon.png (512 px; the Linux desktop entry) and frontend/public/favicon.png. The files are
committed, so this only has to be run to change the picture. Needs Pillow (comes with RDKit).
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
S = 2048  # drawn this large, then scaled down
AMINO_ACID = False
WHITE = (255, 255, 255, 255)
BLACK = (17, 17, 17, 255)
FONT = "C:/Windows/Fonts/segoeuib.ttf"

# the amino acid, in bond lengths (y up): H2N-CH(CH2-Ph)-C(=O)OH
ATOMS = {
    "N": (0.0, 0.0), "CA": (0.866, 0.5), "C": (1.732, 0.0), "O": (1.732, -1.0), "OH": (2.598, 0.5),
    "CB": (0.866, 1.5),
    "R1": (1.732, 2.0), "R2": (2.598, 1.5), "R3": (3.464, 2.0), "R4": (3.464, 3.0), "R5": (2.598, 3.5), "R6": (1.732, 3.0),
}
BONDS = [("N", "CA", 1), ("CA", "C", 1), ("C", "O", 2), ("C", "OH", 1), ("CA", "CB", 1), ("CB", "R1", 1),
         ("R1", "R2", 2), ("R2", "R3", 1), ("R3", "R4", 2), ("R4", "R5", 1), ("R5", "R6", 2), ("R6", "R1", 1)]
LABELS = {"N": ("H2N", "right"), "O": ("O", "center"), "OH": ("OH", "left")}
RING = ["R1", "R2", "R3", "R4", "R5", "R6"]


def draw_label(draw: ImageDraw.ImageDraw, text: str, colour, anchor: str, x: float, y: float, size: int, halo: int = 0) -> None:
    """A label at (x, y) (the atom): digits are subscripts; `anchor` says which side of the text the atom is on."""
    big, small = ImageFont.truetype(FONT, size), ImageFont.truetype(FONT, int(size * 0.62))
    parts = [(c, small if c.isdigit() else big, c.isdigit()) for c in text]
    widths = [draw.textlength(c, font=f) for c, f, _ in parts]
    atom_index = next(i for i, (c, _, sub) in enumerate(parts) if c in "NO")
    atom_x = sum(widths[:atom_index]) + widths[atom_index] / 2
    left = x - (atom_x if anchor in ("right", "left", "center") else 0)
    cursor = left
    for (c, font, sub), width in zip(parts, widths):
        draw.text((cursor, y + (size * 0.22 if sub else 0)), c, font=font, fill=colour, anchor="lm", stroke_width=halo, stroke_fill=colour)
        cursor += width


def structure(layer: Image.Image, scale: float, origin: tuple[float, float], weight: float = 1.0, ink=BLACK, halo: int = 0) -> None:
    """The formula in `ink`; `halo` makes every line and letter that much wider all round (drawn first in white, under the black ones, it keeps them readable over the wells)."""
    draw = ImageDraw.Draw(layer)
    pos = {name: (origin[0] + x * scale, origin[1] - y * scale) for name, (x, y) in ATOMS.items()}
    line = int(scale * 0.085 * weight) + 2 * halo  # a heavier stroke for the small sizes
    gap = scale * 0.30  # the bonds stop before a label
    centre = (sum(pos[a][0] for a in RING) / 6, sum(pos[a][1] for a in RING) / 6)

    def trim(a, b):
        """Start and end of the bond a-b, shortened where an end has a label."""
        (x1, y1), (x2, y2) = pos[a], pos[b]
        length = math.hypot(x2 - x1, y2 - y1)
        ux, uy = (x2 - x1) / length, (y2 - y1) / length
        if a in LABELS:
            x1, y1 = x1 + ux * gap, y1 + uy * gap
        if b in LABELS:
            x2, y2 = x2 - ux * gap, y2 - uy * gap
        return (x1, y1), (x2, y2), (ux, uy)

    def stroke(p, q):
        draw.line([p, q], fill=ink, width=line)
        for point in (p, q):  # round ends
            draw.ellipse([point[0] - line / 2, point[1] - line / 2, point[0] + line / 2, point[1] + line / 2], fill=ink)

    for a, b, order in BONDS:
        p, q, (ux, uy) = trim(a, b)
        if order == 1:
            stroke(p, q)
        elif a in RING and b in RING:  # aromatic: the second line inside the ring, shorter
            stroke(p, q)
            nx, ny = -uy, ux
            mid = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
            if (centre[0] - mid[0]) * nx + (centre[1] - mid[1]) * ny < 0:
                nx, ny = -nx, -ny
            off, cut = scale * 0.20, scale * 0.14
            stroke((p[0] + nx * off + ux * cut, p[1] + ny * off + uy * cut), (q[0] + nx * off - ux * cut, q[1] + ny * off - uy * cut))
        else:  # the carbonyl: two parallel lines
            nx, ny = -uy, ux
            off = scale * 0.085
            stroke((p[0] + nx * off, p[1] + ny * off), (q[0] + nx * off, q[1] + ny * off))
            stroke((p[0] - nx * off, p[1] - ny * off), (q[0] - nx * off, q[1] - ny * off))
    for name, (text, anchor) in LABELS.items():
        draw_label(draw, text, ink, anchor, *pos[name], int(scale * 0.46), halo)


def plate(layer: Image.Image) -> None:
    """A 16-well plate (4 x 4) with a cut corner that fills the whole picture; the wells are lit in different strengths like a GFP read-out."""
    m = 24  # the margin all round
    x0 = y0 = m
    x1 = y1 = S - m
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle([x0, y0, x1, y1], radius=210, fill=(246, 250, 248, 255), outline=(150, 176, 168, 255), width=22)
    cut = 330  # the cut corner (top left) that marks well A1
    draw.polygon([(x0 - 4, y0 - 4), (x0 + cut, y0 - 4), (x0 - 4, y0 + cut)], fill=(0, 0, 0, 0))
    draw.line([(x0 + cut - 6, y0 + 4), (x0 + 4, y0 + cut - 6)], fill=(150, 176, 168, 255), width=22)
    cols = rows = 4
    pitch = 430
    gx = gy = (S - (cols - 1) * pitch) / 2
    levels = [[0, 1, 3, 2], [2, 3, 0, 1], [1, 0, 2, 3], [3, 2, 1, 0]]
    colours = {0: ((222, 233, 229), (176, 196, 189)), 1: ((200, 238, 170), (140, 198, 112)), 2: ((132, 222, 84), (74, 168, 42)), 3: ((70, 226, 44), (28, 152, 20))}
    for r in range(rows):
        for c in range(cols):
            cx, cy = gx + c * pitch, gy + r * pitch
            fill, edge = colours[levels[r][c]]
            if levels[r][c] >= 2:  # a glow around a bright well
                glow = Image.new("RGBA", layer.size, (0, 0, 0, 0))
                ImageDraw.Draw(glow).ellipse([cx - 215, cy - 215, cx + 215, cy + 215], fill=fill + (170,))
                layer.alpha_composite(glow.filter(ImageFilter.GaussianBlur(26)))
                draw = ImageDraw.Draw(layer)
            draw.ellipse([cx - 180, cy - 180, cx + 180, cy + 180], fill=edge + (255,))
            draw.ellipse([cx - 150, cy - 150, cx + 150, cy + 150], fill=fill + (255,))


def render(weight: float = 1.0) -> Image.Image:
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    plate(layer)
    if AMINO_ACID:
        halo = int(26 * min(weight, 1.6))
        structure(layer, 370, (495, 1421), weight, WHITE, halo)  # under: a white outline
        structure(layer, 370, (495, 1421), weight, BLACK)
    return layer


def main() -> None:
    big = render()
    big.resize((512, 512), Image.LANCZOS).save(ROOT / "packaging" / "icon.png")
    big.resize((1024, 1024), Image.LANCZOS).save(ROOT / "packaging" / "icon.icns")  # Pillow writes every size of an icns from this one
    big.resize((128, 128), Image.LANCZOS).save(ROOT / "frontend" / "public" / "favicon.png")
    # one frame per size; the small ones are drawn with heavier lines, or the bonds vanish
    weights = {16: 3.4, 24: 3.0, 32: 2.6, 48: 1.9, 64: 1.5, 128: 1.15, 256: 1.0}
    frames = {size: render(weight if AMINO_ACID else 1.0).resize((size, size), Image.LANCZOS) for size, weight in weights.items()}
    order = sorted(frames, reverse=True)
    frames[order[0]].save(ROOT / "packaging" / "icon.ico", sizes=[(s, s) for s in order], append_images=[frames[s] for s in order[1:]])
    print("packaging/icon.ico, packaging/icon.icns, packaging/icon.png, frontend/public/favicon.png")


if __name__ == "__main__":
    main()
