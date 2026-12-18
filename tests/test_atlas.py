"""The ESMC embeddings and the atlas (core/esmc_embeddings.py, scripts/compute_esmc_embeddings.py, core/atlas.py, app/routers/ui_atlas.py).

No download and no GPU: the pooling is checked on a tiny random ESMC model, the script runs end to end on a copy of that model placed where a downloaded one would be,
and the atlas page is checked on made-up vectors (one cluster per parent scaffold). AARS_DB_PATH = a scratch copy of the test fixture."""
import csv
import os
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

work = Path(tempfile.mkdtemp())
os.environ["AARS_EMBEDDINGS_DIR"] = str(work / "embeddings")
os.environ["AARS_MODELS_DIR"] = str(work / "models")

from _helpers import ROOT, check, check_schema_matches_models, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)
warnings.filterwarnings("ignore")

import numpy as np  # noqa: E402
import torch  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select, update  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.main import app  # noqa: E402
from core import atlas as atlas_core  # noqa: E402
from core import esmc_embeddings as ee  # noqa: E402
from core import paths  # noqa: E402
from core.db import engine  # noqa: E402
from core.models import Synthetase, SynthetaseSequence  # noqa: E402

client = TestClient(app)
check_schema_matches_models()

# -- where things are ------------------------------------------------------------------------------------------------

check("the embeddings file is ESMC-6B_mean.csv in the embeddings folder", ee.embeddings_path() == work / "embeddings" / "ESMC-6B_mean.csv")
check("the model weights are in the models folder (the user folder by default), not the data folder", ee.model_dir() == work / "models" / "ESMC-6B")
check("both folders may be written to", all(paths.confine(p) for p in (paths.embeddings_dir(), paths.models_dir())))
try:
    ee.write_embeddings(Path(tempfile.gettempdir()) / "elsewhere" / "x.csv", ee.Embeddings([], [], [], [], "m", np.zeros((0, 4), dtype=np.float32)))
    check("an embeddings file outside the allowed folders is refused", False)
except paths.PathError:
    check("an embeddings file outside the allowed folders is refused", True)
for bad in ("../x", "a/b", "..", "C:evil", "a\\b", "x/.."):
    try:
        slug = ee.model_slug(bad)
        ok = slug not in ("", ".", "..") and not any(c in slug for c in "/\\:")  # biohub/NAME keeps NAME; nothing else gets through
    except paths.PathError:
        ok = True
    check(f"model name {bad!r} cannot leave the folder", ok)

# -- what has to be embedded -----------------------------------------------------------------------------------------

with Session(engine) as db:
    wanted = ee.targets(db)
    n_sequences = len(db.scalars(select(SynthetaseSequence)).all())
check("every synthetase with a stored sequence is a target, in letters only", len(wanted) == n_sequences > 100 and all(t.sequence.isalpha() and t.sequence.isupper() for t in wanted))
check("nothing is embedded yet: all are missing", len(ee.missing_rows(wanted, None, ee.MODEL_REPO)) == len(wanted))
check("no file yet reads as None", ee.read_embeddings(ee.embeddings_path()) is None)

# -- the pooling, on a tiny random model -----------------------------------------------------------------------------

from esm.models.esmc import EsmcConfig, EsmcModel, EsmcTokenizer  # noqa: E402

torch.manual_seed(0)
config = EsmcConfig(hidden_size=32, num_attention_heads=2, num_hidden_layers=2, attn_implementation="sdpa")
tiny = EsmcModel(config).eval()
tokenizer = EsmcTokenizer()
by_length = sorted(wanted, key=lambda t: len(t.sequence))
trio = [by_length[0], by_length[len(by_length) // 2], by_length[-1]]
alone = [ee.embed(tiny, tokenizer, [t])[0] for t in trio]
batched = ee.embed(tiny, tokenizer, trio)
check("one vector of the model's width per synthetase", len(batched) == 3 and all(v.shape == (32,) and v.dtype == np.float32 for v in batched))
check("the lengths differ (so the batch is padded)", len({len(t.sequence) for t in trio}) == 3)
check("padding does not change a vector: alone = in a batch", all(np.allclose(a, b, atol=1e-4) for a, b in zip(alone, batched)), [float(np.abs(a - b).max()) for a, b in zip(alone, batched)])
# the mean of the residue rows of the last layer, by hand, without the start and end token
ids = tokenizer(trio[0].sequence, return_tensors="pt")["input_ids"]
with torch.inference_mode():
    hidden = tiny(input_ids=ids).last_hidden_state[0]
check("it is the mean of the residue rows of the last layer (start and end token left out)", np.allclose(hidden[1:-1].mean(0).numpy(), alone[0], atol=1e-4))

# -- the file --------------------------------------------------------------------------------------------------------

some = wanted[:5]
rng = np.random.default_rng(1)
new = [(t, rng.normal(size=8).astype(np.float32)) for t in some]
file = ee.merge(None, new, wanted, "x/Test-8")
path = work / "embeddings" / "Test-8_mean.csv"
ee.write_embeddings(path, file)
header = next(csv.reader(open(path, encoding="utf-8")))
check("the file starts with the fixed columns, then d0 ... d7", header[:5] == list(ee.FIXED_COLUMNS) and header[5:] == [f"d{i}" for i in range(8)])
back = ee.read_embeddings(path)
check("it reads back: ids, names, lengths, hashes, model", back.ids == [t.synthetase_id for t in some] and back.names == [t.name for t in some] and back.lengths == [len(t.sequence) for t in some]
      and back.hashes == [t.sha1 for t in some] and back.model == "x/Test-8")
check("... and the numbers to 6 digits", np.allclose(back.matrix, np.vstack([v for _, v in new]), rtol=1e-5, atol=1e-6))
check("a rerun only does what is missing", {t.synthetase_id for t in ee.missing_rows(wanted, back, "x/Test-8")} == {t.synthetase_id for t in wanted[5:]})
check("another model makes everything missing", len(ee.missing_rows(wanted, back, "x/Other")) == len(wanted))
check("--recompute makes everything missing", len(ee.missing_rows(wanted, back, "x/Test-8", recompute=True)) == len(wanted))
changed = ee.Target(some[0].synthetase_id, some[0].name, some[0].sequence + "A")
check("a synthetase whose sequence changed is missing again", [t.synthetase_id for t in ee.missing_rows([changed] + some[1:], back, "x/Test-8")] == [changed.synthetase_id])
merged = ee.merge(back, [(changed, np.ones(8, dtype=np.float32))], [changed] + some[1:] + wanted[5:7], "x/Test-8")
check("merge: new vector for the changed one, old ones kept, one that was never embedded is not invented",
      len(merged) == 5 and np.allclose(merged.matrix[0], 1.0) and np.allclose(merged.matrix[1:], back.matrix[1:], atol=1e-6) and merged.hashes[0] == changed.sha1)
(work / "embeddings" / "bad.csv").write_text("a,b\n1,2\n", encoding="utf-8")
try:
    ee.read_embeddings(work / "embeddings" / "bad.csv")
    check("a file that is not an embeddings file is refused", False)
except ValueError:
    check("a file that is not an embeddings file is refused", True)
check("no temporary file is left behind", not list((work / "embeddings").glob("*.tmp")))

# -- the script, end to end, on a tiny local model -------------------------------------------------------------------

tiny_dir = work / "models" / "ESMC-tiny"
tiny.save_pretrained(tiny_dir)
env = {**os.environ, "PYTHONIOENCODING": "utf-8"}


def script(*args):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "compute_esmc_embeddings.py"), "--model", "test/ESMC-tiny", *args], capture_output=True, text=True, encoding="utf-8", env=env, cwd=ROOT)


tiny_file = work / "embeddings" / "ESMC-tiny_mean.csv"
dry = script("--dry-run")
check("--dry-run says what is to do and writes nothing", dry.returncode == 0 and f"{len(wanted)} to do" in dry.stdout and "on this computer" in dry.stdout and not tiny_file.exists(), dry.stdout + dry.stderr)
first = script("--device", "cpu", "--dtype", "float32", "--limit", "12", "--batch-size", "5")
check("a first run with --limit 12 embeds 12", first.returncode == 0 and "wrote 12 embeddings" in first.stdout, first.stdout + first.stderr)
rest = script("--device", "cpu", "--dtype", "float32", "--batch-size", "16")
check("the next run does the rest and keeps the 12", rest.returncode == 0 and f"{len(wanted) - 12} to do" in rest.stdout and f"wrote {len(wanted)} embeddings" in rest.stdout, rest.stdout + rest.stderr)
done = ee.read_embeddings(tiny_file)
check("every synthetase is in the file once, with the width of the model", sorted(done.ids) == sorted(t.synthetase_id for t in wanted) and done.dimension == 32 and np.isfinite(done.matrix).all())
by_id = {t.synthetase_id: t for t in wanted}
sample = by_id[done.ids[7]]
check("a vector in the file is the one the model gives", np.allclose(done.matrix[7], ee.embed(tiny, tokenizer, [sample])[0], atol=1e-4))
again = script("--device", "cpu", "--dtype", "float32")
check("a third run has nothing to do", again.returncode == 0 and "nothing to do" in again.stdout, again.stdout + again.stderr)
one = script("--device", "cpu", "--dtype", "float32", "--synthetase", sample.name, "--recompute")
after = ee.read_embeddings(tiny_file)
check("--synthetase NAME --recompute redoes only that one and keeps the others", one.returncode == 0 and "1 to do" in one.stdout and len(after) == len(done), one.stdout + one.stderr)
missing_name = script("--synthetase", "no such synthetase")
check("an unknown --synthetase is an error", missing_name.returncode == 1 and "no synthetase" in missing_name.stdout)

# -- the projections and the neighbours --------------------------------------------------------------------------------

with Session(engine) as db:
    scaffold_of = {s.id: s.parent_scaffold_id for s in db.scalars(select(Synthetase))}
scaffolds = sorted({scaffold_of[t.synthetase_id] for t in wanted})
centres = {sc: rng.normal(size=24) * 6 for sc in scaffolds}
vectors = np.vstack([centres[scaffold_of[t.synthetase_id]] + rng.normal(size=24) for t in wanted]).astype(np.float32)
made = ee.Embeddings([t.synthetase_id for t in wanted], [t.name for t in wanted], [len(t.sequence) for t in wanted], [t.sha1 for t in wanted], ee.MODEL_REPO, vectors)
group = np.array([scaffold_of[i] for i in made.ids])
for method in ("pca", "tsne", "umap"):
    projection = atlas_core.project(made, method)
    xy = np.column_stack([projection.x, projection.y])
    check(f"{method}: a point per synthetase, scaled into the square -1 .. 1", xy.shape == (len(made), 2) and np.abs(xy).max() <= 1.0 + 1e-9 and np.isfinite(xy).all())
    # a synthetase is closer to the centre of its own scaffold than to the centre of the nearest other one
    own = {sc: xy[group == sc].mean(0) for sc in scaffolds}
    right = sum(np.linalg.norm(xy[i] - own[group[i]]) <= min(np.linalg.norm(xy[i] - own[s]) for s in scaffolds if s != group[i]) for i in range(len(made))) if len(scaffolds) > 1 else len(made)
    check(f"{method}: the clusters of the vectors stay apart on the plane", right >= 0.95 * len(made), right / len(made))
check("t-SNE and UMAP give the same plane twice (fixed seed)", all(np.allclose(atlas_core.project(made, m).x, atlas_core.project(made, m).x, atol=1e-5) for m in ("tsne", "umap")))
try:
    atlas_core.project(made, "isomap")
    check("an unknown projection is refused", False)
except ValueError:
    check("an unknown projection is refused", True)
probe = made.ids[0]
near = atlas_core.neighbours(made, probe, 10)
check("10 neighbours, the closest first, never the synthetase itself", len(near) == 10 and probe not in [i for i, _ in near] and [s for _, s in near] == sorted((s for _, s in near), reverse=True))
check("the neighbours are from the same scaffold (the vectors are made so)", all(group[made.ids.index(i)] == group[0] for i, _ in near[:5]))
check("a synthetase that is not in the file has no neighbours", atlas_core.neighbours(made, -1) == [])

# -- the page ---------------------------------------------------------------------------------------------------------

check("no embeddings file: the page says so, with the command and the file to expect", (j := client.get("/api/ui/atlas").json())["available"] is False and "compute_esmc_embeddings.py" in j["command"]
      and j["file"].endswith("ESMC-6B_mean.csv") and j["n_missing"] == len(wanted) and j["points"] == [])
check("... and the details of a synthetase still work without a file (no neighbours)", client.get(f"/api/ui/atlas/{wanted[0].synthetase_id}").json()["neighbours"] == [])
ee.write_embeddings(ee.embeddings_path(), made)
page = client.get("/api/ui/atlas", params={"method": "pca"}).json()
check("with the file: available, a point per synthetase, nothing missing", page["available"] and len(page["points"]) == len(wanted) and page["n_missing"] == 0 and page["n_changed"] == 0 and page["dimension"] == 24)
point = page["points"][0]
check("a point has name, place, scaffold, organism colour, mutations and how many substrates were tried", {"id", "name", "x", "y", "scaffold_id", "scaffold", "organism", "is_wildtype", "mutation_string", "tried"} <= set(point)
      and point["organism"]["color"].startswith("#"))
with Session(engine) as db:
    n_mut = {s.id: len(s.mutations) for s in db.scalars(select(Synthetase))}
check("a point has its number of mutations (substitutions) as the database has them, and some synthetases have none and some several", all(p["n_mutations"] == n_mut[p["id"]] for p in page["points"])
      and {p["n_mutations"] for p in page["points"]} >= {0} and max(p["n_mutations"] for p in page["points"]) > 1)
check("the scaffolds are listed with their counts", sum(s["n"] for s in page["scaffolds"]) == len(page["points"]) and [s["n"] for s in page["scaffolds"]] == sorted((s["n"] for s in page["scaffolds"]), reverse=True))
check("the t-SNE and UMAP planes differ from the PCA one, and the page lists the three", client.get("/api/ui/atlas", params={"method": "tsne"}).json()["points"][0]["x"] != point["x"]
      and client.get("/api/ui/atlas", params={"method": "umap"}).json()["points"][0]["x"] != point["x"] and [m["key"] for m in page["methods"]] == ["pca", "tsne", "umap"])
check("an unknown projection is a 400", client.get("/api/ui/atlas", params={"method": "isomap"}).status_code == 400)
detail = client.get(f"/api/ui/atlas/{probe}").json()
check("details: name, scaffold, mutations, length and what was tested", {"name", "scaffold", "organism", "mutation_string", "length", "tried", "plates", "literature", "neighbours"} <= set(detail) and detail["id"] == probe)
check("... with the 10 nearest synthetases and their similarity", [n["id"] for n in detail["neighbours"]] == [i for i, _ in near] and all(-1.0 <= n["similarity"] <= 1.0 for n in detail["neighbours"]))
check("details of a synthetase that does not exist: 404", client.get("/api/ui/atlas/999999").status_code == 404)

# the centred view: every scaffold moved to the same origin (its parent's vector taken off), then projected
with Session(engine) as db:
    wild = {s.id for s in db.scalars(select(Synthetase)) if s.is_wildtype}
is_wild = [i in wild for i in made.ids]
by_group = {sc: [r for r in range(len(made)) if group[r] == sc] for sc in scaffolds}
moved, without = atlas_core.centre_on_scaffolds(made, [int(g) for g in group], is_wild, "wildtype")
parents_ok = all(np.allclose(moved.matrix[[r for r in rows if is_wild[r]]].mean(axis=0), 0, atol=1e-9) for rows in by_group.values() if any(is_wild[r] for r in rows))
check("centre_on_scaffolds: the mean of a scaffold's wild types is 0, so every scaffold is at the same origin", parents_ok)
check("... a scaffold without a wild type is centred on its own average and reported", all(np.allclose(moved.matrix[by_group[sc]].mean(axis=0), 0, atol=1e-9) for sc in without) and set(without) == {sc for sc, rows in by_group.items() if not any(is_wild[r] for r in rows)}, without)
check("... the differences inside a scaffold are kept (only the parent's vector is taken off)", all(np.allclose(moved.matrix[r] - moved.matrix[r2], made.matrix[r] - made.matrix[r2], atol=1e-5) for rows in by_group.values() for r, r2 in zip(rows[:5], rows[1:6])))
mean_moved, none_without = atlas_core.centre_on_scaffolds(made, [int(g) for g in group], is_wild, "mean")
check("reference 'mean': every scaffold's own average is 0 and none is reported", none_without == [] and all(np.allclose(mean_moved.matrix[rows].mean(axis=0), 0, atol=1e-9) for rows in by_group.values()))
check("a row without a scaffold is left as it is", np.allclose(atlas_core.centre_on_scaffolds(made, [None] * len(made), is_wild)[0].matrix, made.matrix))
try:
    atlas_core.centre_on_scaffolds(made, [int(g) for g in group], is_wild, "nothing")
    check("an unknown reference is refused", False)
except ValueError:
    check("an unknown reference is refused", True)

standard = client.get("/api/ui/atlas", params={"method": "pca"}).json()
check("the standard page says it is not centred and lists the references", standard["centred"] is None and [r["key"] for r in standard["references"]] == ["wildtype", "mean"])
cen = client.get("/api/ui/atlas", params={"method": "pca", "centred": "true"}).json()
check("centred view: a point per synthetase, a plane of its own, and it says what it is centred on", cen["available"] and len(cen["points"]) == len(standard["points"]) and cen["centred"]["reference"] == "wildtype"
      and any(abs(a["x"] - b["x"]) > 1e-3 for a, b in zip(cen["points"], standard["points"])) and "around the parents" in cen["note"], cen.get("note"))
wild_by_scaffold: dict = {}
for p in cen["points"]:
    if p["is_wildtype"]:
        wild_by_scaffold.setdefault(p["scaffold_id"], []).append((p["x"], p["y"]))
check("PCA: the parents of every scaffold are at the centre of the plane (mean of its wild types at 0, 0)", wild_by_scaffold and all(abs(np.mean([x for x, _ in xy])) < 1e-4 and abs(np.mean([y for _, y in xy])) < 1e-4 for xy in wild_by_scaffold.values()), wild_by_scaffold)
check("... all points are inside the square -1 .. 1", all(abs(p["x"]) <= 1 + 1e-9 and abs(p["y"]) <= 1 + 1e-9 for p in cen["points"]))
check("... the scaffolds without a wild type are named", set(cen["centred"]["without_wildtype"]) == {s["name"] for s in standard["scaffolds"] if s["id"] not in wild_by_scaffold}, cen["centred"])
mean_page = client.get("/api/ui/atlas", params={"method": "pca", "centred": "true", "reference": "mean"}).json()
check("reference 'mean': centred on the scaffolds' averages, nothing without a wild type to report, and another plane", mean_page["centred"] == {"reference": "mean", "without_wildtype": []} and any(abs(a["x"] - b["x"]) > 1e-6 for a, b in zip(mean_page["points"], cen["points"])))
repeat = client.get("/api/ui/atlas", params={"method": "pca", "centred": "true"}).json()
check("the same every time", [(p["id"], p["x"], p["y"]) for p in repeat["points"]] == [(p["id"], p["x"], p["y"]) for p in cen["points"]])
check("t-SNE and UMAP also work on the centred vectors (euclidean distance)", all(len(client.get("/api/ui/atlas", params={"method": m, "centred": "true"}).json()["points"]) == len(standard["points"]) for m in ("tsne", "umap")))
check("an unknown reference is a 400", client.get("/api/ui/atlas", params={"centred": "true", "reference": "x"}).status_code == 400)

# the scaffold view: one scaffold alone, projected again and centred on the parent's own sequence
options = standard["scaffold_options"]
check("the page lists every scaffold that has embedded synthetases, with the count (also when all are drawn)", sum(o["n"] for o in options) == len(standard["points"]) and all({"id", "name", "n"} <= set(o) for o in options) and standard["scaffold_view"] is None)
big = next(o for o in sorted(options, key=lambda o: -o["n"]) if o["n"] >= 3 and any(is_wild[r] for r in by_group[o["id"]]))
sub = atlas_core.subset(made, [i for i, sc in zip(made.ids, group) if sc == big["id"]])
check("subset: the rows of the scaffold, in the order of the file", sub.ids == [i for i, sc in zip(made.ids, group) if sc == big["id"]] and sub.matrix.shape == (big["n"], 24) and np.allclose(sub.matrix, made.matrix[group == big["id"]]))
one = client.get("/api/ui/atlas", params={"method": "pca", "scaffold": big["id"]}).json()
check("scaffold view: only the synthetases of that scaffold, as many as the scaffold has", one["available"] and len(one["points"]) == big["n"] and {p["scaffold_id"] for p in one["points"]} == {big["id"]})
check("... the other scaffolds are still on offer, with the same counts", one["scaffold_options"] == options)
view = one["scaffold_view"]
wild_ids = sorted(p["id"] for p in one["points"] if p["is_wildtype"])
check("... it says what it is centred on: the wild-type synthetases of the scaffold", view["id"] == big["id"] and view["name"] == big["name"] and view["centre"] == "wildtype" and sorted(view["centre_ids"]) == wild_ids and wild_ids, view)
xs = np.array([p["x"] for p in one["points"] if p["is_wildtype"]]); ys = np.array([p["y"] for p in one["points"] if p["is_wildtype"]])
check("... the wild type is at the centre (the mean of the wild types at 0, 0)", abs(xs.mean()) < 1e-4 and abs(ys.mean()) < 1e-4, (xs.mean(), ys.mean()))
check("... all points are inside the square -1 .. 1", all(abs(p["x"]) <= 1 + 1e-9 and abs(p["y"]) <= 1 + 1e-9 for p in one["points"]))
in_all = {p["id"]: p for p in standard["points"]}
check("... the plane is calculated again on these synthetases (not the same places as in the view of all)", any(abs(in_all[p["id"]]["x"] - p["x"]) > 1e-3 for p in one["points"]))
again = client.get("/api/ui/atlas", params={"method": "pca", "scaffold": big["id"]}).json()
check("... and the same every time", [(p["id"], p["x"], p["y"]) for p in again["points"]] == [(p["id"], p["x"], p["y"]) for p in one["points"]])
check("... also for t-SNE and UMAP", all(len(client.get("/api/ui/atlas", params={"method": m, "scaffold": big["id"]}).json()["points"]) == big["n"] for m in ("tsne", "umap")))
both = client.get("/api/ui/atlas", params={"method": "pca", "scaffold": big["id"], "centred": "true"}).json()
bx = np.array([p["x"] for p in both["points"] if p["is_wildtype"]]); by = np.array([p["y"] for p in both["points"] if p["is_wildtype"]])
check("with the centred view too: the scaffold alone, its vectors centred on the parent (the wild types at 0, 0), and both are reported", len(both["points"]) == big["n"] and both["centred"]["reference"] == "wildtype" and both["scaffold_view"]["id"] == big["id"]
      and abs(bx.mean()) < 1e-4 and abs(by.mean()) < 1e-4)
check("an unknown scaffold is a 404", client.get("/api/ui/atlas", params={"scaffold": 999999}).status_code == 404)
small_ones = [o for o in options if o["n"] < 3]
check("a scaffold with fewer than 3 synthetases has no atlas of its own (400)", all(client.get("/api/ui/atlas", params={"scaffold": o["id"]}).status_code == 400 for o in small_ones))
check("centre on the middle of the group when there is no wild type", (lambda c: c[1] == "centroid" and abs(c[0].x.mean()) < 1e-9)(atlas_core.centre(atlas_core.project(sub, "pca"), [])))

# several models: the page offers the ones that have a file, ESMC-6B first and by default
check("one file: the page lists one model, so there is nothing to choose", [m["key"] for m in page["models"]] == ["biohub/ESMC-6B"] and page["model"] == "biohub/ESMC-6B")
small = ee.Embeddings(made.ids, made.names, made.lengths, made.hashes, "biohub/ESMC-300M", made.matrix[:, :8].copy())
ee.write_embeddings(ee.embeddings_path("biohub/ESMC-300M"), small)
check("available_models: the files that exist, the default first", ee.available_models() == ["biohub/ESMC-6B", "biohub/ESMC-300M"])
both = client.get("/api/ui/atlas", params={"method": "pca"}).json()
check("two files: both are listed, ESMC-6B is the default", [m["key"] for m in both["models"]] == ["biohub/ESMC-6B", "biohub/ESMC-300M"] and both["model"] == "biohub/ESMC-6B" and both["dimension"] == 24)
other = client.get("/api/ui/atlas", params={"method": "pca", "model": "biohub/ESMC-300M"}).json()
check("model=ESMC-300M shows that file (its model name, its width, its own plane)", other["model"] == "biohub/ESMC-300M" and other["embedding_model"] == "biohub/ESMC-300M" and other["dimension"] == 8 and other["points"][0]["x"] != both["points"][0]["x"])
check("a model without a file falls back to the default", client.get("/api/ui/atlas", params={"model": "biohub/ESMC-600M"}).json()["model"] == "biohub/ESMC-6B")
check("an unknown model name cannot reach a file: it falls back too", client.get("/api/ui/atlas", params={"model": "../../x"}).json()["model"] == "biohub/ESMC-6B")
near_small = atlas_core.neighbours(small, probe, 10)
check("the neighbours in the sidebar come from the chosen model", [n["id"] for n in client.get(f"/api/ui/atlas/{probe}", params={"model": "biohub/ESMC-300M"}).json()["neighbours"]] == [i for i, _ in near_small])

# a sequence that changes after the embedding: that synthetase is left out and reported, one without any embedding is reported
with Session(engine) as db:
    db.execute(update(SynthetaseSequence).where(SynthetaseSequence.synthetase_id == wanted[0].synthetase_id).values(sequence=wanted[0].sequence + "A"))
    db.commit()
changed_page = client.get("/api/ui/atlas", params={"method": "pca"}).json()
check("a sequence that changed after the embedding: not drawn, counted as changed", wanted[0].synthetase_id not in [p["id"] for p in changed_page["points"]] and changed_page["n_changed"] == 1 and len(changed_page["points"]) == len(wanted) - 1)
ee.write_embeddings(ee.embeddings_path(), ee.merge(made, [], wanted[:50], ee.MODEL_REPO))
partial = client.get("/api/ui/atlas", params={"method": "pca"}).json()
check("an incomplete file: the others are reported as missing", partial["available"] and partial["n_missing"] == len(wanted) - 50 and len(partial["points"]) <= 49)
ee.write_embeddings(ee.embeddings_path(), ee.merge(made, [], wanted[:2], ee.MODEL_REPO))
check("fewer than 3 embeddings is not an atlas", client.get("/api/ui/atlas").json()["available"] is False)
ee.embeddings_path().unlink()
only = client.get("/api/ui/atlas", params={"method": "pca"}).json()
check("only a smaller model has a file: it is shown by default, with nothing to choose", only["available"] and only["model"] == "biohub/ESMC-300M" and [m["key"] for m in only["models"]] == ["biohub/ESMC-300M"])
ee.embeddings_path("biohub/ESMC-300M").unlink()
check("no file at all: not calculated yet, for the default model", (j := client.get("/api/ui/atlas").json())["available"] is False and j["model"] == "biohub/ESMC-6B" and j["models"] == [])

# -- the admin task ---------------------------------------------------------------------------------------------------

from app.routers import ui_admin  # noqa: E402
from core.admin import get_task  # noqa: E402

task = get_task("esmc-embeddings")
check("the admin page has a task for the embeddings: its script exists, it has a dry run and is marked as needing a GPU", task is not None and task.available and task.has_dry_run and task.needs_gpu and task.script == "scripts/compute_esmc_embeddings.py")
check("other tasks are not marked as needing a GPU", all(not t.needs_gpu for t in __import__("core.admin", fromlist=["TASKS"]).TASKS if t.id != "esmc-embeddings"))
args, clean = task.build_args({"model": "biohub/ESMC-300M", "synthetase": "AzoB", "limit": "5", "batch_size": "4", "dtype": "float32"})
check("its options become script arguments", args == ["--model=biohub/ESMC-300M", "--synthetase=AzoB", "--limit=5", "--batch-size=4", "--dtype=float32"], args)
check("the model is ESMC-6B by default (the form starts with it; left out, the script uses it)", task.build_args({"model": "biohub/ESMC-6B"})[0] == ["--model=biohub/ESMC-6B"] and task.build_args({})[0] == [] and next(p for p in task.params if p.name == "model").start == ee.MODEL_REPO == "biohub/ESMC-6B")
check("the models offered are the three published ESMC repositories, the first is the default", next(p for p in task.params if p.name == "model").choices == ("biohub/ESMC-6B", "biohub/ESMC-600M", "biohub/ESMC-300M"))
try:
    task.build_args({"model": "someone/else"})
    check("a model that is not offered is refused", False)
except Exception:  # noqa: BLE001 - AdminError
    check("a model that is not offered is refused", True)
try:
    task.build_args({"dtype": "int8"})
    check("a precision that is not offered is refused", False)
except Exception:  # noqa: BLE001 - AdminError
    check("a precision that is not offered is refused", True)
script_help = subprocess.run([sys.executable, str(ROOT / "scripts" / "compute_esmc_embeddings.py"), "--help"], capture_output=True, text=True, encoding="utf-8", env=env, cwd=ROOT).stdout
check("every flag of the task is one the script has", all(flag in script_help for flag in ["--model", "--synthetase", "--limit", "--batch-size", "--dtype", "--dry-run"]))
ui_admin.gpu_names = lambda: ["Test GPU (32 GB)"]
entry = next(t for t in client.get("/api/ui/admin").json()["tasks"] if t["id"] == "esmc-embeddings")
check("the page data says it needs a GPU and which one this computer has", entry["needs_gpu"] and entry["gpus"] == ["Test GPU (32 GB)"] and entry["gpu_hint"] and entry["group"] == "Embeddings" and "GPU" in entry["confirm"])
ui_admin.gpu_names = lambda: []
entry = next(t for t in client.get("/api/ui/admin").json()["tasks"] if t["id"] == "esmc-embeddings")
check("without a GPU the confirmation says so", entry["gpus"] == [] and "No NVIDIA GPU was found" in entry["confirm"])
check("a task that needs no GPU is not asked about one", next(t for t in client.get("/api/ui/admin").json()["tasks"] if t["id"] == "msa-cache")["gpus"] == [])
from core.admin import gpu  # noqa: E402

check("the GPU check never raises (nvidia-smi missing or failing = no GPU)", isinstance(gpu.gpu_names(), list))

# -- the other colourings: measured activity and literature calls --------------------------------------------------------------

from collections import defaultdict  # noqa: E402

from sqlalchemy import text  # noqa: E402

with Session(engine) as db:
    raw = db.execute(text(
        "SELECT pw.synthetase_id, r.substrate_id, wm.relative_to_wt FROM well_measurement wm JOIN plate_well pw ON pw.id = wm.plate_well_id JOIN run r ON r.id = wm.run_id "
        "WHERE pw.role = 'assigned_construct' AND r.substrate_id IS NOT NULL AND wm.in_analysis_set = 1 AND wm.relative_to_wt IS NOT NULL")).all()
    calls = db.execute(text("SELECT synthetase_id, substrate_id, outcome FROM synthetase_substrate_activity")).all()
pair_values = defaultdict(list)
for synthetase_id, substrate_id, value in raw:
    pair_values[(synthetase_id, substrate_id)].append(value)
pair_mean = {k: sum(v) / len(v) for k, v in pair_values.items()}
substrate_a = max({sid for _, sid in pair_mean}, key=lambda sid: sum(1 for _, s2 in pair_mean if s2 == sid))
check("the fixture has measurements to colour by", len(pair_mean) > 20 and len({sid for _, sid in pair_mean}) > 3)

one = client.get("/api/ui/atlas/colours", params={"mode": "activity", "substrate": substrate_a}).json()
expected_one = {str(syn): v for (syn, sid), v in pair_mean.items() if sid == substrate_a}
check("activity on one substrate: the mean of each synthetase's measurements on it (analysis set, relative to the WT)", one["mode"] == "activity" and one["substrate"] == substrate_a
      and one["values"].keys() == expected_one.keys() and all(abs(one["values"][k] - expected_one[k]) < 1e-9 for k in expected_one) and one["substrate_label"])
best = client.get("/api/ui/atlas/colours", params={"mode": "activity"}).json()
expected_best = {}
for (syn, _), v in pair_mean.items():
    expected_best[str(syn)] = max(v, expected_best.get(str(syn), v))
check("activity over all substrates: the best of the pair means", best["substrate"] is None and best["values"].keys() == expected_best.keys() and all(abs(best["values"][k] - expected_best[k]) < 1e-9 for k in expected_best))
check("... with the substrates to choose from, each with how many synthetases were measured on it", {o["id"]: o["n"] for o in best["options"]} == {sid: sum(1 for _, s2 in pair_mean if s2 == sid) for sid in {sid for _, sid in pair_mean}}
      and [o["label"].lower() for o in best["options"]] == sorted(o["label"].lower() for o in best["options"]))
check("a substrate without measurements: 404", client.get("/api/ui/atlas/colours", params={"mode": "activity", "substrate": -5}).status_code == 404)
check("an unknown mode: 400", client.get("/api/ui/atlas/colours", params={"mode": "mass"}).status_code == 400)

lit_all = client.get("/api/ui/atlas/colours", params={"mode": "literature"}).json()
by_syn = defaultdict(set)
for syn, sid, outcome in calls:
    by_syn[syn].add(outcome)
check("literature, any substrate: active if there is an active call, else inactive; none = no entry", lit_all["values"] == {str(syn): ("active" if "active" in found else "inactive") for syn, found in by_syn.items()} and len(lit_all["values"]) > 5)
substrate_l = max({sid for _, sid, _ in calls}, key=lambda sid: sum(1 for _, s2, _ in calls if s2 == sid))
lit_one = client.get("/api/ui/atlas/colours", params={"mode": "literature", "substrate": substrate_l}).json()
found_one = defaultdict(set)
for syn, sid, outcome in calls:
    if sid == substrate_l:
        found_one[syn].add(outcome)
check("literature, one substrate: its calls, 'conflicting' where papers disagree", lit_one["values"] == {str(syn): ("conflicting" if len(f) > 1 else next(iter(f))) for syn, f in found_one.items()} and lit_one["substrate_label"])
check("the options of the literature mode are the substrates with calls", {o["id"] for o in lit_all["options"]} == {sid for _, sid, _ in calls})

finish()
