"""boltz_pair_summary / boltz_pair_metric are linked to the predictions / structures they were made from , not keyed by
the pair: the links, the pair read through them and what happens when predictions go.
AARS_DB_PATH = scratch copy of a database of the current schema."""
import os
import sqlite3
from pathlib import Path

from _helpers import ROOT, alembic_config, check, check_schema_matches_models, finish  # noqa: E402 (also puts the project root on sys.path)

DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()

from alembic.script import ScriptDirectory  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from core.boltz.summary import pair_summaries, rebuild_pair_summary  # noqa: E402
from core.db import engine  # noqa: E402
from core.models import BoltzPairSummary, BoltzPairSummaryPrediction  # noqa: E402

HEAD = ScriptDirectory.from_config(alembic_config()).get_current_head()
KEY = "campaign_id, synthetase_id, substrate_id, substrate_form, oligomeric_state"
KEY_COLUMNS = "('campaign_id', 'synthetase_id', 'substrate_id', 'substrate_form', 'oligomeric_state')"
PAIR_OF_SUMMARY_LINK = "join boltz_prediction p on p.id = l.prediction_id join boltz_job j on j.id = p.job_id"
PAIR_OF_METRIC_LINK = "join boltz_structure st on st.id = l.structure_id join boltz_prediction p on p.id = st.prediction_id join boltz_job j on j.id = p.job_id"


def rows(sql, *args):
    c = sqlite3.connect(DB)
    try:
        return c.execute(sql, args).fetchall()
    finally:
        c.close()


def one(sql, *args):
    return rows(sql, *args)[0][0]


def run(sql, *args):
    c = sqlite3.connect(DB)
    c.execute("pragma foreign_keys=on")
    c.execute(sql, args)
    c.commit()
    c.close()


def snapshot():
    """Every row of both tables, all columns, in the order of the ids."""
    return {t: rows(f"select * from {t} order by id") for t in ("boltz_pair_summary", "boltz_pair_metric")}


check("the database is at the head, which has the links", one("select version_num from alembic_version") == HEAD)
check_schema_matches_models()
n_summary, n_metric = one("select count(*) from boltz_pair_summary"), one("select count(*) from boltz_pair_metric")
check("the fixture has pair summaries and pair-metric rows to protect", n_summary > 3 and n_metric > 3, (n_summary, n_metric))

# ---------------------------------------------------------------- the links of the fixture
check("every summary row is linked to exactly n_predictions predictions",
      one("select count(*) from boltz_pair_summary s where s.n_predictions != (select count(*) from boltz_pair_summary_prediction l where l.pair_summary_id = s.id)") == 0)
check("every pair-metric row is linked to exactly n_predictions structures",
      one("select count(*) from boltz_pair_metric m where m.n_predictions != (select count(*) from boltz_pair_metric_structure l where l.pair_metric_id = m.id)") == 0)
check("the linked structures of a pair-metric row are top models (model_index 0)",
      one("select count(*) from boltz_pair_metric_structure l join boltz_structure s on s.id = l.structure_id where s.model_index != 0") == 0)
for table, link, own, join_to_job in (("boltz_pair_summary", "boltz_pair_summary_prediction", "pair_summary_id", PAIR_OF_SUMMARY_LINK),
                                      ("boltz_pair_metric", "boltz_pair_metric_structure", "pair_metric_id", PAIR_OF_METRIC_LINK)):
    several_pairs = one(f"select count(*) from (select l.{own} from {link} l {join_to_job} group by l.{own} "
                        "having count(distinct j.campaign_id || '/' || j.synthetase_id || '/' || j.substrate_id || '/' || j.substrate_form || '/' || j.oligomeric_state) > 1)")
    check(f"the predictions / structures of a {table} row all belong to one pair (campaign, synthetase, substrate, form, state)", several_pairs == 0, several_pairs)

# ---------------------------------------------------------------- the pages read the pair through the links
with Session(engine) as s:
    listed = pair_summaries(s)
    check("pair_summaries lists every summary row with its campaign, synthetase, substrate, form and state", len(listed) == n_summary
          and all(r.campaign and r.synthetase_name and r.substrate_label and r.substrate_form in ("free", "amp") and r.oligomeric_state for r in listed), (len(listed), n_summary))
    some = listed[0]
    by_synthetase = pair_summaries(s, synthetase_id=some.synthetase_id)
    by_substrate = pair_summaries(s, substrate_id=some.substrate_id)
    check("... also filtered by synthetase and by substrate", 0 < len(by_synthetase) < len(listed) and 0 < len(by_substrate) < len(listed)
          and all(r.synthetase_id == some.synthetase_id for r in by_synthetase) and all(r.substrate_id == some.substrate_id for r in by_substrate))
    jobs_of = set(rows("select synthetase_id, substrate_id from boltz_job where synthetase_id = ?", some.synthetase_id))
    check("... and the pair of a row is the one of the jobs of its predictions", {(r.synthetase_id, r.substrate_id) for r in by_synthetase} <= jobs_of)

    # a prediction is summarised in one row only
    link = s.scalar(select(BoltzPairSummaryPrediction).limit(1))
    other = s.scalar(select(BoltzPairSummary).where(BoltzPairSummary.id != link.pair_summary_id).limit(1))
    s.add(BoltzPairSummaryPrediction(pair_summary_id=other.id, prediction_id=link.prediction_id))
    try:
        s.commit()
        rejected = False
    except IntegrityError:
        s.rollback()
        rejected = True
    check("rejected: a prediction in two summary rows", rejected)

# ---------------------------------------------------------------- rebuilding the summary gives the same rows
SUMMARY_COLUMNS = "n_predictions, best_structure_id, confidence_score_mean, iptm_mean, ligand_iptm_mean, complex_plddt_mean, n_affinity"
with Session(engine) as s:
    rebuild_pair_summary(s)  # (the summaries of the fixture are older than its predictions: bring them up to date first)
n_summary = one("select count(*) from boltz_pair_summary")
check("a rebuilt summary: every row is linked to exactly n_predictions predictions, in one pair each",
      one("select count(*) from boltz_pair_summary s where s.n_predictions != (select count(*) from boltz_pair_summary_prediction l where l.pair_summary_id = s.id)") == 0
      and one("select count(*) from boltz_pair_summary_prediction") == one("select count(distinct prediction_id) from boltz_pair_summary_prediction"))
before_rebuild = rows(f"select {SUMMARY_COLUMNS} from boltz_pair_summary order by 1, 2, 3")
links_before = sorted(rows("select prediction_id from boltz_pair_summary_prediction"))
with Session(engine) as s:
    n = rebuild_pair_summary(s)
check("rebuild_pair_summary again: the same rows, linked to the same predictions",
      n == n_summary and rows(f"select {SUMMARY_COLUMNS} from boltz_pair_summary order by 1, 2, 3") == before_rebuild
      and sorted(rows("select prediction_id from boltz_pair_summary_prediction")) == links_before, (n, n_summary))

check_schema_matches_models()

# ---------------------------------------------------------------- deleting predictions
summary_id, job = rows("select l.pair_summary_id, min(p.job_id) from boltz_pair_summary_prediction l join boltz_prediction p on p.id = l.prediction_id "
                       "group by l.pair_summary_id having count(distinct p.job_id) = 1 limit 1")[0]  # a summary row of one job only
n_job_predictions = one("select count(*) from boltz_pair_summary_prediction where pair_summary_id = ?", summary_id)
n_links = one("select count(*) from boltz_pair_summary_prediction")
run("delete from boltz_prediction where job_id = ?", job)
check("deleting the predictions of a job deletes their links (cascade), those of the pair-metric rows too",
      one("select count(*) from boltz_pair_summary_prediction") == n_links - n_job_predictions
      and one("select count(*) from boltz_pair_metric_structure l where not exists (select 1 from boltz_structure s where s.id = l.structure_id)") == 0)
with Session(engine) as s:
    check("a summary row that lost all its predictions is not listed on the pages", len(pair_summaries(s)) == n_summary - 1)
    n = rebuild_pair_summary(s)
check("... and the next rebuild drops the row", n == n_summary - 1 and one("select count(*) from boltz_pair_summary") == n
      and one("select count(*) from boltz_pair_summary s where not exists (select 1 from boltz_pair_summary_prediction l where l.pair_summary_id = s.id)") == 0)
finish()
