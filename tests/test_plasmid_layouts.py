"""The plasmid map is laid out for what is shown (core/plasmid_map_view.py, core/plasmid_linear_view.py): one layout for each of the four ways to show the primers and the labels,
each with its own labels and its own visible part of the drawing, so the map is cropped to what is shown. AARS_DB_PATH = a scratch copy."""
import os
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)
reporters = client.get("/api/ui/reporters").json()["reporters"]
checked = 0
for reporter in [r for r in reporters if r["plasmid_map_id"]][:4]:
    viewer = client.get(f"/api/ui/reporters/{reporter['id']}").json()["viewer"]
    name = reporter["name"]
    circular, linear = viewer["circular"], viewer["linear"]
    details = circular["details"]
    has_primers = any(d["kind"] == "primer" for d in details.values())
    for view_name, view in (("circular", circular), ("linear", linear)):
        layouts = view["layouts"]
        check(f"{name}, {view_name}: a layout for each of the four ways to show the map", sorted(layouts) == ["00", "01", "10", "11"], sorted(layouts))
        area = lambda key: layouts[key]["vb_w"] * layouts[key]["vb_h"]
        check(f"{name}, {view_name}: showing less crops the drawing (nothing shown is smallest; with primers, hiding them is smaller)",
              area("11") > area("00") and area("11") >= area("10") >= area("00") and area("11") >= area("01") >= area("00") and (not has_primers or area("11") > area("01") and area("10") > area("00")), {k: round(area(k)) for k in layouts})
        check(f"{name}, {view_name}: no labels, no label drawn; without primers no primer label; with both there is one for every primer",
              not layouts["00"]["labels"] and not layouts["10"]["labels"] and all(lab["kind"] != "primer" for lab in layouts["01"]["labels"])
              and (not has_primers or any(lab["kind"] == "primer" for lab in layouts["11"]["labels"])))
        check(f"{name}, {view_name}: a label belongs to an element of the map", all(lab["target"] in details for key in layouts for lab in layouts[key]["labels"]))
        check(f"{name}, {view_name}: the feature labels are the same in every layout that has labels",
              {lab["target"] for lab in layouts["11"]["labels"] if lab["kind"] == "feature"} == {lab["target"] for lab in layouts["01"]["labels"]})
        inside = True
        for key, layout in layouts.items():
            for lab in layout["labels"]:
                inside &= layout["vb_x"] <= lab["x"] <= layout["vb_x"] + layout["vb_w"] and layout["vb_y"] <= lab["y"] <= layout["vb_y"] + layout["vb_h"]
        check(f"{name}, {view_name}: every label sits inside the visible part of its layout", inside)
    # the ring is drawn larger when less is shown: the circular drawing is cropped to the ring plus what is shown outside it
    ring = circular["r_backbone"]
    check(f"{name}: with nothing outside the ring the ring is most of the drawing", circular["layouts"]["00"]["vb_w"] < circular["layouts"]["11"]["vb_w"] * 0.9 and circular["layouts"]["00"]["vb_w"] > 2 * ring)
    checked += 1
check("maps were checked", checked > 0, checked)
finish()
