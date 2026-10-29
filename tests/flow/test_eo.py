"""Earth observation (services/flow/nodes_eo.py, implementation_plan.md §22.3): STAC scene search and previews, and the
connector that runs the search for an object from where it is. No network: the catalogue and downloads are faked."""

from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace

import pytest

from services.flow import engine, nodes_eo
from services.flow.core import NodeError
from services.objects import actions
from services.objects.store import ObjectStore, provenance


class FakeCatalogue:
    def __init__(self):
        self.asked = None

    def search(self, **kw):
        self.asked = kw
        asset = lambda href, **kw: SimpleNamespace(href=href, extra_fields=kw)  # noqa: E731
        scaled = {"raster:bands": [{"nodata": 0, "scale": 0.0001, "offset": -0.1}]}
        items = [SimpleNamespace(id=f"S2B_21MYS_202609{d:02d}", datetime=dt.datetime(2026, 9, d),
                                 properties={"datetime": f"2026-09-{d:02d}T14:00:00Z", "eo:cloud_cover": c, "platform": "sentinel-2b",
                                             "grid:code": "MGRS-21MYS", "proj:epsg": 32721},
                                 assets={"thumbnail": asset(f"https://sentinel-cogs.example/{d}/preview.jpg"),
                                         "red": asset(f"https://x/{d}/B04.tif", **scaled), "nir": asset(f"https://x/{d}/B08.tif", **scaled),
                                         "scl": asset(f"https://x/{d}/SCL.tif", **{"raster:bands": [{"nodata": 0}]})})
                 for d, c in ((22, 5.9), (12, 14.0))]
        return SimpleNamespace(items=lambda: iter(items))


def test_search_sends_only_the_point_and_dates():
    cat = FakeCatalogue()
    rows = nodes_eo.search(-3.47, -55.03, "2026-07-01", "2026-09-30", max_cloud=20, limit=5, client=cat)
    assert [r["scene"] for r in rows] == ["S2B_21MYS_20260922", "S2B_21MYS_20260912"]
    assert rows[0]["cloud_cover"] == 5.9 and rows[0]["preview"].endswith("/22/preview.jpg") and rows[0]["nir"].endswith("B08.tif")
    # how stored numbers become reflectance travels with the scene (the band files do not record it)
    assert json.loads(rows[0]["scaling"]) == {"red": [0.0001, -0.1], "nir": [0.0001, -0.1]}
    assert cat.asked["intersects"] == {"type": "Point", "coordinates": [-55.03, -3.47]} and cat.asked["datetime"] == "2026-07-01/2026-09-30"
    assert cat.asked["query"] == {"eo:cloud_cover": {"lt": 20.0}} and cat.asked["max_items"] == 5
    with pytest.raises(NodeError):
        nodes_eo.search(95, 0, "2026-01-01", "2026-02-01", client=cat)
    with pytest.raises(NodeError):
        nodes_eo.search(0, 0, "1 Jan 2026", "2026-02-01", client=cat)


def test_scenes_then_previews_on_the_canvas(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "ROOT", tmp_path / "flow")
    cat = FakeCatalogue()
    real = nodes_eo.search
    monkeypatch.setattr(nodes_eo, "search", lambda *args: real(*args, client=cat))

    class Resp:
        def __init__(self, url):
            self.status_code, self.content = 200, b"\xff\xd8JPEG" + url.encode()

    class Client:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url):
            return Resp(url)
    import httpx
    monkeypatch.setattr(httpx, "Client", Client)
    g = {"nodes": [{"id": "s", "type": "stac_search", "data": {"params": {"lat": -3.47, "lon": -55.03, "start": "2026-07-01", "end": "2026-09-30",
                                                                         "previews": 2}}},
                   {"id": "p", "type": "stac_previews", "data": {"params": {"limit": 1}}}],
         "edges": [{"source": "s", "target": "p", "sourceHandle": None, "targetHandle": None}]}
    run = engine.execute(engine.Run(id="eo", graph=g, target=None))
    assert run.states["s"].status == "done", run.states["s"].error
    assert run.states["s"].outputs["out"]["rows"] == 2
    assert run.states["s"].outputs["previews"]["value"]["count"] == 2           # the connector's own previews
    p = run.states["p"]
    assert p.status == "done", p.error
    assert p.outputs["out"]["value"]["files"] == ["S2B_21MYS_20260922.jpg"] and p.outputs["out"]["value"]["data_type"] == "Image2D"


def test_a_located_object_is_offered_the_scene_search_with_its_own_settings(tmp_path):
    st = ObjectStore(tmp_path / "objects")
    site = st.create("Site", "Tapajos", {"lat": -3.47, "lon": -55.03, "start": "2026-07-01"}, provenance("user"),
                     {"lat": "number", "lon": "number", "start": "date"})
    offered = actions.actions_for(site, nodes=[], converters=[])
    stac = next(a for a in offered if a["node"] == "stac_search")
    assert stac["kind"] == "connector" and stac["fills"] == {"lat": "lat", "lon": "lon", "start": "start"}
    g = actions.graph_for(site, stac, {"end": "2026-09-30"})
    assert g["nodes"][-1]["data"]["params"] == {"lat": -3.47, "lon": -55.03, "start": "2026-07-01", "end": "2026-09-30"}
    nowhere = st.create("Site", "Unplaced")
    assert not any(a["node"] == "stac_search" for a in actions.actions_for(nowhere, nodes=[], converters=[]))


# ─── Band maths over a site: real GeoTIFFs written here, read with rasterio as the Sentinel-2 files would be ───

LAT, LON = -3.47, -55.03
SCALE = [0.0001, -0.1]


def _scene(folder, name, nir_dn, cloud=False, nir_west=None):
    """A Sentinel-2-like scene around (LAT, LON): red and nir at 10 m and the scene classification at 20 m, in UTM
    21S. Reflectance = DN * 0.0001 - 0.1. ``nir_west`` gives the west half of the site its own nir; ``cloud`` puts a
    cloud (class 9) over the north-east quarter of the 1 km site."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import transform as to_crs
    (x,), (y,) = to_crs("EPSG:4326", "EPSG:32721", [LON], [LAT])
    x0, y0 = round(x) - 1000, round(y) + 1000            # a 2 km square, the point in the middle
    folder.mkdir(parents=True, exist_ok=True)

    def write(band, arr, res):
        path = folder / f"{name}_{band}.tif"
        with rasterio.open(path, "w", driver="GTiff", width=arr.shape[1], height=arr.shape[0], count=1, dtype=arr.dtype,
                           crs="EPSG:32721", transform=from_origin(x0, y0, res, res), nodata=0) as dst:
            dst.write(arr, 1)
        return str(path)
    red = np.full((200, 200), 1100, dtype="uint16")      # reflectance 0.01
    nir = np.full((200, 200), nir_dn, dtype="uint16")
    if nir_west is not None:
        nir[:, :100] = nir_west
    scl = np.full((100, 100), 4, dtype="uint8")          # vegetation
    if cloud:
        scl[25:50, 50:75] = 9                            # north-east quarter of the site (20 m pixels)
    return {"scene": name, "datetime": f"2026-0{name[-1]}-15T14:00:00Z", "cloud_cover": 3.0, "tile": "MGRS-21MYS",
            "lat": LAT, "lon": LON, "red": write("red", red, 10), "nir": write("nir", nir, 10), "scl": write("scl", scl, 20),
            "scaling": json.dumps({"red": SCALE, "nir": SCALE})}


def test_ndvi_over_the_site_masks_clouds_and_uses_the_scenes_scaling(tmp_path):
    import numpy as np
    row = _scene(tmp_path, "S2_7", 4100, cloud=True)      # nir 0.31, red 0.01: NDVI 0.30 / 0.32
    r = nodes_eo.read_index(row, "ndvi", 500)
    assert r["array"].shape == (100, 100) and r["pixel_m"] == 10.0 and str(r["crs"]) == "EPSG:32721"
    clear = np.isfinite(r["array"])
    assert np.allclose(r["array"][clear], 0.9375) and r["clear"] == pytest.approx(0.75) and r["notes"] == []
    # files already harmonised (red stored as 300 < 1000): the catalogue's offset would make it negative, so it is left out
    dark = _scene(tmp_path / "harmonised", "S2_9", 3000)
    import rasterio
    with rasterio.open(dark["red"], "r+") as f:
        f.write(np.full((200, 200), 300, dtype="uint16"), 1)
    h = nodes_eo.read_index(dark, "ndvi", 500)
    # both bands without the offset (nir stored as 3000 is above the shift, but the scene is harmonised as a whole)
    assert np.allclose(h["array"][np.isfinite(h["array"])], (0.3 - 0.03) / (0.3 + 0.03))
    assert h["notes"] == ["stored values already harmonised (red below the shift); the catalogue's offset not applied"]
    assert not clear[:50, 50:].any()                      # the cloudy quarter is masked
    raw = nodes_eo.read_index({**row, "scaling": "{}", "scl": None}, "ndvi", 500)
    assert np.allclose(raw["array"], (4100 - 1100) / (4100 + 1100)) and raw["clear"] == 1.0   # unscaled numbers differ
    with pytest.raises(NodeError, match="requester-pays"):
        nodes_eo.read_index({**row, "red": "s3://usgs-landsat/LC08_B4.TIF"}, "ndvi", 500)
    with pytest.raises(NodeError, match="band links"):
        nodes_eo.read_index({**row, "nir": None}, "ndvi", 500)


def test_index_series_and_change_over_a_site_on_the_canvas(tmp_path, monkeypatch):
    import pandas as pd
    import rasterio
    monkeypatch.setattr(engine, "ROOT", tmp_path / "flow")
    scenes = [_scene(tmp_path / "s2", "S2_6", 4100),                     # clear, healthy
              _scene(tmp_path / "s2", "S2_7", 4100, cloud=True),         # 75 % clear
              _scene(tmp_path / "s2", "S2_8", 4100, nir_west=1300)]      # the west half lost its vegetation
    asked = {}

    def fake_search(lat, lon, start, end, collection, max_cloud, limit):
        asked.update(lat=lat, lon=lon, collection=collection, limit=limit)
        return list(reversed(scenes))                                    # newest first, as Earth Search answers
    monkeypatch.setattr(nodes_eo, "search", fake_search)
    site = {"lat": LAT, "lon": LON, "start": "2026-06-01", "end": "2026-08-31"}
    g = {"nodes": [{"id": "i", "type": "eo_index", "data": {"params": {**site, "min_clear": 0.8}}},
                   {"id": "c", "type": "eo_change", "data": {"params": {**site, "threshold": 0.2}}}], "edges": []}
    run = engine.execute(engine.Run(id="eo-index", graph=g, target=None))
    i, c = run.states["i"], run.states["c"]
    assert i.status == "done", i.error
    assert asked["collection"] == "sentinel-2-l2a" and asked["lat"] == LAT
    df = pd.read_parquet(engine.load_output(i.key, "out").path)
    assert list(df["scene"]) == ["S2_6", "S2_7", "S2_8"]                   # oldest first
    assert df["mean"][0] == pytest.approx(0.9375) and df["mean"].isna()[1] and df["clear_share"][1] == 0.75  # below 0.8
    assert i.outputs["rasters"]["value"]["data_type"] == "Raster" and i.outputs["rasters"]["value"]["count"] == 2
    assert c.status == "done", c.error
    ch = pd.read_parquet(engine.load_output(c.key, "out").path).iloc[0]
    assert ch["before_scene"] == "S2_6" and ch["after_scene"] == "S2_8"
    # west half: nir 0.03, red 0.01 → NDVI 0.5; a fall of 0.4375 over half the 1 km site (50 ha)
    assert ch["fell_share"] == pytest.approx(0.5) and ch["fell_ha"] == pytest.approx(50.0) and ch["rose_share"] == 0
    assert ch["change_mean"] == pytest.approx(-0.21875, abs=1e-4) and ch["pixels_compared"] == 10_000
    assert sorted(c.outputs["rasters"]["value"]["files"]) == ["after_ndvi.tif", "before_ndvi.tif", "change_ndvi.tif"]
    with rasterio.open(f"{engine.load_output(c.key, 'rasters').path}/change_ndvi.tif") as f:
        assert f.crs.to_epsg() == 32721 and f.shape == (100, 100) and f.read(1)[50, 10] == pytest.approx(-0.4375)


def test_a_located_object_is_offered_band_maths_over_it(tmp_path):
    st = ObjectStore(tmp_path / "objects")
    site = st.create("Site", "Tapajos", {"lat": LAT, "lon": LON}, provenance("user"), {"lat": "number", "lon": "number"})
    offered = actions.actions_for(site, nodes=[], converters=[])
    assert [a["node"] for a in offered] == ["stac_search", "eo_index", "eo_change"]
    change = next(a for a in offered if a["node"] == "eo_change")
    g = actions.graph_for(site, change, {"start": "2025-06-01", "end": "2026-09-30"})
    assert g["nodes"][-1]["type"] == "eo_change" and g["nodes"][-1]["data"]["params"]["lat"] == LAT and g["edges"] == []
