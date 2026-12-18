"""The database schema against the code: which Alembic revision the database is at, which one this version of the app needs, and the upgrade with a backup first.

The database is shared (it lives in the data folder, maybe on a network drive), so an upgrade changes it for everybody who uses it: the launcher asks before it does
that, and keeps a copy of the file in the backups folder of the user folder.
"""

from __future__ import annotations

import datetime as dt
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from core.paths import PROJECT_ROOT, backups_dir, db_path

# The migrations before ``d4a1e7b3c952`` were squashed into the baseline of that revision (see migrations/versions/d4a1e7b3c952_baseline.py). These are the ids they had: a database that is
# at one of them is older than this version can upgrade, and has to be brought to SQUASHED_AT by the version of the app from before the squash (Git history of migrations/versions/) first.
SQUASHED_AT = "d4a1e7b3c952"
LEGACY_REVISIONS = frozenset({
    '7d3b1e9a4c52',
    'a1c4e7b9d206',
    'a2d7f4c9e163',
    'a4e8c1d7f203',
    'a6e2d8c4f157',
    'a8d2f6c4b193',
    'a9d3e5b7c142',
    'b3f8d2a6e914',
    'b4d7e2a9c158',
    'b5d8f2a3c617',
    'b7c2d9e41f05',
    'b8e3a1d6f742',
    'b9e3a7c5d216',
    'c1e6b9d4a728',
    'c2f8b5d1e739',
    'c3e5a7f9b1d2',
    'c5a7e1b9d304',
    'c8f4a2d7b631',
    'c9e2f5a1b873',
    'c9f2a6d8e415',
    'd2b6e8f1a937',
    'd3f8a5c2b169',
    'd5f1a8c2e936',
    'd7a3e5c1f982',
    'e1c7a3d9b562',
    'e4c9a2d6b813',
    'e5a2c7b94d13',
    'e8a3b6d1c740',
    'f2b7c4a9d315',
    'f4a9c2d6e817',
    'f6d1b8e3a275',
})


def alembic_config() -> Config:
    """The Alembic settings of the project. ``AARS_MIGRATIONS_DIR`` names another folder of migrations (a copy with one more revision, in the tests that play a newer version of the app)."""
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    if os.environ.get("AARS_MIGRATIONS_DIR"):
        config.set_main_option("script_location", os.environ["AARS_MIGRATIONS_DIR"])
    return config


def head_revision() -> str | None:
    """The newest revision of the migrations this version of the app has."""
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def database_revision(path: Path) -> str | None:
    """The revision a database file is at (None: it has no ``alembic_version`` table, i.e. it was never put under Alembic, or is empty)."""
    with sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True) as con:
        try:
            row = con.execute("select version_num from alembic_version").fetchone()
        except sqlite3.OperationalError:
            return None
    return row[0] if row else None


@dataclass(frozen=True)
class SchemaStatus:
    path: Path
    current: str | None
    head: str | None

    @property
    def up_to_date(self) -> bool:
        return self.current == self.head

    @property
    def known(self) -> bool:
        """Whether the database's revision is one this version of the app has (a newer app may have upgraded it further)."""
        if self.current is None:
            return False
        try:
            return ScriptDirectory.from_config(alembic_config()).get_revision(self.current) is not None
        except Exception:  # noqa: BLE001 (alembic raises its own errors for an unknown revision)
            return False

    @property
    def too_old(self) -> bool:
        """The database is from before the migrations were squashed: this version cannot upgrade it (see LEGACY_REVISIONS)."""
        return self.current in LEGACY_REVISIONS

    @property
    def ahead(self) -> bool:
        """The database was upgraded by a newer version of the app than this one."""
        return self.current is not None and not self.known and not self.too_old

    @property
    def behind(self) -> bool:
        return self.known and not self.up_to_date


def schema_status() -> SchemaStatus | None:
    """The database of the current settings against this version's migrations; None when there is no database file yet (nothing to say about its schema)."""
    path = db_path()
    if not path.is_file():
        return None
    return SchemaStatus(path, database_revision(path), head_revision())


def backup_database(path: Path | None = None) -> Path:
    """A copy of the database in the backups folder (SQLite's own backup, so it is consistent even while someone has the file open)."""
    path = path or db_path()
    target_dir = backups_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{path.stem}-before-upgrade-{dt.datetime.now():%Y%m%d-%H%M%S}.db"
    with sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True) as source, sqlite3.connect(target) as copy:
        source.backup(copy)
    return target


def upgrade_database(*, backup: bool = True) -> Path | None:
    """Bring the database to the newest revision (``alembic upgrade head``), after a backup. Returns the backup file."""
    made = backup_database() if backup and db_path().is_file() else None
    command.upgrade(alembic_config(), "head")
    return made
