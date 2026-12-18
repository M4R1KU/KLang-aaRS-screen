"""The growth medium of a run: "14 aa AI" (the default), "2xYT" or "TB"."""

from __future__ import annotations

DEFAULT_MEDIA = "14 aa AI"
MEDIA = (DEFAULT_MEDIA, "2xYT", "TB")

# how a run folder name spells them (after the ncAA); the match ignores case
FILENAME_TOKENS = {"14-aa-AI": DEFAULT_MEDIA, "2xYT": "2xYT", "TB": "TB"}


def media_from_token(token: str | None) -> str:
    """The medium a folder-name token stands for; no token = the default."""
    if not token:
        return DEFAULT_MEDIA
    for spelled, media in FILENAME_TOKENS.items():
        if token.lower() == spelled.lower():
            return media
    raise ValueError(f"unknown medium '{token}'")
