"""Metrics calculated from the Boltz structures, stored in narrow tables (boltz_metric, boltz_structure_metric,
boltz_pair_metric, the last one only for pair-level metrics): a new metric is a new function, not a new column.

A metric is a function registered with ``@structure_metric`` or ``@pair_metric`` (see ``registry``):

* **structure** metric: one number per structure (the top-ranked model of each prediction), e.g. a distance or a contact
  count. It gets a ``StructureContext`` and returns the value, ``(value, detail)`` (``detail``: a JSON-able dict kept with
  the value) or None. Its values stay per structure; a summary per synthetase / substrate pair (mean, SD, min, max over its
  predictions) is a query over ``boltz_structure_metric``, nothing is stored for it.
* **pair** metric: calculated for all predictions of a pair together, e.g. how much its seeds agree. It gets a
  ``PairContext`` and returns a list of values.

Layout of the package:

    registry.py        MetricSpec, the registry and the decorators
    contexts.py        what a metric function gets (plain data + the parsed structure)
    geometry.py        shared numeric helpers
    ligand.py          the molecule of a ligand chain and the parts of an aminoacyl-AMP (backbone / side chain / adenylate)
    surface.py         solvent-accessible surface area (Shrake-Rupley) and van der Waals radii
    cavity.py          the empty, enclosed space around a side chain
    sites.py           the two active sites of a dimer structure: arrays shared by the site metrics, and the mean over the sites
    metrics/           one module per metric (closely linked ones share a module); importing it registers them
    compute.py         compute_metrics: what is to do, doing it, storing it
    workers.py         the worker-process side (plain data in, plain results out; no database)
    structure_data.py  reads the plain data of structures for the workers
    pair_groups.py     the predictions grouped by pair
    values.py          storing definitions, structure values and the values of pair-level metrics
    report.py          what a run reports

``compute_metrics`` calculates what is missing or out of date, in worker processes. The stored
`version` of a metric is the version of the function that made its values: raise `version` when the method changes and the values
are recomputed on the next run.
"""

from core.boltz.metrics.compute import compute_metrics
from core.boltz.metrics.contexts import ChainInfo, JobInfo, PairContext, StructureContext, StructureInfo
from core.boltz.metrics.geometry import kabsch_rmsd, kabsch_transform
from core.boltz.metrics.registry import REGISTRY, MetricError, MetricSpec, pair_metric, structure_metric
from core.boltz.metrics.report import MetricRun, MetricsReport
from core.boltz.metrics.workers import default_workers
from core.boltz.metrics import metrics  # noqa: F401  (registers the metrics)

__all__ = [
    "REGISTRY",
    "ChainInfo",
    "JobInfo",
    "MetricError",
    "MetricRun",
    "MetricSpec",
    "MetricsReport",
    "PairContext",
    "StructureContext",
    "StructureInfo",
    "compute_metrics",
    "default_workers",
    "kabsch_rmsd",
    "kabsch_transform",
    "pair_metric",
    "structure_metric",
]
