"""Assemble figures into an A4-landscape vector PDF (one figure per page)."""

from __future__ import annotations

import io

from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas

from core.reports.figure import Figure

PAGE_SIZE = landscape(A4)


def render_pdf(figures: list[Figure], *, title: str, author: str | None = None) -> bytes:
    buffer = io.BytesIO()
    # Uncompressed streams keep every element an easily editable vector object.
    c = canvas.Canvas(buffer, pagesize=PAGE_SIZE, pageCompression=0)
    c.setTitle(title)
    if author:
        c.setAuthor(author)
    page_width, page_height = PAGE_SIZE
    for figure in figures:
        figure.draw_pdf(c, (page_width - figure.width) / 2, (page_height - figure.height) / 2)
        c.showPage()
    c.save()
    return buffer.getvalue()
