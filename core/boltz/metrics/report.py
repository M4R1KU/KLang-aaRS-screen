"""What a calculation run reports."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class MetricRun:
    name: str
    level: str  # "structure" or "pair"
    state: str  # "new", "outdated" (version changed or --recompute), "current"
    todo: int = 0  # structures without a value / pairs that are out of date
    computed: int = 0  # structure values calculated
    failed: int = 0
    pair_rows: int = 0  # values of a pair-level metric written (a structure metric stores none per pair)

    @property
    def unit_of_work(self) -> str:
        return "structure(s)" if self.level == "structure" else "pair(s)"

    @property
    def done(self) -> int:
        return self.computed if self.level == "structure" else self.pair_rows


@dataclass
class MetricsReport:
    runs: list[MetricRun] = field(default_factory=list)
    failures: dict[str, str] = field(default_factory=dict)  # "<metric> structure <id>" / "<metric> pair <key>" -> why

    def run_of(self, name: str) -> MetricRun:
        return next(run for run in self.runs if run.name == name)

    def add_failure(self, run: MetricRun, what: str, reason: str) -> None:
        run.failed += 1
        self.failures[f"{run.name} {what}"] = reason
