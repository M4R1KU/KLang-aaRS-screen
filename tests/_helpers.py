"""What the test scripts share. Every test starts with ``from _helpers import ROOT, check, finish`` (the folder of the script is
on ``sys.path`` when it runs as ``python tests/test_x.py``), which also puts the project root on ``sys.path`` so ``core`` and ``app``
can be imported, and ends with ``finish()``. FIXTURES, FIXTURE_DB, FIXTURE_STRUCTURES and FIXTURE_JOBS are the paths of the test data.

    check(name, ok, detail)   print PASS / FAIL for one check and remember it
    finish()                  print "N/M checks passed" and exit 1 if any check failed
    upgrade_to_head()         ``alembic upgrade head`` on the database of AARS_DB_PATH (a no-op on a migrated copy)
    check_schema_matches_models()   ``alembic check`` as a check
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"  # the frozen test data (see tests/fixtures/README.md), never the live database
FIXTURE_DB = FIXTURES / "fixture.db"
FIXTURE_STRUCTURES = FIXTURES / "boltz_structures"  # the structure files of the fixture's predictions
FIXTURE_JOBS = FIXTURES / "euler_jobs"  # a few job configurations as the job creator writes them (+ manifest.json)
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

results: list[bool] = []
failed: list[str] = []  # the names of the checks that failed


def check(name: str, ok, detail="") -> None:
    results.append(bool(ok))
    if not ok:
        failed.append(name)
    print(("PASS " if ok else "FAIL ") + name + (f"  [{str(detail)[:500]}]" if detail and not ok else ""), flush=True)


def finish() -> None:
    print(f"\n{sum(results)}/{len(results)} checks passed" + (f"; FAILED: {failed}" if failed else ""))
    sys.exit(1 if failed else 0)


def alembic_config():
    from alembic.config import Config

    return Config(str(ROOT / "alembic.ini"))


def upgrade_to_head() -> None:
    from alembic import command

    command.upgrade(alembic_config(), "head")


def check_schema_matches_models() -> None:
    from alembic import command

    try:
        command.check(alembic_config())
    except Exception as exc:  # noqa: BLE001 - alembic raises CommandError with the differences
        check("alembic check: models and database agree", False, exc)
    else:
        check("alembic check: models and database agree", True)
