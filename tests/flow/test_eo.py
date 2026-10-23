"""Earth observation (services/flow/nodes_eo.py, implementation_plan.md §22.3): STAC scene search and previews, and the
connector that runs the search for an object from where it is. No network: the catalogue and downloads are faked."""

from __future__ import annotations

import datetime as dt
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
        asset = lambda href: SimpleNamespace(href=href)  # noqa: E731
        items = [SimpleNamespace(id=f"S2B_21MYS_202609{d:02d}", datetime=dt.datetime(2026, 9, d),
                                 properties={"datetime": f"2026-09-{d:02d}T14:00:00Z", "eo:cloud_cover": c, "platform": "sentinel-2b",
                                             "grid:code": "MGRS-21MYS", "proj:epsg": 32721},
                                 assets={"thumbnail": asset(f"https://sentinel-cogs.example/{d}/preview.jpg"), "red": asset(f"https://x/{d}/B04.tif"),
                                         "nir": asset(f"https://x/{d}/B08.tif")})
                 for d, c in ((22, 5.9), (12, 14.0))]
        return SimpleNamespace(items=lambda: iter(items))


def test_search_sends_only_the_point_and_dates():
    cat = FakeCatalogue()
    rows = nodes_eo.search(-3.47, -55.03, "2026-07-01", "2026-09-30", max_cloud=20, limit=5, client=cat)
    assert [r["scene"] for r in rows] == ["S2B_21MYS_20260922", "S2B_21MYS_20260912"]
    assert rows[0]["cloud_cover"] == 5.9 and rows[0]["preview"].endswith("/22/preview.jpg") and rows[0]["nir"].endswith("B08.tif")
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
