"""The mutation maps page (/synthetases/mutation-map): one map per scaffold, every mutation and loop swap of every synthetase in it, mutations that
disagree with the stored sequences marked (never corrected). AARS_DB_PATH = scratch copy of a database of the current schema."""
import os
import re
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)

from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.main import app
from core.db import engine
from core.models import Synthetase, SynthetaseLoopReplacement, SynthetaseMutation
from core.mutation_map import build_maps, residue_class

client = TestClient(app)
URL = "/api/ui/mutation-map"

with Session(engine) as s:
    n_synthetases = s.scalar(select(func.count()).select_from(Synthetase))
    n_mutations = s.scalar(select(func.count()).select_from(SynthetaseMutation))
    n_loops = s.scalar(select(func.count()).select_from(SynthetaseLoopReplacement))
    maps = build_maps(s)

# --- the page data
r = client.get(URL)
check("the page data is served", r.status_code == 200, r.status_code)
page = r.json()
check("one section per scaffold with synthetases", len(page["maps"]) == len(maps) and len(maps) > 1, (len(page["maps"]), len(maps)))
check("every synthetase is in exactly one map", sum(len(m.rows) for m in maps) == n_synthetases == len({row.synthetase_id for m in maps for row in m.rows}))
check("every mutation is a cell, every loop swap a loop cell",
      sum(len(row.cells) for m in maps for row in m.rows) == n_mutations and sum(len(row.loops) for m in maps for row in m.rows) == n_loops)
check("the page data has them all: a cell per mutation, a loop cell per loop swap",
      sum(len(row["cells"]) for m in page["maps"] for row in m["rows"]) == n_mutations and sum(len(row["loops"]) for m in page["maps"] for row in m["rows"]) == n_loops)
check("one table row per synthetase, each cell with its residue class", sum(len(m["rows"]) for m in page["maps"]) == n_synthetases
      and all(cell["class"] for m in page["maps"] for row in m["rows"] for cell in row["cells"].values()))

# --- the maps
for m in maps:
    positions = [c.position for c in m.columns]
    check(f"{m.scaffold.name}: columns sorted, one per mutated position",
          positions == sorted(set(positions)) and set(positions) == {p for row in m.rows for p in row.cells})
    check(f"{m.scaffold.name}: column counts match the rows", all(c.n == sum(c.position in row.cells for row in m.rows) for c in m.columns))
    check(f"{m.scaffold.name}: wild types come first", all(not row.cells and not row.loops for row in m.rows[: sum(r.is_wildtype for r in m.rows)]))
    if m.reference_name:
        ok = all(c.wildtype is not None for c in m.columns if c.position <= m.reference_length)
        check(f"{m.scaffold.name}: wild-type residues come from the background sequence {m.reference_name}", ok)
check("residue classes", residue_class("K") == "positive" and residue_class("w") == "aromatic" and residue_class("X") == "other" and residue_class(None) == "other")

# --- a mutation that disagrees with the stored sequence is marked, not corrected
with Session(engine) as s:
    mb = next(m for m in maps if m.scaffold.name == "Methanosarcina barkeri PylRS")
    victim = next(row for row in mb.rows if row.cells and not row.loops and row.has_sequence)
    position = next(p for p, cell in victim.cells.items() if not cell.mismatch)
    before = victim.cells[position].mutant
    other = "W" if before != "W" else "F"
    s.execute(update(SynthetaseMutation).where(SynthetaseMutation.synthetase_id == victim.synthetase_id, SynthetaseMutation.position == position)
              .values(mutant_residue=other))
    s.commit()
    changed = next(m for m in build_maps(s) if m.scaffold.id == mb.scaffold.id)
    row = next(r for r in changed.rows if r.synthetase_id == victim.synthetase_id)
    check("a changed mutation is flagged", row.cells[position].mismatch and row.cells[position].mutant == other and "stored sequence" in row.cells[position].note, row.cells[position])
    check("the other mutations of the row are not", all(not cell.mismatch for p, cell in row.cells.items() if p != position))
    check("the page data marks it", any(cell["mismatch"] for m in client.get(URL).json()["maps"] for row in m["rows"] for cell in row["cells"].values()))

finish()
