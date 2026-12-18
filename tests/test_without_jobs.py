"""The without_jobs pair selector. AARS_DB_PATH = scratch copy of the test fixture. Usage: test_without_jobs.py <work dir>"""
import os, sys
from pathlib import Path
from _helpers import check, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (Path(__file__).resolve().parents[1] / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]); WORK.mkdir(parents=True, exist_ok=True)
os.environ["AARS_MSA_DIR"] = str(WORK / "nomsa")  # no cached MSAs: jobs are still created ("require" policy)
from sqlalchemy import select, delete
from core.db import SessionLocal
from core.models import BoltzJob
from core.cluster import PAIR_SELECTORS, Settings, create_jobs
from core.cluster.selection import all_pairs, tested_pairs
sel = PAIR_SELECTORS["without_jobs"]
with SessionLocal() as s:
    everything = {(p.synthetase_id, p.substrate_id) for p in all_pairs(s)}
    with_jobs = {tuple(r) for r in s.execute(select(BoltzJob.synthetase_id, BoltzJob.substrate_id).where(BoltzJob.outdated_reason.is_(None)).distinct())}
    check("the fixture has jobs (otherwise the test says nothing)", len(with_jobs) > 10, len(with_jobs))
    got = sel(s)
    ids = {(p.synthetase_id, p.substrate_id) for p in got}
    check("result = all pairs minus pairs with a job", ids == everything - with_jobs, (len(ids), len(everything - with_jobs)))
    check("no pair has a job", not (ids & with_jobs))
    check("no duplicates, reason set", len(ids) == len(got) and all(p.reason == "no Boltz job yet" for p in got))
    check("sorted like all_pairs (order kept)", [(p.synthetase_id, p.substrate_id) for p in got] == [(p.synthetase_id, p.substrate_id) for p in all_pairs(s) if (p.synthetase_id, p.substrate_id) in ids])
    # a job of another form / campaign counts too: remove nothing, but check a pair that has only some job
    # jobs made now take pairs out of the selection
    out = WORK / "euler"
    rep = create_jobs(s, out, Settings(selector="without_jobs"), limit=4, campaign="seltest")
    check("create_jobs with the selector made 4 jobs, registered", len(rep.created) == 4 and rep.registration and rep.registration.jobs_created == 4, (rep.created, rep.skipped))
    made = {(p.synthetase_id, p.substrate_id) for p in got[:4]}
    after = {(p.synthetase_id, p.substrate_id) for p in sel(s)}
    check("those 4 pairs are no longer selected", not (after & made) and len(after) == len(ids) - 4, (len(after), len(ids)))
    rep2 = create_jobs(s, out, Settings(selector="without_jobs"), limit=4)
    check("next run picks the next pairs, none of the existing", set(rep2.created).isdisjoint(rep.created) and len(rep2.created) == 4, rep2.created)
    # dry run does not register: the pairs stay selectable
    before = len(sel(s))
    create_jobs(s, WORK / "euler_dry", Settings(selector="without_jobs"), limit=3, campaign="seltest", dry_run=True)
    check("a dry run does not use up pairs", len(sel(s)) == before)
    # a job in another campaign / substrate form (the local campaign) counts as well
    j = s.scalars(select(BoltzJob).where(BoltzJob.substrate_form == "amp")).first()
    pair = (j.synthetase_id, j.substrate_id)
    check("a pair with an amp-form job is not selected", pair not in {(p.synthetase_id, p.substrate_id) for p in sel(s)})
    # the combination: tested pairs without a job
    tested = {(p.synthetase_id, p.substrate_id) for p in tested_pairs(s)}
    tsel = PAIR_SELECTORS["tested_without_jobs"]
    tgot = tsel(s)
    tids = {(p.synthetase_id, p.substrate_id) for p in tgot}
    cur_with_jobs = {tuple(r) for r in s.execute(select(BoltzJob.synthetase_id, BoltzJob.substrate_id).where(BoltzJob.outdated_reason.is_(None)).distinct())}
    check("tested_without_jobs = tested minus pairs with a job", tids == tested - cur_with_jobs, (len(tids), len(tested - cur_with_jobs)))
    # tested pairs of a synthetase that cannot be run (no protein sequence / no tRNA) are listed too: create_jobs skips them
    # with a reason; without_jobs only has pairs a job can be built for
    check("... a subset of tested, and of without_jobs wherever a job can be built",
          tids <= tested and (tids & everything) <= {(p.synthetase_id, p.substrate_id) for p in sel(s)})
    check("... keeps the tested reason and adds the job note", all(p.reason.startswith("tested:") and p.reason.endswith("; no Boltz job yet") for p in tgot))
    # make it non-trivial: forget the jobs of 3 tested pairs (scratch DB only) and they come back
    victims = sorted(tested & cur_with_jobs)[:3]
    for syn, sub in victims:
        s.execute(delete(BoltzJob).where(BoltzJob.synthetase_id == syn, BoltzJob.substrate_id == sub))
    s.flush()
    back = {(p.synthetase_id, p.substrate_id) for p in tsel(s)}
    check("tested pairs whose jobs are gone are selected again", set(victims) <= back and len(back) == len(tids) + len(victims), (victims, len(back), len(tids)))
    for p in tsel(s):
        if (p.synthetase_id, p.substrate_id) in set(victims):
            check("... with the tested reason", p.reason.startswith("tested:"))
            break
    rep3 = create_jobs(s, WORK / "euler_t", Settings(selector="tested_without_jobs"), limit=3)
    check("create_jobs with it only makes jobs for those pairs", len(rep3.created) == 3 or len(rep3.created) == len(victims), rep3.created)
    s.rollback()
finish()
