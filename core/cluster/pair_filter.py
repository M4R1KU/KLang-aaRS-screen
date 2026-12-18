"""A composable filter for the pairs that get cluster jobs (the alternative to the fixed selectors of ``selection.py``).

A filter works on three levels, and every level that is left at its default lets everything through:

    synthetase   origin organism, parent scaffold, wild type or variant, name
    substrate    with a substrate / without any substrate / either; parent amino acid, name
    pair         tested in the lab, literature calls (active / inactive), Boltz jobs (none yet / has one / outdated / predictions missing)

``filter_pairs`` returns the pairs that pass every level. A pair that already has a job **in the campaign** is not left out (unless the job filter says so): the job
creator skips existing job folders by itself, so the count of a filter is the number of pairs it describes, whatever has been made of them yet.
Pairs that match but cannot be made (a synthetase without a protein sequence or tRNA, a substrate without a SMILES) are counted apart in ``left_out``.

The fixed selectors are special cases of a filter (``PRESETS``); ``tests/test_pair_filter.py`` checks that they select the same pairs.

The ``outdated`` and ``missing`` job filters take the pairs from the jobs in the database (``outdated_jobs`` / ``jobs_with_missing_predictions`` of ``selection.py``, of one
campaign), which are made again as they were; the other levels then filter those.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field, fields, replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.boltz.jobs import default_campaign
from core.cluster.selection import (
    Pair,
    _pairs_with_jobs,
    jobs_with_missing_predictions,
    outdated_jobs,
)
from core.models import ParentScaffold, Substrate, Synthetase, SynthetaseSequence, SynthetaseSubstrateActivity
from core.prediction.errors import BoltzError
from core.prediction.spec import NO_SUBSTRATE, NO_SUBSTRATE_LABEL
from core.prediction.trna import synthetases_with_trna
from core.queries import list_tried_pairs

UNKNOWN_ORGANISM = "(unknown)"  # in `organisms`: the scaffolds that have no organism

WILDTYPES = ("any", "only", "exclude")
SUBSTRATES = ("with", "without", "either")
LAB = ("any", "tested", "untested")
LITERATURE = ("any", "called", "active", "inactive", "none")
JOBS = ("any", "none", "has", "outdated", "missing")

LABELS = {
    "wildtype": {"any": "wild type or variant", "only": "wild type only", "exclude": "variants only"},
    "substrate": {"with": "with a substrate", "without": "without any substrate (protein and tRNA only)", "either": "with or without a substrate"},
    "lab": {"any": "any", "tested": "tested in the lab", "untested": "not tested in the lab"},
    "literature": {"any": "any", "called": "has a literature call", "active": "has an active call", "inactive": "has an inactive call", "none": "no literature call"},
    "jobs": {"any": "any", "none": "no Boltz job yet", "has": "has a Boltz job", "outdated": "outdated job (made again)", "missing": "predictions missing (written again)"},
}


@dataclass(frozen=True)
class PairFilter:
    # -- the synthetase
    organisms: tuple[str, ...] = ()  # origin organisms of the parent scaffold (UNKNOWN_ORGANISM for none); empty = any
    scaffolds: tuple[str, ...] = ()  # parent scaffold names; empty = any
    wildtype: str = "any"
    synthetase: str = ""  # the name contains (case-insensitive)
    # -- the substrate
    substrate: str = "with"
    derived_from: tuple[str, ...] = ()  # parent amino acids; empty = any
    substrate_name: str = ""  # the abbreviation or full name contains
    # -- the pair
    lab: str = "any"
    literature: str = "any"
    jobs: str = "any"

    # -- reading and writing ------------------------------------------------------------------------------------------------

    @classmethod
    def from_dict(cls, raw: dict) -> "PairFilter":
        """A filter from its dict (what ``to_dict`` writes); BoltzError for a key or value it does not know."""
        if not isinstance(raw, dict):
            raise BoltzError("the pair filter must be a JSON object")
        known = {f.name: f for f in fields(cls)}
        values: dict = {}
        for key, value in raw.items():
            if key not in known:
                raise BoltzError(f"pair filter: unknown key '{key}' (known: {', '.join(known)})")
            if isinstance(getattr(cls, key), tuple):
                if isinstance(value, str):
                    value = [value]
                if not isinstance(value, (list, tuple)) or not all(isinstance(v, str) for v in value):
                    raise BoltzError(f"pair filter: '{key}' must be a list of names")
                values[key] = tuple(dict.fromkeys(v.strip() for v in value if v.strip()))
            else:
                if not isinstance(value, str):
                    raise BoltzError(f"pair filter: '{key}' must be text")
                values[key] = value.strip()
        choices = {"wildtype": WILDTYPES, "substrate": SUBSTRATES, "lab": LAB, "literature": LITERATURE, "jobs": JOBS}
        for key, allowed in choices.items():
            if key in values and values[key] not in allowed:
                raise BoltzError(f"pair filter: '{key}' is '{values[key]}', not one of {', '.join(allowed)}")
        return cls(**values)

    @classmethod
    def from_json(cls, text: str) -> "PairFilter":
        try:
            raw = json.loads(text) if text.strip() else {}
        except ValueError as exc:
            raise BoltzError(f"pair filter: not valid JSON ({exc})") from exc
        return cls.from_dict(raw)

    def to_dict(self) -> dict:
        """Only what differs from the defaults (an empty dict is the filter that lets every pair with a substrate through)."""
        default = PairFilter()
        return {f.name: list(getattr(self, f.name)) if isinstance(getattr(self, f.name), tuple) else getattr(self, f.name)
                for f in fields(self) if getattr(self, f.name) != getattr(default, f.name)}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)

    # -- what it means -------------------------------------------------------------------------------------------------------

    @property
    def synthetase_active(self) -> bool:
        return bool(self.organisms or self.scaffolds or self.wildtype != "any" or self.synthetase)

    @property
    def substrate_level_active(self) -> bool:
        """A filter on the substrate itself (a pair without a substrate cannot pass it)."""
        return bool(self.derived_from or self.substrate_name)

    @property
    def pair_level_active(self) -> bool:
        return self.lab != "any" or self.literature != "any" or self.jobs != "any"

    @property
    def needs_a_substrate(self) -> bool:
        """A pair without a substrate cannot be tested, have a literature call or be of a parent amino acid."""
        return self.substrate_level_active or self.lab != "any" or self.literature != "any"

    def effective(self) -> "PairFilter":
        """The filter as it is applied: for jobs without any substrate the filters on the substrate, the lab and the literature do not apply."""
        if self.substrate != "without":
            return self
        return replace(self, derived_from=(), substrate_name="", lab="any", literature="any")

    def describe(self) -> str:
        """The filter in words, e.g. 'tested in the lab; wild type only; no Boltz job yet' (kept in the reason of each job)."""
        f = self.effective()
        parts = []
        if f.organisms:
            parts.append("organism " + ", ".join(f.organisms))
        if f.scaffolds:
            parts.append("scaffold " + ", ".join(f.scaffolds))
        if f.wildtype != "any":
            parts.append(LABELS["wildtype"][f.wildtype])
        if f.synthetase:
            parts.append(f"synthetase name contains '{f.synthetase}'")
        if f.substrate != "with":
            parts.append(LABELS["substrate"][f.substrate])
        if f.derived_from:
            parts.append("derived from " + ", ".join(f.derived_from))
        if f.substrate_name:
            parts.append(f"substrate name contains '{f.substrate_name}'")
        for key in ("lab", "literature", "jobs"):
            if getattr(f, key) != "any":
                parts.append(LABELS[key][getattr(f, key)])
        return "; ".join(parts) or "every synthetase with every substrate"


# the fixed selectors of selection.py as filters (the job-based ones also pick the pairs without a substrate, as they always did)
PRESETS: dict[str, dict] = {
    "tested": {"lab": "tested"},
    "all": {},
    "without_jobs": {"jobs": "none"},
    "tested_without_jobs": {"lab": "tested", "jobs": "none"},
    "outdated_jobs": {"jobs": "outdated", "substrate": "either"},
    "literature_activity": {"literature": "called"},
    "no_substrate": {"substrate": "without"},
    "no_substrate_without_jobs": {"substrate": "without", "jobs": "none"},
    "no_substrate_scaffolds": {"substrate": "without", "wildtype": "only"},
    "missing_predictions": {"jobs": "missing", "substrate": "either"},
}


# ---------------------------------------------------------------------------
# the data a filter reads
# ---------------------------------------------------------------------------


@dataclass
class _Synthetase:
    id: int
    name: str
    organism: str
    scaffold: str
    wildtype: bool
    reason: str | None  # why no job can be made for it (None = it can)


@dataclass
class _Substrate:
    id: int
    label: str
    names: str  # lower case abbreviation and full name, for 'contains'
    derived_from: str | None
    has_smiles: bool


@dataclass
class FilterOptions:
    """What the filter form offers (with the number of synthetases / substrates that have each)."""

    organisms: list[tuple[str, int]] = field(default_factory=list)
    scaffolds: list[tuple[str, int]] = field(default_factory=list)
    derived_from: list[tuple[str, int]] = field(default_factory=list)
    n_synthetases: int = 0
    n_substrates: int = 0


@dataclass
class PairSelection:
    pairs: list[Pair]  # all of them; with ``materialize=False`` only the first few (examples), the number is ``count``
    left_out: dict[str, int]  # matching pairs that cannot be made, by reason
    levels: list[dict]  # the number of pairs after each level that has a filter: {"level", "label", "count"}
    n_synthetases: int  # synthetases among the pairs
    n_substrates: int
    count: int = -1  # the number of pairs (-1: the length of `pairs`)

    def __post_init__(self) -> None:
        if self.count < 0:
            self.count = len(self.pairs)


EXAMPLES = 5  # the pairs kept when only the count is wanted


def _load(session: Session) -> tuple[list[_Synthetase], list[_Substrate]]:
    with_protein = set(session.scalars(select(SynthetaseSequence.synthetase_id)))
    with_trna = synthetases_with_trna(session)
    wild = set(session.scalars(select(Synthetase.id).where(Synthetase.is_wildtype)))
    synthetases = []
    for sid, name, organism, scaffold in session.execute(
        select(Synthetase.id, Synthetase.name, ParentScaffold.organism, ParentScaffold.name)
        .join(ParentScaffold, ParentScaffold.id == Synthetase.parent_scaffold_id).order_by(Synthetase.name)
    ):
        reason = "no protein sequence" if sid not in with_protein else ("no tRNA" if sid not in with_trna else None)
        synthetases.append(_Synthetase(sid, name, organism or UNKNOWN_ORGANISM, scaffold or "", sid in wild, reason))
    substrates = [
        _Substrate(sid, abbreviation or full_name, f"{abbreviation or ''}\n{full_name}".lower(), derived, smiles is not None)
        for sid, abbreviation, full_name, derived, smiles in session.execute(
            select(Substrate.id, Substrate.abbreviation, Substrate.full_name, Substrate.derived_from, Substrate.smiles).order_by(Substrate.id)
        )
    ]
    return synthetases, substrates


def filter_options(session: Session) -> FilterOptions:
    synthetases, substrates = _load(session)
    return FilterOptions(
        organisms=sorted(Counter(s.organism for s in synthetases).items(), key=lambda row: (-row[1], row[0])),
        scaffolds=sorted(Counter(s.scaffold for s in synthetases if s.scaffold).items(), key=lambda row: (-row[1], row[0])),
        derived_from=sorted(Counter(s.derived_from for s in substrates if s.derived_from).items(), key=lambda row: (-row[1], row[0])),
        n_synthetases=len(synthetases),
        n_substrates=len(substrates),
    )


def _synthetase_passes(f: PairFilter, s: _Synthetase) -> bool:
    return (
        (not f.organisms or s.organism in f.organisms)
        and (not f.scaffolds or s.scaffold in f.scaffolds)
        and (f.wildtype == "any" or s.wildtype == (f.wildtype == "only"))
        and (not f.synthetase or f.synthetase.lower() in s.name.lower())
    )


def _substrate_passes(f: PairFilter, u: _Substrate) -> bool:
    return (not f.derived_from or u.derived_from in f.derived_from) and (not f.substrate_name or f.substrate_name.lower() in u.names)


class _PairFacts:
    """The facts about pairs that the pair level asks for, read once."""

    def __init__(self, session: Session, f: PairFilter):
        self.tested = {(p.synthetase_id, p.substrate_id) for p in list_tried_pairs(session)} if f.lab != "any" else set()
        self.calls: dict[tuple[int, int], set[str]] = {}
        if f.literature != "any":
            for syn, sub, outcome in session.execute(
                select(SynthetaseSubstrateActivity.synthetase_id, SynthetaseSubstrateActivity.substrate_id, SynthetaseSubstrateActivity.outcome)
            ):
                self.calls.setdefault((syn, sub), set()).add(outcome)
        self.with_jobs = _pairs_with_jobs(session) if f.jobs in ("none", "has") else set()

    def passes(self, f: PairFilter, syn: int, sub: int | None) -> bool:
        key = (syn, sub)
        if f.lab != "any" and ((key in self.tested) != (f.lab == "tested")):
            return False
        if f.literature != "any":
            outcomes = self.calls.get(key, set())
            wanted = {"called": bool(outcomes), "active": "active" in outcomes, "inactive": "inactive" in outcomes, "none": not outcomes}[f.literature]
            if not wanted:
                return False
        if f.jobs in ("none", "has") and ((key in self.with_jobs) != (f.jobs == "has")):
            return False
        return True


# ---------------------------------------------------------------------------
# the selection
# ---------------------------------------------------------------------------


def filter_pairs(session: Session, pair_filter: PairFilter, campaign: str | None = None, *, materialize: bool = True) -> PairSelection:
    """The pairs that pass `pair_filter` (`campaign`: where the jobs of the ``outdated`` and ``missing`` filters are looked for; None = the default campaign).
    `materialize=False`: only count them (the page asks while the filter is edited; there can be hundreds of thousands): ``pairs`` then holds the first few, ``count`` the number."""
    f = pair_filter.effective()
    synthetases, substrates = _load(session)
    syn_by_id = {s.id: s for s in synthetases}
    sub_by_id = {u.id: u for u in substrates}
    facts = _PairFacts(session, f)
    with_substrate = f.substrate in ("with", "either")
    without_substrate = f.substrate in ("without", "either") and not f.needs_a_substrate  # a filter on the substrate, the lab or the literature leaves them out

    if f.jobs in ("outdated", "missing"):
        return _from_existing_jobs(session, f, campaign, syn_by_id, sub_by_id, facts, with_substrate, without_substrate)

    chosen = [s for s in synthetases if _synthetase_passes(f, s)]
    chosen_substrates = [u for u in substrates if _substrate_passes(f, u)]
    n_s, n_u = len(synthetases), len(substrates)
    allows_none = f.substrate in ("without", "either")  # pairs without a substrate are among the candidates ...
    # ... the number of candidates at the start, after the synthetase filters and after the substrate filters (the pair level is counted below)
    total_all = (n_s * n_u if with_substrate else 0) + (n_s if allows_none else 0)
    after_syn = (len(chosen) * n_u if with_substrate else 0) + (len(chosen) if allows_none else 0)
    after_sub = (len(chosen) * len(chosen_substrates) if with_substrate else 0) + (len(chosen) if without_substrate else 0)

    reason = f"filter: {f.describe()}"
    pairs: list[Pair] = []
    count = 0
    left_out: Counter = Counter()
    seen_syn: set[int] = set()
    seen_sub: set[int] = set()
    check_pair = f.lab != "any" or f.literature != "any" or f.jobs in ("none", "has")  # without one of these every pair passes the pair level
    if with_substrate:
        for s in chosen:
            for u in chosen_substrates:
                if check_pair and not facts.passes(f, s.id, u.id):
                    continue
                problem = s.reason or (None if u.has_smiles else "no SMILES")
                if problem:
                    left_out[problem] += 1
                    continue
                count += 1
                seen_syn.add(s.id)
                seen_sub.add(u.id)
                if materialize or len(pairs) < EXAMPLES:
                    pairs.append(Pair(s.id, u.id, s.name, u.label, reason))
    if without_substrate:
        for s in chosen:
            if not facts.passes(f, s.id, None):
                continue
            if s.reason:
                left_out[s.reason] += 1
                continue
            count += 1
            seen_syn.add(s.id)
            if materialize or len(pairs) < EXAMPLES:
                pairs.append(Pair(s.id, None, s.name, NO_SUBSTRATE_LABEL, reason, substrate_form=NO_SUBSTRATE))
    levels = [{"level": "all", "label": "all pairs", "count": total_all}]
    if f.synthetase_active:
        levels.append({"level": "synthetase", "label": "after the synthetase filters", "count": after_syn})
    if f.substrate_level_active or f.substrate != "with":
        levels.append({"level": "substrate", "label": "after the substrate filters", "count": after_sub})
    if f.pair_level_active:
        levels.append({"level": "pair", "label": "after the lab, literature and job filters", "count": count + sum(left_out.values())})
    pairs.sort(key=lambda p: (p.synthetase_name, p.substrate_label))
    return PairSelection(pairs, dict(left_out), levels, len(seen_syn), len(seen_sub), count)


def _from_existing_jobs(session, f: PairFilter, campaign, syn_by_id, sub_by_id, facts: _PairFacts, with_substrate: bool, without_substrate: bool) -> PairSelection:
    """The ``outdated`` / ``missing`` job filters: the pairs of the jobs in the campaign, passed through the other levels."""
    campaign = campaign or default_campaign()
    source = outdated_jobs(session, campaign) if f.jobs == "outdated" else jobs_with_missing_predictions(session, campaign)
    kept: list[Pair] = []
    after_syn = after_sub = 0
    for pair in source:
        s = syn_by_id.get(pair.synthetase_id)
        u = sub_by_id.get(pair.substrate_id) if pair.substrate_id is not None else None
        if s is None or (pair.substrate_id is None and not (f.substrate in ("without", "either"))) or (pair.substrate_id is not None and not with_substrate):
            continue
        if not _synthetase_passes(f, s):
            continue
        after_syn += 1
        if pair.substrate_id is None:
            if f.needs_a_substrate:
                continue
        elif u is None or not _substrate_passes(f, u):
            continue
        after_sub += 1
        if not facts.passes(replace(f, jobs="any"), pair.synthetase_id, pair.substrate_id):
            continue
        kept.append(pair)
    levels = [{"level": "all", "label": f"{'outdated jobs' if f.jobs == 'outdated' else 'jobs with missing predictions'} in campaign '{campaign}'", "count": len(source)}]
    if f.synthetase_active:
        levels.append({"level": "synthetase", "label": "after the synthetase filters", "count": after_syn})
    if f.substrate_level_active or f.substrate != "with":
        levels.append({"level": "substrate", "label": "after the substrate filters", "count": after_sub})
    if f.lab != "any" or f.literature != "any":
        levels.append({"level": "pair", "label": "after the lab and literature filters", "count": len(kept)})
    return PairSelection(
        kept, {}, levels, len({p.synthetase_id for p in kept}), len({p.substrate_id for p in kept if p.substrate_id is not None}),
    )
