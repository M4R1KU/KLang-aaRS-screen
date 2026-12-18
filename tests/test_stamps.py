"""Timestamped Boltz output: the runner's helper and the runner itself. Usage: test_stamps.py <short work dir>"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from _helpers import ROOT as PROJECT, check, finish  # noqa: E402 (also puts the project root on sys.path)

SP = Path(__file__).parent
WORK = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(PROJECT / "cluster"))
from runner import copy_with_timestamps  # stdlib only: the runner carries its own copy

STAMP = re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] (.*)$")


class Trickle(io.RawIOBase):
    """A pipe stand-in that hands out the data in tiny pieces (and can pause between them)."""

    def __init__(self, data, size=1, pause=0.0):
        self.data, self.size, self.pause, self.pos = data, size, pause, 0

    def read1(self, n=-1):
        if self.pos >= len(self.data):
            return b""
        if self.pause and self.pos:
            time.sleep(self.pause)
        piece = self.data[self.pos:self.pos + self.size]
        self.pos += self.size
        return piece


def stamped(data, **kw):
    out = io.BytesIO()
    copy_with_timestamps(Trickle(data, **kw), out)
    return out.getvalue().decode(errors="replace").splitlines()


# ---- the helper
data = b"Line1\nProgress 10%\rProgress 20%\rProgress 30%\r\nLine2\r\n\n\nlast without newline"
for size in (1, 3, 65536):
    lines = stamped(data, size=size)
    texts = [STAMP.match(l).group(1) if STAMP.match(l) else None for l in lines]
    check(f"chunks of {size} byte(s): every line stamped, progress redraws thinned, text intact",
          texts == ["Line1", "Progress 10%", "Progress 30%", "Line2", "last without newline"], str(lines))
check("a redraw that is the last output is not lost", [STAMP.match(l).group(1) for l in stamped(b"a\nbar 50%\rbar 99%\r")] == ["a", "bar 50%", "bar 99%"])
slow = stamped(b"first\nsecond\n", size=6, pause=1.2)
check("the stamp is the time the line arrived", len(slow) == 2 and slow[0][:20] != slow[1][:20], str(slow))
check("non-UTF-8 bytes pass through", len(stamped(b"caf\xe9 \xff\n")) == 1)
out = io.BytesIO()
copy_with_timestamps(Trickle(b"a\rb\rc\rd\r\n", size=2), out, progress_interval=0.0)
check("interval 0 keeps every redraw", [STAMP.match(l).group(1) for l in out.getvalue().decode().splitlines()] == ["a", "b", "c", "d"])

# ---- fake boltz for the runner
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)
fake = SP / "fake_boltz.py"
cmd = WORK / "boltz.cmd"
cmd.write_text(f'@"{sys.executable}" "{fake}" %*\r\n')

# ---- the cluster runner (one job, one seed)
home = WORK / "h"
(home / "j0").mkdir(parents=True)
(home / "j0" / "j0.yaml").write_text("sequences:\n  - protein:\n      id: [A]\n      sequence: AAAA\n")
(home / "j0" / "run.json").write_text(json.dumps({"kind": "euler-job", "schema": 2, "id": "j0", "predictions": 1, "seeds": [42], "input_yaml": "j0.yaml",
                                                   "msa": "single-sequence", "msa_file": None, "boltz_args": ["--sampling_steps", "250"]}))
(home / "manifest.json").write_text(json.dumps({"jobs": [{"id": "j0", "predictions": 1, "seeds": [42]}]}))
env = dict(os.environ, AARS_BOLTZ_CMD=str(cmd), FAKE_BOLTZ_PROGRESS="1", FAKE_BOLTZ_SLEEP="0.05")
p = subprocess.run([sys.executable, str(PROJECT / "cluster" / "runner.py"), "--home-dir", str(home), "--scratch-dir", str(WORK / "s"),
                    "--max-runtime-minutes", "0", "--hard-stop-minutes", "0", "--no-resubmit"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
log = (WORK / "s" / "j0" / "seed-42" / "boltz.log").read_text().splitlines()
texts = [STAMP.match(l).group(1) if STAMP.match(l) else None for l in log]
check("runner: boltz.log lines are all stamped", log and None not in texts, str(log[:4]))
check("runner: progress thinned (not one line per redraw) but the final value is there", 1 < len(texts) < 10 and any("100%" in t for t in texts) and texts[-1] == "done", str(texts))
check("runner: the run finished normally", p.returncode == 0 and (WORK / "s" / "j0" / "result.json").exists() and json.loads((WORK / "s" / "j0" / "result.json").read_text())["status"] == "finished", p.stdout[-300:])

shutil.rmtree(WORK, ignore_errors=True)
finish()
