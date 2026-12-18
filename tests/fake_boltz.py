"""Stand-in for `boltz predict` (writes the files the runner looks for)."""
import json
import os
import sys
import time
from pathlib import Path

args = sys.argv[1:]
assert args[0] == "predict", args
yaml_path = Path(args[1])
out_dir = Path(args[args.index("--out_dir") + 1])
seed = int(args[args.index("--seed") + 1])
stem = yaml_path.stem
text = yaml_path.read_text()
msa_line = next((l.strip() for l in text.splitlines() if l.strip().startswith("msa:")), "")
log = os.environ.get("FAKE_BOLTZ_LOG")
if log:
    with open(log, "a") as handle:
        handle.write(json.dumps({"seed": seed, "stem": stem, "out": str(out_dir), "pid": os.getpid(), "t": time.time(),
                                 "server": "--use_msa_server" in args, "msa": msa_line, "cwd": os.getcwd(),
                                 "override": "--override" in args}) + "\n")
time.sleep(float(os.environ.get("FAKE_BOLTZ_SLEEP", "0.05")))
if os.environ.get("FAKE_BOLTZ_PROGRESS"):
    for i in range(1, 21):  # a tqdm-like bar: redraws with carriage returns
        sys.stdout.write(chr(13) + "  %d%%|bar|" % (i * 5))
        sys.stdout.flush()
        time.sleep(0.01)
    sys.stdout.write(chr(10))
    sys.stdout.flush()
if str(seed) in os.environ.get("FAKE_BOLTZ_FAIL_SEEDS", "").split(","):
    print("simulated Boltz failure")
    sys.exit(1)
results = out_dir / f"boltz_results_{stem}"
pred = results / "predictions" / stem
pred.mkdir(parents=True, exist_ok=True)
(pred / f"{stem}_model_0.cif").write_text("data_fake\n")
(pred / f"confidence_{stem}_model_0.json").write_text(json.dumps({"confidence_score": 0.5}))
if "--use_msa_server" in args:
    (results / "msa").mkdir(parents=True, exist_ok=True)
    (results / "msa" / f"{stem}_0.csv").write_text("key,sequence\n-1,AAAA\n")
if str(seed) in os.environ.get("FAKE_BOLTZ_FAIL_AFTER_OUTPUT", "").split(","):  # e.g. the affinity step crashes after the structure is written
    print("simulated Boltz failure after the structure was written")
    sys.exit(1)
print("done")
