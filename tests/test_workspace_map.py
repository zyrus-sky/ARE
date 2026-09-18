"""Workspace map (implementation_plan.md §20): items from the workspace, vectors cached by text, edges above the
threshold with the words they share, neighbours, the global switch, left-out items, and the /api/map routes."""

from __future__ import annotations

import hashlib
import json
import re
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.data import ingest
from services.data.catalog import Catalog
from services.embeddings import map_api, workspace_map
from services.embeddings.store import VectorStore
from services.embeddings.workspace_map import Item, WorkspaceMap, collect_items

H = {"X-ARE-Client": "test"}


def fake_embed(text: str):
    """Bag of words hashed into 384 dimensions: texts sharing words point the same way."""
    vec = [0.0] * 384
    for w in re.findall(r"[a-z]{3,}", text.lower()):
        vec[int(hashlib.md5(w.encode()).hexdigest(), 16) % 384] += 1.0
    return vec, text[:40]


class FakeProjector:
    def __init__(self, similarity_threshold=0.5):
        self.threshold = similarity_threshold

    def project_nodes(self, nodes):
        return {"coordinates": {n["id"]: {"x": float(k * 10), "y": float(k)} for k, n in enumerate(nodes) if not n.get("skipped")},
                "edges": []}


def items_fixture():
    return [
        Item("dataset:aq1", "dataset", "aq1", "Delhi air quality", "", "Delhi air quality daily PM2.5 pollution readings by station"),
        Item("dataset:aq2", "dataset", "aq2", "Mumbai air quality", "", "Mumbai air quality daily PM2.5 pollution readings by ward"),
        Item("paper:p1", "paper", "p1", "Burnout in nurses", "", "Burnout interviews with hospital nurses thematic analysis"),
    ]


@pytest.fixture
def wmap(tmp_path):
    items = items_fixture()
    calls: list[str] = []

    def embed(text):
        calls.append(text)
        return fake_embed(text)

    m = WorkspaceMap(root=tmp_path / "map", store=VectorStore(tmp_path / "lancedb"), embed=embed,
                     backend=lambda: "fake", sources=lambda: items, projector=FakeProjector)
    return SimpleNamespace(map=m, items=items, calls=calls)


def test_vectors_are_cached_until_the_text_changes(wmap):
    wmap.map.build()
    assert len(wmap.calls) == 3
    wmap.map.build()
    assert len(wmap.calls) == 3                        # all from the store
    wmap.items[2].text += " workload"
    wmap.map.build()
    assert wmap.calls[3:] == [wmap.items[2].text]      # only the changed item


def test_edges_neighbours_and_threshold(wmap):
    out = wmap.map.build(0.5)
    assert out["backend"] == "fake" and out["enabled"]
    assert [(e["from"], e["to"]) for e in out["edges"]] == [("dataset:aq1", "dataset:aq2")]
    edge = out["edges"][0]
    assert edge["similarity"] > 0.5 and edge["terms"]
    assert edge["terms"][:2] == ["daily", "pm2"] or set(edge["terms"]) <= {"air", "quality", "daily", "pm2", "pollution", "readings"}
    near = out["neighbours"]["dataset:aq1"]
    assert near[0]["id"] == "dataset:aq2" and near[0]["similarity"] >= near[-1]["similarity"]
    assert {i["id"]: (i["x"], i["y"]) for i in out["items"]}["dataset:aq2"] == (10.0, 1.0)
    assert len(wmap.map.build(0.0)["edges"]) == 3
    assert wmap.map.build(7)["threshold"] == 1.0       # clamped


def test_left_out_items_keep_no_vector(wmap):
    wmap.map.build()
    wmap.map.set_skipped("dataset:aq2", True)
    assert "dataset:aq2" not in {r["id"] for r in wmap.map.store.get_all(workspace_map.NAMESPACE)}
    out = wmap.map.build(0.0)
    by_id = {i["id"]: i for i in out["items"]}
    assert by_id["dataset:aq2"]["skipped"] and "dataset:aq2" not in out["neighbours"]
    assert all("dataset:aq2" not in (e["from"], e["to"]) for e in out["edges"])
    assert len(wmap.calls) == 3                        # leaving out embeds nothing
    wmap.map.set_skipped("dataset:aq2", False)
    wmap.map.build()
    assert len(wmap.calls) == 4                        # included again: embedded again


def test_switched_off_embeds_nothing(wmap):
    wmap.map.set_enabled(False)
    out = wmap.map.build()
    assert not out["enabled"] and out["edges"] == [] and wmap.calls == []
    assert len({(i["x"], i["y"]) for i in out["items"]}) == 3
    assert json.loads((wmap.map.root / "config.json").read_text())["auto_embed_enabled"] is False


def test_collect_items_from_the_workspace(tmp_path):
    cat = Catalog(tmp_path / "datasets")
    csv = tmp_path / "air.csv"
    csv.write_text("city,pm25\nDelhi,120\nMumbai,60\n", encoding="utf-8")
    [ds] = ingest.import_file(cat, csv)

    def job(jid, title):
        paper = SimpleNamespace(title=title, abstract="About PM2.5.", authors=["Asha Rao", "Ben Li"], year=2024)
        card = SimpleNamespace(task=SimpleNamespace(value=None, unverified_value="estimate exposure"))
        return SimpleNamespace(id=jid, readiness=SimpleNamespace(paper=paper), method_card=card)

    jobs = [job("new", "Exposure to PM2.5"), job("old", "exposure to pm2.5"), SimpleNamespace(id="x", readiness=None, method_card=None)]
    pipes = tmp_path / "pipelines"
    pipes.mkdir()
    (pipes / "p1.json").write_text(json.dumps({"id": "p1", "name": "City means", "graph": {"nodes": [
        {"type": "dataset_source", "data": {"label": "Data", "params": {"dataset": ds.id}}},
        {"type": "aggregate", "data": {"label": "Mean by city"}}]}}), encoding="utf-8")
    (pipes / "broken.json").write_text("{", encoding="utf-8")

    items = collect_items(cat.list(), jobs, pipes)
    by_kind = {it.kind: it for it in items}
    assert [it.kind for it in items] == ["dataset", "paper", "pipeline"]     # one paper per title, the newest
    assert by_kind["dataset"].id == f"dataset:{ds.id}" and "pm25" in by_kind["dataset"].text
    assert by_kind["paper"].ref == "new" and by_kind["paper"].sublabel == "Rao et al. · 2024"
    assert "estimate exposure" in by_kind["paper"].text
    assert by_kind["pipeline"].sublabel == "2 nodes" and ds.name in by_kind["pipeline"].text


def test_api(wmap, monkeypatch):
    monkeypatch.setattr(workspace_map, "_map", wmap.map)
    app = FastAPI()
    app.include_router(map_api.router)
    c = TestClient(app)
    out = c.get("/api/map?threshold=0.4").json()
    assert out["threshold"] == 0.4 and len(out["items"]) == 3
    assert c.post("/api/map/settings", json={"enabled": False}).status_code == 403
    assert c.post("/api/map/settings", json={"enabled": False}, headers=H).json() == {"enabled": False}
    assert c.post("/api/map/items/paper:p1/skip", json={"skip": True}, headers=H).json()["skipped"] is True
    assert "paper:p1" in wmap.map.skipped()
    assert c.post("/api/map/items/secret:p1/skip", json={"skip": True}, headers=H).status_code == 400
    assert c.post("/api/map/items/paper:a'b/skip", json={"skip": True}, headers=H).status_code == 400
