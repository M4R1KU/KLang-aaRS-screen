"""The campaign scope of compute_metrics. AARS_DB_PATH = scratch copy of the test fixture (campaigns euler and local)."""
import dataclasses
import hashlib
import os
import sqlite3
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)

DB =Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()

if __name__ == "__main__":
    from sqlalchemy.orm import Session

    import core.boltz.metrics as bm
    from core.db import engine

    con = sqlite3.connect(DB)
    CAMPAIGN = dict(con.execute("select name, id from boltz_campaign").fetchall())
    EULER, LOCAL = CAMPAIGN["euler"], CAMPAIGN["local"]

    def fingerprint(campaign_id, metric):
        """Hash of the stored structure values and pair rows of one campaign and metric."""
        mid = con.execute("select id from boltz_metric where name=?", (metric,)).fetchone()[0]
        structures = con.execute(
            "select sm.structure_id, sm.value, sm.detail from boltz_structure_metric sm join boltz_structure s on s.id=sm.structure_id "
            "join boltz_prediction p on p.id=s.prediction_id join boltz_job j on j.id=p.job_id "
            "where sm.metric_id=? and j.campaign_id=? order by sm.structure_id", (mid, campaign_id)).fetchall()
        pairs = con.execute(
            "select j.synthetase_id, j.substrate_id, j.substrate_form, j.oligomeric_state, p.n_predictions, p.n, p.mean, p.sd, p.value_min, p.value_max, "
            "(select group_concat(structure_id) from (select structure_id from boltz_pair_metric_structure where pair_metric_id = p.id order by 1)) "
            "from boltz_pair_metric p join boltz_pair_metric_structure l on l.pair_metric_id = p.id "
            "and l.structure_id = (select min(structure_id) from boltz_pair_metric_structure where pair_metric_id = p.id) "
            "join boltz_structure s on s.id = l.structure_id join boltz_prediction pr on pr.id = s.prediction_id join boltz_job j on j.id = pr.job_id "
            "where p.metric_id=? and j.campaign_id=? order by 1,2,3,4", (mid, campaign_id)).fetchall()
        return len(structures), len(pairs), hashlib.sha256(repr((structures, pairs)).encode()).hexdigest()[:12]

    M = "ligand_plddt"
    # value-less metrics would make the test meaningless
    before_euler, before_local = fingerprint(EULER, M), fingerprint(LOCAL, M)
    check("the fixture has structure values for both campaigns and, for a structure metric, no pair rows", before_euler[0] > 50 and before_local[0] == 4 and before_local[1] == 0 and before_euler[1] == 0, (before_euler, before_local))

    with Session(engine) as s:
        bm.compute_metrics(s, [M], campaign="local", workers=1, log=lambda m: None)
        swept = fingerprint(LOCAL, M)
        check("a scoped run of a structure metric changes nothing and writes no pair rows", swept == before_local, (before_local, swept))
        check("... without touching euler", fingerprint(EULER, M) == before_euler)
        before_local = swept

        # a pair metric keeps its pair rows per campaign: a scoped recompute of local leaves euler's rows alone
        P = "seed_ca_rmsd"
        pair_euler, pair_local = fingerprint(EULER, P), fingerprint(LOCAL, P)
        rep = bm.compute_metrics(s, [P], campaign="local", recompute=True, workers=1, log=lambda m: None)
        check("recompute of a pair metric for local: euler's pair rows are unchanged", pair_euler[1] > 0 and fingerprint(EULER, P) == pair_euler and not rep.failures, (pair_euler, fingerprint(EULER, P), rep.failures))
        check("... and local has its pair rows again, for the pairs that have structures", fingerprint(LOCAL, P)[1] == rep.runs[0].pair_rows and rep.runs[0].pair_rows >= 1, (pair_local, fingerprint(LOCAL, P), rep.runs[0]))

        # unknown campaign
        try:
            bm.compute_metrics(s, [M], campaign="nope", dry_run=True, log=lambda m: None)
            check("unknown campaign is refused", False)
        except bm.MetricError as exc:
            check("unknown campaign is refused, listing the known ones", "'nope'" in str(exc) and "'euler'" in str(exc) and "'local'" in str(exc), str(exc))

        # dry run: scoped to local, everything is current -> nothing to do; and nothing is written
        logs = []
        rep = bm.compute_metrics(s, [M], campaign="local", dry_run=True, log=logs.append)
        check("dry run for local: nothing missing", rep.runs[0].todo == 0, rep.runs[0])
        check("the log names the campaign and its size", any("campaign 'local': 4 structure(s)" in m for m in logs), logs)

        # scoped recompute of local leaves euler untouched and gives local the same values again
        rep = bm.compute_metrics(s, [M], campaign="local", recompute=True, workers=1, log=lambda m: None)
        check("recompute of local: 4 values calculated", rep.runs[0].computed == 4 and not rep.failures, (rep.runs[0], rep.failures))
        check("... euler values and pair rows are unchanged", fingerprint(EULER, M) == before_euler, (fingerprint(EULER, M), before_euler))
        check("... local values and pair rows are the same again", fingerprint(LOCAL, M) == before_local, (fingerprint(LOCAL, M), before_local))

        # remove local values: a run for euler does not restore them, a run for local does
        con.execute("delete from boltz_structure_metric where metric_id=(select id from boltz_metric where name=?) and structure_id in "
                    "(select s.id from boltz_structure s join boltz_prediction p on p.id=s.prediction_id join boltz_job j on j.id=p.job_id "
                    "where j.campaign_id=? and s.model_index=0 limit 2)", (M, LOCAL))
        con.commit()
        check("two local values removed", fingerprint(LOCAL, M)[0] == 2)
        rep = bm.compute_metrics(s, [M], campaign="euler", workers=1, log=lambda m: None)
        check("a run for euler calculates nothing and leaves local alone", rep.runs[0].todo == 0 and fingerprint(LOCAL, M)[0] == 2, rep.runs[0])
        rep = bm.compute_metrics(s, [M], campaign="local", workers=1, log=lambda m: None)
        check("a run for local restores the two", rep.runs[0].todo == 2 and fingerprint(LOCAL, M) == before_local, (rep.runs[0], fingerprint(LOCAL, M)))
        check("... euler still unchanged", fingerprint(EULER, M) == before_euler)

        # no campaign = all campaigns, as before: nothing missing
        rep = bm.compute_metrics(s, [M], dry_run=True, log=lambda m: None)
        check("without a campaign everything is considered (nothing missing)", rep.runs[0].todo == 0, rep.runs[0])

        # a raised version: values of ALL campaigns go, only the chosen one is calculated, with a note
        spec = bm.REGISTRY[M]
        bm.REGISTRY[M] = dataclasses.replace(spec, version=spec.version + 1, function=lambda ctx: (1.0, None))
        try:
            logs = []
            rep = bm.compute_metrics(s, [M], campaign="local", workers=1, log=logs.append)
            check("version bump + campaign: note about all campaigns in the log", any("ALL campaigns" in m for m in logs), logs)
            check("... local recalculated with the new function", fingerprint(LOCAL, M)[0] == 4 and rep.runs[0].computed == 4, rep.runs[0])
            check("... euler values dropped (they are for the old version)", fingerprint(EULER, M)[0] == 0 and fingerprint(EULER, M)[1] == 0, fingerprint(EULER, M))
            rep = bm.compute_metrics(s, [M], campaign="euler", dry_run=True, log=lambda m: None)
            check("... and euler is now missing everything, until it is run", rep.runs[0].todo == before_euler[0], rep.runs[0])
        finally:
            bm.REGISTRY[M] = spec

    finish()
