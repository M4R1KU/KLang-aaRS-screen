"""The pair selectors outdated_jobs and literature_activity, and the default output folder outputs/<campaign> of the job creator; rec10_jobs is gone. AARS_DB_PATH = scratch copy of the test fixture (at head).
Usage: test_selectors_outdated_literature.py <work dir>"""
import os
import shutil
import sys
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)

DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)
os.environ["AARS_MSA_DIR"] = str(WORK / "nomsa")  # no cached MSAs: jobs are still created ("require" policy)

from sqlalchemy import func, select  # noqa: E402

from core.cluster import PAIR_SELECTORS, Settings, create_jobs
from core.cluster.selection import CAMPAIGN_SELECTORS  # noqa: E402
from core.db import SessionLocal  # noqa: E402
from core.paths import campaign_out_dir  # noqa: E402
from core.models import BoltzCampaign, BoltzJob, SynthetaseSubstrateActivity  # noqa: E402

check("the selectors are registered and rec10_jobs is gone", {"outdated_jobs", "literature_activity"} <= set(PAIR_SELECTORS) and "rec10_jobs" not in PAIR_SELECTORS and not any("literature" in n and "without" in n for n in PAIR_SELECTORS))

REASON = "the ligand structure was the D enantiomer of the substrate (SMILES corrected)"


def pair_keys(s, outdated, campaign="euler"):
    """(synthetase, substrate, form, state) of the outdated / current jobs of a campaign."""
    where = BoltzJob.outdated_reason.isnot(None) if outdated else BoltzJob.outdated_reason.is_(None)
    return {tuple(r) for r in s.execute(select(BoltzJob.synthetase_id, BoltzJob.substrate_id, BoltzJob.substrate_form, BoltzJob.oligomeric_state)
                                        .join(BoltzCampaign, BoltzCampaign.id == BoltzJob.campaign_id).where(BoltzCampaign.name == campaign, where).distinct())}


def key_of(p):
    return (p.synthetase_id, p.substrate_id, p.substrate_form, p.oligomeric_state)


def current_pairs(s):
    return pair_keys(s, False)


def outdated_pairs(s):
    return pair_keys(s, True)


with SessionLocal() as s:
    sel = PAIR_SELECTORS["outdated_jobs"]
    got = sel(s)
    check("outdated_jobs = the pairs of the campaign's outdated jobs that have no current job in that campaign (same form and state), once each", {key_of(p) for p in got} == outdated_pairs(s) - current_pairs(s)
          and len(got) == len({key_of(p) for p in got}), (len(got), len(outdated_pairs(s))))
    check("... the campaign is a parameter: a campaign without outdated jobs selects nothing, an unknown one too", sel(s, "local") == [] and sel(s, "no-such-campaign") == [])
    check("... it is a campaign selector (select_pairs passes the campaign)", "outdated_jobs" in CAMPAIGN_SELECTORS)
    before = len(got)

    # three more jobs become outdated (the ligand), and one pair keeps a current job next to an outdated one
    euler = s.scalars(select(BoltzJob).join(BoltzCampaign, BoltzCampaign.id == BoltzJob.campaign_id).where(BoltzCampaign.name == "euler", BoltzJob.outdated_reason.is_(None), BoltzJob.substrate_form == "amp").order_by(BoltzJob.id)).all()
    by_pair: dict[tuple[int, int], list[BoltzJob]] = {}
    for job in euler:
        by_pair.setdefault((job.synthetase_id, job.substrate_id), []).append(job)
    singles = [jobs[0] for pair, jobs in by_pair.items() if len(jobs) == 1 and ((*pair, "amp", "dimer") not in outdated_pairs(s))]
    victims = singles[:3]
    for job in victims:
        job.outdated_reason = REASON
    s.flush()
    double = next((jobs for pair, jobs in by_pair.items() if len(jobs) >= 2), None)
    if double:
        double[0].outdated_reason = REASON  # its pair still has a current job
        s.flush()
    got = sel(s)
    ids = {(p.synthetase_id, p.substrate_id) for p in got}
    check("the three outdated jobs are selected, with their form and state, the reason and no duplicate", all((j.synthetase_id, j.substrate_id) in ids for j in victims)
          and len(ids) == len(got) == before + 3 and all(p.reason.startswith("outdated job: ") for p in got), (before, len(got)))
    mine = {(p.synthetase_id, p.substrate_id): p for p in got}
    check("... each with the substrate form and oligomeric state of the outdated job", all(mine[(j.synthetase_id, j.substrate_id)].substrate_form == j.substrate_form
                                                                                           and mine[(j.synthetase_id, j.substrate_id)].oligomeric_state == j.oligomeric_state for j in victims))
    def clone(job, **changes):
        copy = BoltzJob(**{c.name: getattr(job, c.name) for c in BoltzJob.__table__.columns if c.name not in ("id", "job_name", "outdated_reason", "imported_at", "campaign_id")},
                        job_name=job.job_name + "__clone", campaign_id=changes.pop("campaign_id", job.campaign_id))
        for name, value in changes.items():
            setattr(copy, name, value)
        s.add(copy)
        s.flush()
        return copy

    other_campaign = s.scalar(select(BoltzCampaign.id).where(BoltzCampaign.name != "euler").order_by(BoltzCampaign.id))
    other_form = "free" if victims[1].substrate_form == "amp" else "amp"
    clones = [clone(victims[0], campaign_id=other_campaign), clone(victims[1], substrate_form=other_form), clone(victims[2])]
    got_clones = {key_of(p) for p in sel(s)}
    check("a current job of the pair in another campaign does not replace the outdated job: it is still selected", key_of(victims[0]) in got_clones)
    check("... nor does a current job of the same campaign in another substrate form", key_of(victims[1]) in got_clones)
    check("... a current job of the same campaign, form and state does: the pair is not selected", key_of(victims[2]) not in got_clones and len(got_clones) == before + 2, len(got_clones))
    for copy in clones:
        s.delete(copy)
    s.flush()
    if double:
        check("a pair that has a current job next to the outdated one is not selected", (double[0].synthetase_id, double[0].substrate_id) not in ids)
    check("sorted by synthetase and substrate", [(p.synthetase_name, p.substrate_label) for p in got] == sorted((p.synthetase_name, p.substrate_label) for p in got))

    # the job creator makes them again in a fresh folder, as amp / dimer although its own setting is 'free', and the new jobs replace the outdated ones
    old_names = {(j.synthetase_id, j.substrate_id): j.job_name for j in victims}
    n_predictions = {j.id: len(j.predictions) for j in victims}
    rep = create_jobs(s, WORK / "euler", Settings(selector="outdated_jobs"), campaign="euler")
    made = {(p.synthetase_id, p.substrate_id) for p in got} - set(rep.skipped_pairs if hasattr(rep, "skipped_pairs") else [])
    check("create_jobs made jobs for the pairs (the others are reported as skipped)", len(rep.created) + len(rep.skipped) >= len(got) and len(rep.created) >= 3, (len(rep.created), len(rep.skipped)))
    new_jobs = s.scalars(select(BoltzJob).where(BoltzJob.outdated_reason.is_(None), BoltzJob.job_name.in_(rep.created))).all()
    check("the new jobs are registered as current jobs in the form and state of the outdated ones (amp / dimer)", len(new_jobs) == len(rep.created)
          and all(j.substrate_form == "amp" and j.oligomeric_state == "dimer" for j in new_jobs), {(j.substrate_form, j.oligomeric_state) for j in new_jobs})
    for job in victims:
        pair = (job.synthetase_id, job.substrate_id)
        if pair in {(j.synthetase_id, j.substrate_id) for j in new_jobs}:
            check(f"the pair {pair} has a current job now and is no longer selected", pair not in {(p.synthetase_id, p.substrate_id) for p in sel(s)})
            new = next(j for j in new_jobs if (j.synthetase_id, j.substrate_id) == pair)
            if new.job_name == old_names[pair]:
                check("... it took the name of the outdated job, which keeps its predictions as '<name>~<id of the new job>'", job.job_name == f"{old_names[pair]}~{new.id}" and len(job.predictions) == n_predictions[job.id]
                      and job.outdated_reason == REASON, (job.job_name, old_names[pair]))
            else:
                check("... the outdated job stays as it is (its predictions are kept)", job.outdated_reason == REASON and len(job.predictions) == n_predictions[job.id])
    s.rollback()

with SessionLocal() as s:
    pairs = PAIR_SELECTORS["literature_activity"](s)
    wanted = {tuple(r) for r in s.execute(select(SynthetaseSubstrateActivity.synthetase_id, SynthetaseSubstrateActivity.substrate_id).distinct())}
    check("the fixture has literature calls (otherwise the test says nothing)", len(wanted) > 100, len(wanted))
    ids = {(p.synthetase_id, p.substrate_id) for p in pairs}
    check("literature_activity = every pair that has a call, once", ids == wanted and len(ids) == len(pairs))
    sample = pairs[0]
    active = s.scalar(select(func.count()).where(SynthetaseSubstrateActivity.synthetase_id == sample.synthetase_id, SynthetaseSubstrateActivity.substrate_id == sample.substrate_id,
                                                  SynthetaseSubstrateActivity.outcome == "active"))
    inactive = s.scalar(select(func.count()).where(SynthetaseSubstrateActivity.synthetase_id == sample.synthetase_id, SynthetaseSubstrateActivity.substrate_id == sample.substrate_id,
                                                    SynthetaseSubstrateActivity.outcome == "inactive"))
    check("the reason counts the active / inactive calls and the papers", sample.reason.startswith(f"literature: {active} active / {inactive} inactive call(s), ") and sample.reason.endswith("paper(s)"), sample.reason)
    check("both outcomes are there", any(" 0 inactive " not in p.reason for p in pairs) and any("0 active" in p.reason for p in pairs))

    s.rollback()

# the output folder of the job creator follows the campaign: outputs/<campaign> (a dry run writes nothing)
import subprocess  # noqa: E402


def folder_of(*args):
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "create_euler_jobs.py"), "--dry-run", "--limit", "1", *args], capture_output=True, text=True, cwd=ROOT, encoding="utf-8",
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"}).stdout
    line = next((l for l in out.splitlines() if "output folder" in l), "")
    return line.split("output folder ")[-1].split(", campaign ")[0].strip(), line


default, line = folder_of()
check("default: outputs/euler in the user folder for the campaign euler", Path(default) == campaign_out_dir("euler") and campaign_out_dir("euler").parent.parent == Path(os.environ["AARS_USER_DIR"]), line)
check("--campaign X: outputs/X", Path(folder_of("--campaign", "my-campaign")[0]) == campaign_out_dir("my-campaign"))
check("--recycling-steps 10 does not change the folder: outputs/euler", Path(folder_of("--recycling-steps", "10")[0]) == campaign_out_dir("euler"))
check("--out wins", Path(folder_of("--campaign", "x", "--out", str(WORK / "chosen"))[0]) == WORK / "chosen")
check("nothing was written by the dry runs", not campaign_out_dir("my-campaign").exists() and not (WORK / "chosen").exists())
finish()
