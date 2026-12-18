"""Run the tests, each on its own fresh copy of a database (the source is only read), several at a time.

    uv run python tests/run_all.py [--source DB] [--label NAME] [--keep] [-j N] [test_name ...]

Without test names every test runs. The source is the frozen fixture tests/fixtures/fixture.db (cut out of the live database once by
tests/fixtures/build_fixture.py) unless --source names another database; no test reads the live data. Results (log and
summary.txt of each test) go to outputs/tests/<label>/ (git-ignored); the work folders go to the temp folder. The database
copy of a test that passed is deleted again (about 100 MB each) unless --keep is given; that of a failed test is kept.
The tests do not share anything (own database copy, own work folder), so -j N of them run at the same time (default
min(6, CPUs); -j 1 runs them one after the other). The report lists the seconds each test took.

The copy is brought to the current revision (`alembic upgrade head`). A test that needs a particular starting state makes it itself in its copy (e.g. test_import empties the boltz tables,
test_dashboard the dashboard tables): the database changes over time and must not decide whether a test passes.
"""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIXTURE_DB = HERE / "fixtures" / "fixture.db"
FIXTURE_STRUCTURES = HERE / "fixtures" / "boltz_structures"

TESTS = [
    "test_boltz_constraints", "test_metrics", "test_posebusters", "test_import", "test_partial", "test_register", "test_runner",
    "test_conc", "test_stamps", "test_smiles", "test_without_jobs", "test_metrics_campaign", "test_dashboard",
    "test_path_rows", "test_baseline", "test_reports", "test_master_pages", "test_atlas", "test_media", "test_plate_page", "test_outdated_import", "test_analysis", "test_site_metrics", "test_replace_import", "test_structures_only",
    "test_substrate_parent", "test_missing_predictions", "test_path_check", "test_plip_metrics", "test_recycling_steps", "test_clean_structures", "test_remove_outdated", "test_paths", "test_setup", "test_path_safety", "test_mutation_map", "test_pair_links", "test_varioskan", "test_incubation", "test_run_files", "test_backfill_files", "test_scaffold_trna", "test_appsettings", "test_plasmid_layouts", "test_plate_editor", "test_selectors_outdated_literature", "test_no_substrate", "test_plate_color", "test_plate_upload_visibility", "test_plate_owner", "test_pair_filter", "test_packaging",
]
SLOWEST_FIRST = ["test_dashboard", "test_posebusters", "test_import", "test_master_pages", "test_runner"]  # so the long ones do not start last
STARTS_WITHOUT_BOLTZ_DATA = {"test_import"}  # the fixture has Boltz results


def has_data(db: Path) -> bool:
    con = sqlite3.connect(db)
    try:
        return con.execute("select count(*) from synthetase").fetchone()[0] > 0
    except sqlite3.OperationalError:
        return False
    finally:
        con.close()


def run(args: list[str], env: dict, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["uv", "run", *args], cwd=ROOT, env=env, **kw)


def run_test(test: str, source: Path, out: Path, label: str, keep: bool):
    """One test on its own database copy. Returns (exit code, the line to report, (copy s, upgrade s, test s))."""
    # short work path: the runner test needs short paths. The work folder is inside the user folder (the app only writes inside the user and data folders and the
    # folders the AARS_* variables name), next to the settings file: some tests empty their work folder, which must not take the settings with it
    user_dir = Path(tempfile.gettempdir()) / "aw" / label / f"{test[5:]}-u"
    work = user_dir / "w"
    shutil.rmtree(user_dir, ignore_errors=True)
    work.mkdir(parents=True)
    db = out / f"{test}.db"
    t0 = time.monotonic()
    shutil.copy(source, db)
    # no test may reach the real data folders: structures are read from the fixture (a test that stores structures sets its own folder),
    # the MSA cache, the admin runs, the xlsx copies of runs (in the user folder, not the work folder: a test may scan that for run folders) and the settings and user folders (settings, job folders; here the same folder) are empty folders of the work path
    env = {**os.environ, "AARS_DB_PATH": str(db), "AARS_BOLTZ_STRUCTURE_DIR": str(FIXTURE_STRUCTURES), "AARS_MSA_DIR": str(work / "msa_cache"),
           "AARS_ADMIN_DIR": str(work / "admin"), "AARS_PLATEREADER_FILES_DIR": str(user_dir / "platereader_files"), "AARS_USER_DIR": str(user_dir), "AARS_CONFIG_DIR": str(user_dir), "PYTHONIOENCODING": "utf-8"}
    # settings that are complete, or the app would ask for them first (tests/test_setup.py tests that)
    (user_dir / "config.json").write_text(json.dumps({"name": "Test User", "initials": "TU", "data_dir": str(ROOT / "data")}), encoding="utf-8")
    env.pop("AARS_DATA_DIR", None)  # nor a data folder the user set in the environment
    if test in STARTS_WITHOUT_BOLTZ_DATA:
        con = sqlite3.connect(db)
        con.execute("PRAGMA foreign_keys=OFF")
        for (table,) in con.execute("select name from sqlite_master where type='table' and name like 'boltz\\_%' escape '\\'").fetchall():
            con.execute(f"delete from {table}")
        con.commit()
        con.close()
    t1 = time.monotonic()
    upgraded = run(["alembic", "upgrade", "head"], env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t2 = time.monotonic()
    if upgraded.returncode or not has_data(db):
        return 1, f"{test} exit=1 : {source} cannot be brought to the current revision or has no synthetases (pass another database with --source)", (t1 - t0, t2 - t1, 0.0)
    log_path = out / f"{test}.log"
    try:
        with open(log_path, "wb") as log:
            proc = run(["python", str(HERE / f"{test}.py"), str(work)], env, stdout=log, stderr=subprocess.STDOUT, timeout=900)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        code = 124
    t3 = time.monotonic()
    tail = " ".join(log_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-2:])[:170]
    if code == 0 and not keep:
        db.unlink(missing_ok=True)
    shutil.rmtree(user_dir, ignore_errors=True)
    return code, f"{test} exit={code} ({t3 - t0:.0f} s) : {tail}", (t1 - t0, t2 - t1, t3 - t2)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=FIXTURE_DB, help="the database the tests start from (default: the frozen fixture, never the live database)")
    parser.add_argument("--label", default="latest", help="results go to outputs/tests/<label>/")
    parser.add_argument("--keep", action="store_true", help="keep the database copy of the tests that passed")
    parser.add_argument("-j", "--jobs", type=int, default=min(6, os.cpu_count() or 1), help="how many tests run at the same time (default min(6, CPUs))")
    parser.add_argument("tests", nargs="*", help=f"default: {' '.join(TESTS)}")
    ns = parser.parse_args()
    unknown = [t for t in ns.tests if t not in TESTS]
    if unknown:
        parser.error(f"unknown test(s): {', '.join(unknown)}; known: {', '.join(TESTS)}")
    chosen = ns.tests or TESTS
    order = sorted(chosen, key=lambda t: SLOWEST_FIRST.index(t) if t in SLOWEST_FIRST else len(SLOWEST_FIRST))

    out = ROOT / "outputs" / "tests" / ns.label
    out.mkdir(parents=True, exist_ok=True)
    source = ns.source.resolve()
    started = time.monotonic()
    results = {}  # test -> (code, line, timings)
    with ThreadPoolExecutor(max_workers=max(1, ns.jobs)) as pool:
        futures = {pool.submit(run_test, test, source, out, ns.label, ns.keep): test for test in order}
        for future in as_completed(futures):
            test = futures[future]
            results[test] = future.result()
            print(results[test][1], flush=True)
    elapsed = time.monotonic() - started

    summary = [results[t] for t in chosen]  # in the order of the list, not of the finish
    (out / "summary.txt").write_text("\n".join(line for _, line, _ in summary) + "\n", encoding="utf-8")
    print("\nseconds per test (copy of the database / alembic upgrade / the test itself):")
    for test, (_, _, (copy_s, upgrade_s, test_s)) in sorted(results.items(), key=lambda kv: -sum(kv[1][2])):
        print(f"  {test:24} {copy_s:6.1f} {upgrade_s:6.1f} {test_s:7.1f}")
    print(f"  {'sum':24} {sum(r[2][0] for r in results.values()):6.1f} {sum(r[2][1] for r in results.values()):6.1f} {sum(r[2][2] for r in results.values()):7.1f}   (wall clock {elapsed:.0f} s with -j {ns.jobs})")
    failed = [line.split()[0] for code, line, _ in summary if code]
    print(f"\n{len(summary) - len(failed)}/{len(summary)} tests passed" + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
