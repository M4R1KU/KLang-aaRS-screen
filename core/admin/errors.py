"""Exceptions of the admin package."""

from __future__ import annotations


class AdminError(ValueError):
    """A user-facing problem starting a task (unknown task, invalid parameter, ...)."""
