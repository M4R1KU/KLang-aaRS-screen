"""Whether this computer has an NVIDIA GPU, for the admin tasks that need one (``AdminTask.needs_gpu``).

Asked of ``nvidia-smi`` instead of torch: importing torch takes seconds and holds memory in the web server, and the question is only "is there a GPU to run the script on".
"""

from __future__ import annotations

import shutil
import subprocess
import time

_cache: tuple[float, list[str]] | None = None
CACHE_SECONDS = 30


def gpu_names() -> list[str]:
    """The NVIDIA GPUs of this computer with their memory (e.g. ``NVIDIA RTX 5000 Ada Generation (32 GB)``); [] if there is none or the driver is not installed."""
    global _cache
    if _cache is not None and time.monotonic() - _cache[0] < CACHE_SECONDS:
        return _cache[1]
    names: list[str] = []
    exe = shutil.which("nvidia-smi")
    if exe:
        try:
            out = subprocess.run([exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10, check=True).stdout
            for line in out.splitlines():
                name, _, memory = line.rpartition(",")
                try:
                    names.append(f"{name.strip()} ({float(memory) / 1024:.0f} GB)")
                except ValueError:
                    names.append(line.strip())
        except (OSError, subprocess.SubprocessError):
            names = []
    _cache = (time.monotonic(), names)
    return names
