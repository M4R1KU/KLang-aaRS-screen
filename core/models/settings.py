"""The settings that every user of the database shares and that scripts need too (``core.appsettings``; the settings of one computer are in its ``config.json``)."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import func
from sqlalchemy.orm import Mapped, mapped_column

from core.db import Base


class AppSetting(Base):
    """One saved setting: its key (``core.appsettings.definitions``) and its value as JSON. A setting without a row has its default."""

    __tablename__ = "app_setting"

    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str] = mapped_column(nullable=False)  # JSON
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_by: Mapped[str | None]  # the initials of the user who saved it
