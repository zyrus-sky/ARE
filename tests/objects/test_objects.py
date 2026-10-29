"""Research objects (services/objects, implementation_plan.md §22.1): the store keeps every property's history and
provenance, links join objects, actions are matched by data type and their results come back with the run named."""

from __future__ import annotations

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.data import ingest
from services.data.catalog import Catalog
from services.flow import engine
from services.flow.core import REGISTRY, NodeSpec, Port
from services.objects import actions, store as store_mod
from services.objects import types as T
from services.objects.store import ObjectError, ObjectStore, provenance

H = {"X-ARE-Client": "test"}


@pytest.fixture
def world(tmp_path, monkeypatch):
    from services.data import api as data_api
    cat = Catalog(tmp_path / "datasets")
    monkeypatch.setattr(data_api, "_catalog", cat)
    monkeypatch.setattr(engine, "ROOT", tmp_path / "flow")
    st = ObjectStore(tmp_path / "objects")
    monkeypatch.setattr(store_mod, "_store", st)
    monkeypatch.setattr(actions, "FILES", tmp_path / "objects" / "files")
    csv = tmp_path / "sites.csv"
    pd.DataFrame({"site": ["Tapajos", "Salonga"], "latitude": [-3.1, -2.0], "longitude": [-55.0, 21.0], "loss": [4250, 1650]}).to_csv(csv, index=False)
    [info] = ingest.import_file(cat, csv)
    return st, cat, info, tmp_path


def double_tool():
    """A pack tool stand-in: a table in, the same table with a doubled column out."""
    def run(ctx, inputs, params):
        df = ctx.df(inputs["rows"])
        df["loss_x2"] = df["loss"] * 2
        return {"out": ctx.write_df(df)}
    return NodeSpec(id="tool:test.double", label="Double the loss", category="Test", description="doubles",
                    inputs=[Port("rows", "rows", "table", False, "Table")], outputs=[Port("out", "out", "table", False, "Table")],
                    params=[], run=run, badge={"trust": "tested"})


def test_properties_keep_their_history_and_provenance(world):
    st, *_ = world
    o = st.create("Site", "Tapajos", {"lat": -3.1}, provenance("user"), {"lat": "number"})
    st.set_property(o["id"], "lat", -3.12, provenance("import", source="survey"), "number")
    got = st.get(o["id"])
    assert got["properties"]["lat"]["value"] == -3.12 and got["properties"]["lat"]["versions"] == 2
    assert got["properties"]["lat"]["provenance"]["source"] == "survey"
    hist = st.history(o["id"], "lat")
    assert [h["value"] for h in hist] == [-3.12, -3.1] and hist[1]["provenance"]["kind"] == "user"
    with pytest.raises(ObjectError):
        st.set_property(o["id"], "bad<name>", 1, provenance("user"))
    with pytest.raises(ObjectError):
        st.create("Site", "   ")


def test_links_join_objects_and_deleting_removes_them(world):
    st, *_ = world
    a = st.create("Facility", "Mill")
    b = st.create("Organization", "Acme")
    ln = st.link("operated_by", a["id"], b["id"], provenance("user"))
    assert st.links(b["id"])[0]["id"] == ln["id"]
    with pytest.raises(ObjectError):
        st.link("Bad Type", a["id"], b["id"], provenance("user"))
    with pytest.raises(ObjectError):
        st.link("same", a["id"], a["id"], provenance("user"))
    assert st.delete(a["id"]) and st.links(b["id"]) == [] and st.get(a["id"]) is None


def test_property_types_say_what_they_can_feed():
    assert T.supplies("Volume") == ("files", "Volume") and T.supplies("Dataset") == ("table", None)
    assert T.supplies("number") is None and T.property_type("Site", "area") == "Geometry"
    assert T.property_type("Thing", "n", 3) == "number" and T.property_type("Thing", "u", "https://x.org") == "url"


def test_actions_match_by_data_type_directly_or_through_a_converter(world):
    st, *_ = world
    scan = st.create("Study", "CT 1", {"volumes": "/x/ct"}, provenance("user"), {"volumes": "Volume"})
    seg = NodeSpec(id="block:seg", label="Segmenter", category="Paper blocks", description="", run=lambda *a: {},
                   inputs=[Port("ct", "ct", "files", False, "Volume")], outputs=[Port("mask", "mask", "files", False, "LabelMap")],
                   params=[], badge={"trust": "example", "block_id": "seg"})
    photo = NodeSpec(id="block:photo", label="Photo tool", category="Paper blocks", description="", run=lambda *a: {},
                     inputs=[Port("img", "img", "files", False, "Image2D")], outputs=[], params=[], badge={"trust": "smoke"})
    got = actions.actions_for(scan, nodes=[seg, photo, double_tool()], converters=[])
    assert [a["node"] for a in got] == ["block:seg"] and got[0]["inputs"] == {"ct": {"property": "volumes"}}
    slices = {"node": "tool:core.slices", "label": "Volume to slices", "in_port": "in", "out_port": "out",
              "from": {"type": "files", "data_type": "Volume"}, "to": {"type": "files", "data_type": "Image2D"}}
    got = actions.actions_for(scan, nodes=[seg, photo], converters=[slices])
    assert [a["node"] for a in got] == ["block:seg", "block:photo"]               # best trusted first
    assert got[1]["inputs"]["img"]["converter"] == "tool:core.slices"
    g = actions.graph_for(scan, got[1], {"threshold": 3})
    assert g["nodes"][-1]["data"]["params"] == {"threshold": 3}
    assert [n["type"] for n in g["nodes"]] == ["file_source", "tool:core.slices", "block:photo"]
    assert g["nodes"][0]["data"]["params"] == {"folder": "/x/ct", "pattern": "*", "data_type": "Volume"}


def test_running_an_action_writes_its_result_back_with_the_run_named(world, monkeypatch):
    st, cat, info, _ = world
    monkeypatch.setitem(REGISTRY, "tool:test.double", double_tool())
    o = st.create("Dataset", "Sites", {"data": info.id}, provenance("user"), {"data": "Dataset"})
    offered = {a["node"]: a for a in actions.actions_for(o)}
    assert "tool:test.double" in offered and not any(a.get("converter") for x in offered.values() for a in x["inputs"].values())
    rid = actions.run_action(o["id"], "tool:test.double", st, wait=True)
    run = st.runs(o["id"])[0]
    assert run["id"] == rid and run["status"] == "done", run["error"]
    assert run["written"] == ["Double the loss · out"]
    prop = st.get(o["id"])["properties"]["Double the loss · out"]
    assert prop["type"] == "Dataset" and prop["provenance"]["kind"] == "block_run" and prop["provenance"]["run_id"] == run["run_id"]
    made = cat.get(prop["value"])
    assert made.kind == "derived" and made.row_count == 2 and "loss_x2" in [c.name for c in made.columns]


def test_api_objects_from_a_dataset_and_from_uploads(world, monkeypatch):
    from services.objects import api
    st, cat, info, tmp = world
    app = FastAPI()
    app.include_router(api.router)
    c = TestClient(app)
    made = c.post("/api/objects/from-dataset", json={"dataset_id": info.id, "type": "Site", "label_field": "site"}, headers=H).json()
    assert [o["label"] for o in made] == ["Tapajos", "Salonga"]
    tap = made[0]["properties"]
    assert tap["lat"]["value"] == -3.1 and tap["lon"]["value"] == -55.0 and tap["lat"]["type"] == "number"
    assert tap["loss"]["provenance"]["source"].endswith("row 1") and tap["lat"]["provenance"]["kind"] == "import"
    assert c.post("/api/objects/from-dataset", json={"dataset_id": info.id, "type": "Site", "rows": [9]}, headers=H).status_code == 400
    oid = made[0]["id"]
    c.patch(f"/api/objects/{oid}", json={"properties": {"lat": -3.0, "notes": "burn scars"}}, headers=H)
    d = c.get(f"/api/objects/{oid}").json()
    assert d["properties"]["lat"]["versions"] == 2 and d["properties"]["notes"]["provenance"]["kind"] == "user"
    assert [h["value"] for h in c.get(f"/api/objects/{oid}/history", params={"name": "lat"}).json()] == [-3.0, -3.1]
    org = c.post("/api/objects", json={"type": "Organization", "label": "WRI"}, headers=H).json()
    c.post(f"/api/objects/{oid}/links", json={"type": "monitored_by", "to": org["id"]}, headers=H)
    d = c.get(f"/api/objects/{oid}").json()
    assert d["links"][0]["other"]["label"] == "WRI" and d["links"][0]["direction"] == "out" and d["runs"] == []
    # placed, so the scene search and the band maths over it are offered
    assert [a["node"] for a in d["actions"]] == ["stac_search", "eo_index", "eo_change"]
    outside = tmp / "elsewhere"
    outside.mkdir()
    assert c.post("/api/objects/from-folder", json={"folder": str(outside), "type": "Study", "label": "s", "property": "volumes",
                                                    "data_type": "Volume"}, headers=H).status_code == 400
    up = engine.ROOT / "uploads" / "u1"
    up.mkdir(parents=True)
    (up / "ct.nii").write_bytes(b"\x00" * 10)
    s = c.post("/api/objects/from-folder", json={"folder": str(up), "type": "Study", "label": "CT", "property": "volumes",
                                                 "data_type": "Volume"}, headers=H).json()
    assert s["properties"]["volumes"]["type"] == "Volume" and s["properties"]["volumes"]["value"].endswith("volumes")
    assert c.post("/api/objects", json={"type": "Site", "label": "x"}).status_code == 403
    assert c.delete(f"/api/objects/{oid}", headers=H).json() == {"deleted": oid}


def test_files_are_served_only_from_the_objects_own_folder(world):
    from services.objects import api
    st, cat, info, tmp = world
    app = FastAPI()
    app.include_router(api.router)
    c = TestClient(app)
    up = engine.ROOT / "uploads" / "u2"
    (up / "series").mkdir(parents=True)
    (up / "series" / "ct.nii").write_bytes(b"NII" * 4)
    s = c.post("/api/objects/from-folder", json={"folder": str(up), "type": "Study", "label": "CT", "property": "volumes",
                                                 "data_type": "Volume"}, headers=H).json()
    assert c.get(f"/api/objects/{s['id']}/files/volumes").json() == [{"name": "series/ct.nii", "bytes": 12}]
    assert c.get(f"/api/objects/{s['id']}/files/volumes/series/ct.nii").content == b"NII" * 4
    assert c.get(f"/api/objects/{s['id']}/files/volumes/../../objects.db").status_code == 404
    outside = tmp / "secret"
    outside.mkdir()
    c.patch(f"/api/objects/{s['id']}", json={"properties": {"elsewhere": {"value": str(outside), "type": "Volume"}}}, headers=H)
    assert c.get(f"/api/objects/{s['id']}/files/elsewhere").status_code == 404


def test_files_can_be_added_to_an_existing_object(world):
    from services.objects import api
    st, *_ = world
    app = FastAPI()
    app.include_router(api.router)
    c = TestClient(app)
    s = st.create("Study", "CT")
    up = engine.ROOT / "uploads" / "u3"
    up.mkdir(parents=True)
    (up / "mask.nii").write_bytes(b"M")
    for _ in range(2):
        got = c.post("/api/objects/from-folder", json={"folder": str(up), "object_id": s["id"], "property": "masks",
                                                       "data_type": "LabelMap"}, headers=H).json()
    assert got["id"] == s["id"] and got["properties"]["masks"]["type"] == "LabelMap" and got["properties"]["masks"]["versions"] == 2
    assert c.get(f"/api/objects/{s['id']}/files/masks").json() == [{"name": "mask.nii", "bytes": 1}]


def test_change_rasters_are_described_and_coloured_for_the_globe(world, monkeypatch):
    import io

    import numpy as np
    from PIL import Image
    from rasterio.transform import from_origin

    from services.flow.nodes_eo import write_raster
    from services.objects import api
    st, *_ = world
    app = FastAPI()
    app.include_router(api.router)
    c = TestClient(app)
    s = st.create("Site", "Tapajos", {"lat": -3.47, "lon": -55.03})
    monkeypatch.setattr(api, "ROOT", world[3] / "objects")                  # where the API serves an object's files from
    folder = api.ROOT / "files" / s["id"] / "run1" / "rasters"
    folder.mkdir(parents=True)
    arr = np.full((4, 4), 0.8, dtype="float32")
    arr[0, 0] = np.nan                                       # a masked pixel
    r = {"array": arr, "crs": "EPSG:32721", "transform": from_origin(683000, 9616000, 10, 10)}
    write_raster(folder / "before_ndvi.tif", r, role="before", index="ndvi", scene="S2B_1", datetime="2026-08-03T14:03:28Z")
    write_raster(folder / "change_ndvi.tif", {**r, "array": arr - 1.2}, role="change", index="ndvi", scene="S2B_1 → S2B_2",
                 datetime="2026-08-03 → 2026-09-22")
    st.set_property(s["id"], "change rasters", str(folder), provenance("block_run", source="eo_change"), "Raster")
    got = {x["name"]: x for x in c.get(f"/api/objects/{s['id']}/rasters").json()}
    b, ch = got["before_ndvi.tif"], got["change_ndvi.tif"]
    assert b["role"] == "before" and b["datetime"].startswith("2026-08-03") and b["legend"]["min"] == 0.0 and b["clear"] == 0.938
    assert ch["role"] == "change" and ch["legend"]["min"] == -0.5 and ch["mean"] == -0.4
    (tl_lon, tl_lat), _, (br_lon, br_lat), _ = b["corners"]
    assert -55.5 < tl_lon < br_lon < -55.2 and -3.6 < br_lat < tl_lat < -3.3            # UTM 21S corners, in the Tapajos
    png = c.get(f"/api/objects/{s['id']}/raster/{'change rasters'}/before_ndvi.tif")
    img = np.asarray(Image.open(io.BytesIO(png.content)))
    assert png.headers["content-type"] == "image/png" and img.shape == (4, 4, 4)
    assert img[0, 0, 3] == 0 and img[1, 1, 3] == 255 and img[1, 1, 1] > img[1, 1, 0]   # masked clear; 0.8 is green
    assert c.get(f"/api/objects/{s['id']}/raster/{'change rasters'}/../../../objects.db").status_code in (400, 404)
