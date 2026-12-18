"""Build the test database: a small, frozen, anonymized database and the files that go with it, cut out of a copy of the live database.

    uv run python tests/fixtures/build_fixture.py [--source data/klang_aaRS_screen.db] [--seed N] [--force]

ONE-OFF. The live database is only read (a copy is made through SQLite's backup API). The tests start from the fixture, never from the
live database, so the data that is in the tool at the moment does not decide whether a test passes. Rebuild it only when a test needs
something the fixture does not have; commit the result (tests/fixtures/ is tracked: the database through Git LFS, see .gitattributes).

What the fixture holds (see README.md in this folder):
  * the whole master data (synthetases, substrates, reporters, references, plates, runs, measurements), frozen as it was and then anonymized
    (anonymize.py: pseudonyms, scrambled mutations and sequences, no personal names, paths or plasmid collection);
  * Boltz data for a few jobs only: seven synthetases x four substrates of the euler campaign (amp jobs with all five predictions), two
    outdated euler jobs, two jobs of euler-rec10 and every job of the local campaign, with their structures, affinities, chains, MSA
    rows and the values of all metrics (the pair rows are recalculated from them, so they agree);
  * boltz_structures/: the structure files of those predictions (gzipped cif, the same names as in data/boltz_structures);
  * euler_jobs/: six job configurations (run.json and input yaml, manifest.json) as the job creator writes them, for the importer tests.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from anonymize import anonymize  # noqa: E402

# the grid of the euler campaign: the lowest synthetase id of each kind that has all the substrates (organism, wild type?)
SYNTHETASE_KINDS = [  # (organism, wild type?, how many synthetases)
    ("Methanosarcina barkeri", 1, 1), ("Methanosarcina barkeri", 0, 3), ("Methanosarcina mazei", 0, 1),
    ("Methanomethylophilus alvus", 0, 1), ("Methanocaldococcus jannaschii", 0, 1),
]
SUBSTRATE_IDS = [33, 44, 49, 57]  # AcK, Phe, 4-BrF, CbzK: a lysine, two phenylalanines of different size and a bulky carbamate
N_OUTDATED, N_REC10, N_JOB_FOLDERS = 2, 2, 6


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--source", type=Path, default=ROOT / "data" / "klang_aaRS_screen.db")
    parser.add_argument("--force", action="store_true", help="replace an existing fixture")
    parser.add_argument("--seed", type=int, default=20261218, help="the seed of the anonymization (the same seed gives the same pseudonyms)")
    parser.add_argument("--key", type=Path, default=ROOT / "outputs" / "anonymization_key.json", help="where the mapping back to the real names is written (keep it out of the repository)")
    args = parser.parse_args()
    target = HERE / "fixture.db"
    if target.exists() and not args.force:
        sys.exit(f"{target} exists: pass --force to replace it")
    structures_dir = ROOT / "data" / "boltz_structures"

    fixture_structures = HERE / "boltz_structures"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "fixture.db"
        copy_database(args.source, work)
        con = sqlite3.connect(work)
        con.execute("pragma foreign_keys=off")
        keep = choose_jobs(con)
        cut_down(con, keep)
        con.commit()
        problems = con.execute("pragma foreign_key_check").fetchall()
        if problems:
            sys.exit(f"foreign key problems in the fixture: {problems[:5]}")
        paths = [r[0] for r in con.execute("select structure_path from boltz_structure")]
        con.close()

        shutil.rmtree(fixture_structures, ignore_errors=True)
        for relative in paths:
            destination = fixture_structures / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(structures_dir / relative, destination)
        refresh_pair_rows(work, fixture_structures)
        write_job_folders(work, HERE / "euler_jobs")
        con = sqlite3.connect(work)
        key = anonymize(con, args.seed)  # also renames the structure and job folders that were just made
        con.execute("vacuum")
        con.close()
        shutil.copy(work, target)
    args.key.parent.mkdir(parents=True, exist_ok=True)
    args.key.write_text(json.dumps(key, indent=1, ensure_ascii=False), encoding="utf-8")

    print(f"fixture: {target} ({target.stat().st_size / 1e6:.1f} MB), {len(paths)} structure files "
          f"({sum(p.stat().st_size for p in fixture_structures.rglob('*.gz')) / 1e6:.1f} MB)")


def refresh_pair_rows(database: Path, structures: Path) -> None:
    """Make the pair rows agree with the structure values that are kept: the source can hold pair rows that are older than the
    values (e.g. after a prediction was replaced), and a test that recalculates them would then see them change."""
    con = sqlite3.connect(database)
    con.execute("delete from boltz_pair_metric_structure")  # (foreign keys are off here: no cascade)
    con.execute("delete from boltz_pair_metric")
    con.commit()
    con.close()
    env = {**os.environ, "AARS_DB_PATH": str(database), "AARS_BOLTZ_STRUCTURE_DIR": str(structures), "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "compute_boltz_metrics.py"), "--workers", "1"],
                          cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit("compute_boltz_metrics.py failed:\n" + done.stdout[-800:] + "\n" + done.stderr[-800:])


def copy_database(source: Path, destination: Path) -> None:
    reader = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    writer = sqlite3.connect(destination)
    reader.backup(writer)
    reader.close()
    writer.close()


def choose_jobs(con: sqlite3.Connection) -> list[int]:
    """The ids of the Boltz jobs the fixture keeps."""
    campaign = dict(con.execute("select name, id from boltz_campaign").fetchall())
    complete = lambda: (  # noqa: E731 - one condition used twice below
        "j.campaign_id=:c and j.outdated_reason is null and j.substrate_form='amp' and j.oligomeric_state='dimer' "
        "and (select count(*) from boltz_prediction p where p.job_id=j.id)=5")
    keep: list[int] = []
    for organism, wild_type, how_many in SYNTHETASE_KINDS:
        synthetases = con.execute(
            f"select j.synthetase_id from boltz_job j join synthetase s on s.id=j.synthetase_id join parent_scaffold ps on ps.id=s.parent_scaffold_id "
            f"where {complete()} and j.substrate_id in ({','.join(map(str, SUBSTRATE_IDS))}) and ps.organism=:o "
            "and (not exists (select 1 from synthetase_mutation m where m.synthetase_id=s.id) and not exists (select 1 from synthetase_loop_replacement l where l.synthetase_id=s.id) "
            "and exists (select 1 from synthetase_sequence q where q.synthetase_id=s.id))=:w "
            "group by j.synthetase_id having count(distinct j.substrate_id)=:n order by j.synthetase_id limit :k",
            {"c": campaign["euler"], "o": organism, "w": wild_type, "n": len(SUBSTRATE_IDS), "k": how_many}).fetchall()
        if len(synthetases) < how_many:
            sys.exit(f"fewer than {how_many} synthetase(s) of {organism} (wild type {wild_type}) with all of the substrates {SUBSTRATE_IDS}")
        for (synthetase,) in synthetases:
            keep += [r[0] for r in con.execute(
                f"select j.id from boltz_job j where {complete()} and j.synthetase_id=:s and j.substrate_id in ({','.join(map(str, SUBSTRATE_IDS))}) order by j.id", {"c": campaign["euler"], "s": synthetase})]
    outdated = [r[0] for r in con.execute(
        "select j.id from boltz_job j where j.campaign_id=? and j.outdated_reason is not null and exists (select 1 from boltz_prediction p where p.job_id=j.id) order by j.id limit ?",
        (campaign["euler"], N_OUTDATED))]
    rec10 = [r[0] for r in con.execute(
        "select j.id from boltz_job j where j.campaign_id=? and (select count(*) from boltz_prediction p where p.job_id=j.id)=5 order by j.id limit ?",
        (campaign["euler-rec10"], N_REC10))]
    local = [r[0] for r in con.execute("select id from boltz_job where campaign_id=? order by id", (campaign["local"],))]
    return keep + outdated + rec10 + local


def cut_down(con: sqlite3.Connection, keep_jobs: list[int]) -> None:
    """Delete the Boltz rows the fixture does not keep (bottom up, the foreign keys are off)."""
    con.execute("create temp table keep_job(id integer primary key)")
    con.executemany("insert into keep_job values (?)", [(i,) for i in keep_jobs])
    con.execute("create temp table keep_prediction as select id from boltz_prediction where job_id in (select id from keep_job)")
    con.execute("create temp table keep_structure as select id from boltz_structure where prediction_id in (select id from keep_prediction)")
    con.execute("delete from boltz_structure_metric where structure_id not in (select id from keep_structure)")
    con.execute("delete from boltz_affinity where structure_id not in (select id from keep_structure)")
    con.execute("delete from boltz_structure where id not in (select id from keep_structure)")
    con.execute("delete from boltz_prediction where id not in (select id from keep_prediction)")
    con.execute("delete from boltz_chain where job_id not in (select id from keep_job)")
    con.execute("delete from boltz_job where id not in (select id from keep_job)")
    # pair rows: the links of the deleted predictions / structures go, then the rows without links, then the summary rows that no longer
    # summarise all the predictions they did (the pair metric rows are made again from the kept structures by refresh_pair_rows)
    con.execute("delete from boltz_pair_summary_prediction where prediction_id not in (select id from boltz_prediction)")
    con.execute("delete from boltz_pair_summary where id not in (select pair_summary_id from boltz_pair_summary_prediction)")
    con.execute("delete from boltz_pair_summary where n_predictions != (select count(*) from boltz_pair_summary_prediction l where l.pair_summary_id = boltz_pair_summary.id)")
    con.execute("delete from boltz_pair_metric_structure where structure_id not in (select id from boltz_structure)")
    con.execute("delete from boltz_pair_metric where id not in (select pair_metric_id from boltz_pair_metric_structure)")
    con.execute("delete from boltz_msa where id not in (select msa_id from boltz_job where msa_id is not null)")
    con.execute("delete from boltz_input_sequence where id not in (select input_sequence_id from boltz_msa where input_sequence_id is not null) "
                "and id not in (select protein_sequence_id from boltz_job) and id not in (select trna_sequence_id from boltz_job)")


def write_job_folders(database: Path, destination: Path) -> None:
    """The job configurations (run.json, input yaml, manifest.json) of the first pairs of the fixture's master data, written by the job
    creator without registering anything, for the importer tests. They share one MSA file, as the jobs of one synthetase do."""
    shutil.rmtree(destination, ignore_errors=True)
    with tempfile.TemporaryDirectory() as empty_msa_cache:
        env = {**os.environ, "AARS_DB_PATH": str(database), "AARS_MSA_DIR": empty_msa_cache, "PYTHONIOENCODING": "utf-8"}
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "create_euler_jobs.py"), "--pairs", "tested", "--limit", str(N_JOB_FOLDERS),
                               "--out", str(destination), "--substrate-form", "amp", "--no-register"], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit("create_euler_jobs.py failed: " + done.stdout[-800:] + " " + done.stderr[-800:])
    for extra in destination.iterdir():  # the runner files that go with the jobs on the cluster are not needed here
        if extra.is_file() and extra.name != "manifest.json":
            extra.unlink()
    configs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(destination.glob("*/run.json"))]
    if len(configs) != N_JOB_FOLDERS or len({c["msa_file"] for c in configs}) != 1:
        sys.exit(f"expected {N_JOB_FOLDERS} job folders that share one MSA file, got {[(c['synthetase_name'], c['msa_file']) for c in configs]}")


if __name__ == "__main__":
    main()
