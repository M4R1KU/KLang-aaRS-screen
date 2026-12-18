#!/usr/bin/env python3
"""Generate 2D structure images for all substrates with a SMILES code.

Renders each substrate's SMILES to an SVG under data/substrate_structures/
and sets Substrate.structure_image_path accordingly. Substrates without a
(parseable) SMILES are left without an image.

Safe to re-run: images and paths are fully regenerated from the current
SMILES each time.

Usage:
    python scripts/generate_structure_images.py
"""

from __future__ import annotations


import _bootstrap  # noqa: F401  (puts the project root on sys.path)

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.db import engine
from core.models import Substrate
from core.structures import generate_structure_image


def main() -> None:
    with Session(engine) as session:
        substrates = session.scalars(select(Substrate).order_by(Substrate.id)).all()

        generated = 0
        skipped = 0
        for substrate in substrates:
            path = generate_structure_image(substrate.id, substrate.smiles)
            substrate.structure_image_path = path
            if path:
                generated += 1
            else:
                skipped += 1

        session.commit()

    print(f"Generated {generated} structure image(s), skipped {skipped} substrate(s) without usable SMILES.")


if __name__ == "__main__":
    main()
