"""The data behind the mutation maps page: for every parent scaffold, which synthetase carries which mutation (and loop swap), at which position.

The synthetases of a scaffold are numbered like the scaffold, so a map is only meaningful inside one scaffold: the background sequences differ a lot
(PylRS of different organisms, a TyrRS, chimeras). The scaffold's *background sequence* is the sequence of its wild-type synthetase (no mutation, no
loop swap, with a sequence); it gives the wild-type residue of every column. Every mutation is checked against the stored sequences (the mutant residue
in the synthetase's own sequence, the recorded wild-type residue against the background sequence); a mutation that does not agree is drawn anyway and
marked, never corrected. A synthetase with a loop swap is not checked (its sequence is numbered differently after the swap).

Plain functions and dataclasses; the drawing is in ``app/templates/mutation_map.html`` (table) and ``track_svg`` (the strip over the sequence).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from html import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.appsettings import get
from core.master_queries import synthetase_options
from core.models import ParentScaffold, Synthetase

# the classes the residues are coloured by (the usual physico-chemical groups); the key is the css class suffix
RESIDUE_CLASSES = {
    "aliphatic": "AVLIMC",
    "aromatic": "FWYH",
    "polar": "STNQ",
    "positive": "KR",
    "negative": "DE",
    "special": "GP",
}
RESIDUE_CLASS_LABELS = {
    "aliphatic": "aliphatic / sulphur (A V L I M C)",
    "aromatic": "aromatic (F W Y H)",
    "polar": "polar (S T N Q)",
    "positive": "positive (K R)",
    "negative": "negative (D E)",
    "special": "Gly / Pro",
}
_CLASS_OF = {aa: name for name, members in RESIDUE_CLASSES.items() for aa in members}


def residue_class(residue: str | None) -> str:
    return _CLASS_OF.get((residue or "").upper(), "other")


@dataclass
class Cell:
    mutant: str
    designed: bool
    note: str = ""  # why the mutation does not agree with the stored sequences (empty = it does, or it could not be checked)
    checked: bool = False  # compared with the synthetase's own sequence

    @property
    def mismatch(self) -> bool:
        return bool(self.note)


@dataclass
class Column:
    position: int
    wildtype: str | None  # the background sequence's residue (else the recorded one)
    n: int = 0  # synthetases that have a mutation here
    n_designed: int = 0
    mutants: Counter = field(default_factory=Counter)

    @property
    def tooltip(self) -> str:
        found = ", ".join(f"{aa}: {count}" for aa, count in self.mutants.most_common())
        return f"{self.wildtype or '?'}{self.position}: {self.n} synthetase{'s' if self.n != 1 else ''} ({self.n_designed} designed) - {found}"


@dataclass
class Row:
    synthetase_id: int
    name: str
    has_sequence: bool
    cells: dict[int, Cell] = field(default_factory=dict)
    loops: dict[tuple[int, int], str] = field(default_factory=dict)

    @property
    def n_designed(self) -> int:
        return sum(cell.designed for cell in self.cells.values())

    @property
    def n_background(self) -> int:
        return len(self.cells) - self.n_designed

    @property
    def is_wildtype(self) -> bool:
        return self.has_sequence and not self.cells and not self.loops

    @property
    def total(self) -> int:
        return len(self.cells) + len(self.loops)


@dataclass
class ScaffoldMap:
    scaffold: ParentScaffold
    reference_name: str | None  # the wild-type synthetase whose sequence is the background sequence
    reference_length: int | None
    columns: list[Column] = field(default_factory=list)
    loop_columns: list[tuple[int, int]] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)
    track: str = ""  # svg

    @property
    def n_mismatches(self) -> int:
        return sum(cell.mismatch for row in self.rows for cell in row.cells.values())

    @property
    def n_mutations(self) -> int:
        return sum(len(row.cells) for row in self.rows)


def _background(synthetases: list[Synthetase]) -> Synthetase | None:
    for synthetase in sorted(synthetases, key=lambda s: s.name):
        if synthetase.sequence is not None and not synthetase.mutations and not synthetase.loop_replacements:
            return synthetase
    return None


def build_maps(session: Session) -> list[ScaffoldMap]:
    """One map per scaffold that has synthetases, the scaffolds with the most synthetases first."""
    by_scaffold: dict[int, list[Synthetase]] = defaultdict(list)
    for synthetase in session.scalars(select(Synthetase).options(*synthetase_options()).order_by(Synthetase.name)):
        by_scaffold[synthetase.parent_scaffold_id].append(synthetase)
    maps = []
    for scaffold in session.scalars(select(ParentScaffold)):
        members = by_scaffold.get(scaffold.id)
        if members:
            maps.append(_scaffold_map(scaffold, members))
    maps.sort(key=lambda m: (-len(m.rows), m.scaffold.name))
    return maps


def _scaffold_map(scaffold: ParentScaffold, members: list[Synthetase]) -> ScaffoldMap:
    reference = _background(members)
    background = reference.sequence.sequence if reference else None
    result = ScaffoldMap(scaffold, reference.name if reference else None, len(background) if background else None)
    columns: dict[int, Column] = {}
    recorded: dict[int, Counter] = defaultdict(Counter)  # the wild-type residues the mutations record (used when there is no background sequence)
    loops: set[tuple[int, int]] = set()

    for synthetase in members:
        sequence = synthetase.sequence.sequence if synthetase.sequence else None
        row = Row(synthetase.id, synthetase.name, sequence is not None)
        has_loop = bool(synthetase.loop_replacements)
        for mutation in synthetase.mutations:
            note = ""
            checked = sequence is not None and not has_loop
            if checked and not (mutation.position <= len(sequence) and sequence[mutation.position - 1] == mutation.mutant_residue):
                found = sequence[mutation.position - 1] if mutation.position <= len(sequence) else "end of sequence"
                note = f"the stored sequence of {synthetase.name} has {found} at {mutation.position}, not {mutation.mutant_residue}"
            elif background and mutation.wildtype_residue and mutation.position <= len(background) \
                    and background[mutation.position - 1] != mutation.wildtype_residue:
                note = (f"recorded as {mutation.wildtype_residue}{mutation.position}{mutation.mutant_residue}, but the background sequence "
                        f"({result.reference_name}) has {background[mutation.position - 1]} at {mutation.position}")
            row.cells[mutation.position] = Cell(mutation.mutant_residue, bool(mutation.is_designed), note, checked)
            column = columns.setdefault(mutation.position, Column(mutation.position, None))
            column.n += 1
            column.n_designed += bool(mutation.is_designed)
            column.mutants[mutation.mutant_residue] += 1
            if mutation.wildtype_residue:
                recorded[mutation.position][mutation.wildtype_residue] += 1
        for loop in synthetase.loop_replacements:
            row.loops[(loop.start, loop.end)] = loop.motif
            loops.add((loop.start, loop.end))
        result.rows.append(row)

    for position, column in columns.items():
        if background and position <= len(background):
            column.wildtype = background[position - 1]
        elif recorded[position]:
            column.wildtype = recorded[position].most_common(1)[0][0]
    result.columns = [columns[p] for p in sorted(columns)]
    result.loop_columns = sorted(loops)
    # related synthetases next to each other: wild types first, then by the positions they mutate (lexicographically), then by name
    result.rows.sort(key=lambda r: (tuple(sorted(r.cells)), tuple(sorted(r.loops)), r.name))
    length = result.reference_length or max((c.position for c in result.columns), default=0)
    result.track = track_svg(length, result.columns, result.loop_columns, from_background=result.reference_length is not None)
    return result


def track_svg(length: int, columns: list[Column], loops: list[tuple[int, int]], *, from_background: bool, width: int = 1000) -> str:
    """A strip over the whole sequence: one bar per mutated position (its height is the number of synthetases with a mutation there), the loop swaps as
    shaded spans, and a residue axis."""
    if length <= 0:
        return ""
    left, right, top, bars, axis = 8, 8, 6, 46, 20
    inner = width - left - right
    height = top + bars + axis + 14
    x = lambda position: left + (position - 0.5) / length * inner
    peak = max((c.n for c in columns), default=1)
    base = top + bars
    parts = [f'<svg class="mm-track" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" '
             f'aria-label="Mutated positions along the sequence">']
    for start, end in loops:
        x0, x1 = left + (start - 1) / length * inner, left + end / length * inner
        parts.append(f'<rect class="mm-track-loop" x="{x0:.1f}" y="{top}" width="{x1 - x0:.1f}" height="{bars}"><title>loop swap {start}-{end}</title></rect>')
    parts.append(f'<line class="mm-track-axis" x1="{left}" y1="{base}" x2="{left + inner}" y2="{base}"/>')
    step = get("mutations.tick_step") if length <= get("mutations.long_from") else get("mutations.tick_step_long")  # the settings mutations.*
    for tick in range(0, length + 1, step):
        position = max(tick, 1)
        parts.append(f'<line class="mm-track-axis" x1="{x(position):.1f}" y1="{base}" x2="{x(position):.1f}" y2="{base + 4}"/>'
                     f'<text class="mm-track-text" x="{x(position):.1f}" y="{base + 15}" text-anchor="middle">{tick if tick else 1}</text>')
    for column in columns:
        if column.position > length:
            continue
        h = max(4.0, column.n / peak * (bars - 4))
        parts.append(f'<rect class="mm-track-bar" x="{x(column.position) - 1.1:.1f}" y="{base - h:.1f}" width="2.2" height="{h:.1f}">'
                     f'<title>{escape(column.tooltip)}</title></rect>')
    note = f"residues 1-{length}" + ("" if from_background else " (no wild-type synthetase: up to the last mutated position)")
    parts.append(f'<text class="mm-track-text" x="{left + inner}" y="{height - 1}" text-anchor="end">{escape(note)}; bar height = synthetases with a mutation there (max {peak})</text>')
    parts.append("</svg>")
    return "".join(parts)
