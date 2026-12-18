"""Imported first by every script: puts the project root on sys.path so ``core`` can be imported when a script is run as
``python scripts/<name>.py`` (Python only puts the script's own folder there)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
