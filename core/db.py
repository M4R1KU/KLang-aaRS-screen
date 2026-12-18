"""Database engine/session setup.

The engine opens the database file that ``core.paths.db_path()`` names **each time it makes a connection**, not once at import: when the user
sets the data folder in the app (``core.setup``), ``switch_database`` drops the pooled connections and everything that holds the engine or
``SessionLocal`` uses the new database from then on. Importing this module never fails because of the settings (a data folder that is not
there is reported when the first connection is made).
"""

from __future__ import annotations

import sqlite3

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from core.paths import DATABASE_NAME, db_path, default_data_dir
from core.user_config import ConfigError


class Base(DeclarativeBase):
    pass


def _current_database_name() -> str:
    """The file the engine's URL tells about (informational: the connections are made by `_connect`); the default one when the settings are wrong."""
    try:
        return str(db_path())
    except ConfigError:
        return str(default_data_dir() / DATABASE_NAME)


def _connect() -> sqlite3.Connection:
    path = db_path()  # raises ConfigError when the data folder is not there: no database is made in its place
    path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(path, check_same_thread=False)


def make_engine(*, echo: bool = False):
    engine = create_engine(f"sqlite:///{_current_database_name()}", creator=_connect, echo=echo)

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def switch_database() -> None:
    """Use the database of the current settings from now on: the pooled connections (to the old file) are dropped, new ones open the new file."""
    engine.dispose()
    engine.url = engine.url.set(database=_current_database_name())
