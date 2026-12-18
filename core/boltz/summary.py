"""Summaries of the imported Boltz predictions per synthetase / substrate pair, and the queries the pages use.

``rebuild_pair_summary`` recomputes the whole ``boltz_pair_summary`` cache from the predictions (run after
every import). Each prediction counts once, with its top-ranked model (``model_index`` 0, the one Boltz
ranks best). A summary row is linked to the predictions it summarises (``boltz_pair_summary_prediction``) and has no key of its own;
its pair is read through them (``core.boltz.pair_keys``). ``pair_summaries`` reads the cache for the substrate and synthetase pages.
"""

from __future__ import annotations

import gzip
import statistics
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from core.boltz.pair_keys import summary_keys
from core.models import (
    BoltzAffinity,
    BoltzCampaign,
    BoltzJob,
    BoltzPairSummary,
    BoltzPairSummaryPrediction,
    BoltzPrediction,
    BoltzStructure,
    Substrate,
    Synthetase,
)
from core.paths import boltz_structure_dir
from core.prediction.spec import NO_SUBSTRATE_LABEL
from core.stats import mean_sd

SCORES = ("confidence_score", "iptm", "ligand_iptm", "complex_plddt")


def read_structure(structure: BoltzStructure) -> bytes | None:
    """The uncompressed .cif of a structure, or None if its file is not in the store (core.paths.boltz_structure_dir)."""
    store = boltz_structure_dir().resolve()
    path = (store / structure.structure_path).resolve()
    if store not in path.parents or not path.is_file():  # never read outside the store
        return None
    return gzip.decompress(path.read_bytes())


def rebuild_pair_summary(session: Session) -> int:
    """Recompute boltz_pair_summary from the predictions. Returns the number of summary rows."""
    rows = session.execute(
        select(
            BoltzJob.campaign_id, BoltzJob.synthetase_id, BoltzJob.substrate_id, BoltzJob.substrate_form,
            BoltzJob.oligomeric_state, BoltzJob.outdated_reason.is_(None), BoltzStructure.id, BoltzStructure.confidence_score, BoltzStructure.iptm,
            BoltzStructure.ligand_iptm, BoltzStructure.complex_plddt,
            BoltzAffinity.affinity_pred_value, BoltzAffinity.affinity_probability_binary, BoltzStructure.prediction_id,
        )
        .select_from(BoltzStructure)
        .join(BoltzPrediction, BoltzPrediction.id == BoltzStructure.prediction_id)
        .join(BoltzJob, BoltzJob.id == BoltzPrediction.job_id)
        .outerjoin(BoltzAffinity, BoltzAffinity.structure_id == BoltzStructure.id)
        .where(BoltzStructure.model_index == 0)
        .order_by(BoltzStructure.id)
    ).all()

    # a pair that has a current job (e.g. one that replaced an outdated job) is summarised from its current jobs only; the
    # outdated ones count only while the pair has no current job
    current = {row[:5] for row in rows if row[5]}
    groups: dict[tuple, list] = {}
    for row in rows:
        if row[5] or row[:5] not in current:
            groups.setdefault(row[:5], []).append(row[6:])

    session.execute(delete(BoltzPairSummary))
    for key, members in groups.items():
        values = {
            name: [m[1 + i] for m in members if m[1 + i] is not None] for i, name in enumerate(SCORES)
        }
        affinity = [m[5] for m in members if m[5] is not None]
        probability = [m[6] for m in members if m[6] is not None]
        scored = [m for m in members if m[1] is not None]
        best = max(scored, key=lambda m: m[1])[0] if scored else members[0][0]
        summary = BoltzPairSummary(
            n_predictions=len(members), best_structure_id=best, n_affinity=len(affinity),
            affinity_probability_binary_mean=statistics.fmean(probability) if probability else None,
            predictions=[BoltzPairSummaryPrediction(prediction_id=m[7]) for m in members],
        )
        for name in SCORES:
            mean, sd = mean_sd(values[name])
            setattr(summary, f"{name}_mean", mean)
            setattr(summary, f"{name}_sd", sd)
        summary.affinity_pred_value_mean, summary.affinity_pred_value_sd = mean_sd(affinity)
        session.add(summary)
    session.commit()
    return len(groups)


def best_measured(results: list[dict], key: str) -> dict[int, float]:
    """Best activity relative to WT per `key` ("synthetase_id" / "substrate_id") of a page's screening results."""
    best: dict[int, float] = {}
    for result in results:
        value = result.get("relative_to_wt")
        if value is not None and (result[key] not in best or value > best[result[key]]):
            best[result[key]] = value
    return best


@dataclass
class PairSummaryRow:
    """One line of the 'predicted' table on the substrate / synthetase pages."""

    summary: BoltzPairSummary
    campaign: str
    synthetase_id: int
    synthetase_name: str
    substrate_id: int | None  # None: predicted without any substrate
    substrate_label: str
    best_structure_id: int | None
    substrate_form: str = ""  # "free" / "amp" / "none", read from the jobs of the summarised predictions
    oligomeric_state: str = ""
    outdated_reason: str | None = None  # the job's protein sequence or tRNA no longer matches the synthetase's (boltz_job.outdated_reason)


def pair_summaries(db: Session, *, substrate_id: int | None = None, synthetase_id: int | None = None) -> list[PairSummaryRow]:
    """The summaries of a substrate or of a synthetase, best ligand ipTM first. The pair of a summary is read through its predictions."""
    keys = summary_keys()
    query = (
        select(
            BoltzPairSummary, BoltzCampaign.name, Synthetase.name, Substrate.abbreviation, Substrate.full_name,
            keys.c.campaign_id, keys.c.synthetase_id, keys.c.substrate_id, keys.c.substrate_form, keys.c.oligomeric_state,
        )
        .join(keys, keys.c.pair_summary_id == BoltzPairSummary.id)
        .join(BoltzCampaign, BoltzCampaign.id == keys.c.campaign_id)
        .join(Synthetase, Synthetase.id == keys.c.synthetase_id)
        .outerjoin(Substrate, Substrate.id == keys.c.substrate_id)  # a pair without a substrate has none
    )
    if substrate_id is not None:
        query = query.where(keys.c.substrate_id == substrate_id)
    if synthetase_id is not None:
        query = query.where(keys.c.synthetase_id == synthetase_id)
    rows = db.execute(query).all()
    outdated_query = select(
        BoltzJob.campaign_id, BoltzJob.synthetase_id, BoltzJob.substrate_id, BoltzJob.substrate_form,
        BoltzJob.oligomeric_state, BoltzJob.outdated_reason,
    ).where(BoltzJob.outdated_reason.isnot(None))
    if substrate_id is not None:
        outdated_query = outdated_query.where(BoltzJob.substrate_id == substrate_id)
    if synthetase_id is not None:
        outdated_query = outdated_query.where(BoltzJob.synthetase_id == synthetase_id)
    outdated = {row[:5]: row[5] for row in db.execute(outdated_query)}
    # a pair with a current job (one that replaced the outdated job) is not outdated
    current_query = select(
        BoltzJob.campaign_id, BoltzJob.synthetase_id, BoltzJob.substrate_id, BoltzJob.substrate_form, BoltzJob.oligomeric_state,
    ).where(BoltzJob.outdated_reason.is_(None))
    if substrate_id is not None:
        current_query = current_query.where(BoltzJob.substrate_id == substrate_id)
    if synthetase_id is not None:
        current_query = current_query.where(BoltzJob.synthetase_id == synthetase_id)
    for row in db.execute(current_query.distinct()):
        outdated.pop(tuple(row), None)
    result = [
        PairSummaryRow(
            s, campaign, synthetase_key, synthetase, substrate_key, abbreviation or full_name or NO_SUBSTRATE_LABEL, s.best_structure_id,
            form, state, outdated.get((campaign_key, synthetase_key, substrate_key, form, state)),
        )
        for s, campaign, synthetase, abbreviation, full_name, campaign_key, synthetase_key, substrate_key, form, state in rows
    ]
    result.sort(key=lambda r: (r.summary.ligand_iptm_mean is None, -(r.summary.ligand_iptm_mean or 0)))
    return result
