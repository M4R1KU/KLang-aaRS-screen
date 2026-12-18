"""The registry of metric functions: what a metric is, and the decorators that register one."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


class MetricError(Exception):
    """A problem with the request (an unknown metric name, ...)."""


@dataclass(frozen=True)
class MetricSpec:
    name: str
    description: str
    unit: str | None
    level: str  # "structure" or "pair"
    version: int
    parameters: dict | None
    function: Callable
    forms: tuple[str, ...] | None = None  # substrate forms (free / amp) it applies to; None = all

    def applies_to_form(self, substrate_form: str) -> bool:
        return self.forms is None or substrate_form in self.forms


REGISTRY: dict[str, MetricSpec] = {}


def structure_metric(
    name: str, *, description: str, unit: str | None = None, version: int = 1, parameters: dict | None = None, forms=None
):
    """Register a function(StructureContext) -> value | (value, detail) | None. `forms`: only for jobs of these substrate forms."""
    return _register("structure", name, description, unit, version, parameters, forms)


def pair_metric(
    name: str, *, description: str, unit: str | None = None, version: int = 1, parameters: dict | None = None, forms=None
):
    """Register a function(PairContext) -> list of values. `forms`: only for pairs of these substrate forms."""
    return _register("pair", name, description, unit, version, parameters, forms)


def _register(level: str, name: str, description: str, unit: str | None, version: int, parameters: dict | None, forms):
    def decorator(function: Callable) -> Callable:
        if name in REGISTRY:
            raise ValueError(f"metric '{name}' is registered twice")
        REGISTRY[name] = MetricSpec(name, description, unit, level, version, parameters, function, tuple(forms) if forms else None)
        return function

    return decorator


def select_specs(names: list[str] | None) -> list[MetricSpec]:
    """The specs of the named metrics, or of all registered ones when no names are given."""
    unknown = [name for name in (names or []) if name not in REGISTRY]
    if unknown:
        raise MetricError(f"unknown metric(s): {', '.join(unknown)} (available: {', '.join(REGISTRY)})")
    return [REGISTRY[name] for name in names] if names else list(REGISTRY.values())
