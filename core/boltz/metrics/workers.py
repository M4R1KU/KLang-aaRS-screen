"""Calculating metrics, in worker processes or in this one.

The worker functions get plain data and return plain results: the workers never use the database, which stays with the
calling process (SQLite has one writer, and the connection must not be inherited).
"""

from __future__ import annotations

import math
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor
from typing import Callable, Iterator

from core.appsettings import get
from core.boltz.metrics.contexts import PairContext, StructureContext
from core.boltz.metrics.registry import REGISTRY

def default_workers() -> int:
    """Worker processes when none is asked for: all cores but one, at most the setting metrics.max_workers (8 by default)."""
    return max(1, min((os.cpu_count() or 2) - 1, get("metrics.max_workers")))


def structure_task(payload) -> tuple[int, dict]:
    """(structure id, {metric: ("ok", value, detail) | ("error", message)}) for a (StructureInfo, metric names) payload."""
    info, names = payload
    context = StructureContext(info)
    return info.id, {name: _evaluate_structure_metric(name, context) for name in names}


def _evaluate_structure_metric(name: str, context: StructureContext) -> tuple:
    try:
        result = REGISTRY[name].function(context)
    except Exception as exc:  # noqa: BLE001 - one broken structure must not stop the others
        return "error", f"{type(exc).__name__}: {exc}"
    if result is None:
        return "error", "the metric has no value for this structure"
    value, detail = result if isinstance(result, tuple) else (result, None)
    if not math.isfinite(float(value)):  # the database column is NOT NULL, and nan / inf are not a measurement
        return "error", f"the metric value is not a finite number ({value})"
    return "ok", float(value), detail


def pair_task(payload) -> tuple:
    """(pair key, ("ok", values) | ("error", message)) for a (metric name, key, [StructureInfo]) payload."""
    name, key, infos = payload
    try:
        values = [float(value) for value in REGISTRY[name].function(PairContext(infos))]
        if not all(math.isfinite(value) for value in values):
            return key, ("error", "the metric has a value that is not a finite number (nan / inf)")
    except Exception as exc:  # noqa: BLE001
        return key, ("error", f"{type(exc).__name__}: {exc}")
    if not values:
        return key, ("error", "the metric has no value for this pair")
    return key, ("ok", values)


def map_in_workers(function: Callable, payloads: list, workers: int) -> Iterator:
    """function(payload) for every payload, in order: in worker processes when `workers` > 1, else in this process.

    The workers are started fresh (spawn), so they do not inherit the database connection."""
    if workers <= 1 or len(payloads) <= 1:
        for payload in payloads:
            yield function(payload)
        return
    pool = ProcessPoolExecutor(max_workers=min(workers, len(payloads)), mp_context=multiprocessing.get_context("spawn"))
    try:
        yield from pool.map(function, payloads, chunksize=1)
    finally:
        pool.shutdown(wait=True, cancel_futures=True)  # on an interrupt: what is not started is dropped
