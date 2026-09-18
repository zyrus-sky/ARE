"""User templates (implementation_plan.md §16): inputs inferred from a pipeline, saved and listed next to pack
templates, filled like them, and deleted; pack templates cannot be deleted."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import services.flow.api  # noqa: F401  (registers the built-in nodes)
from services.packs import user_templates

H = {"X-ARE-Client": "test"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(user_templates, "ROOT", tmp_path / "templates")


def graph():
    return {"nodes": [
        {"id": "src", "type": "dataset_source", "position": {"x": 0, "y": 0}, "data": {"label": "Sales", "params": {"dataset": "ds1"}}},
        {"id": "agg", "type": "aggregate", "position": {"x": 300, "y": 0},
         "data": {"label": "By region", "params": {"group_by": ["region"], "aggregations": [{"fn": "sum", "field": "qty", "alias": "units"}]}}},
        {"id": "chart", "type": "chart", "position": {"x": 600, "y": 0}, "data": {"label": "Chart", "params": {"mark": "bar", "x": "region", "y": ["units"]}}},
    ], "edges": [
        {"id": "e1", "source": "src", "sourceHandle": "out", "target": "agg", "targetHandle": "in"},
        {"id": "e2", "source": "agg", "sourceHandle": "out", "target": "chart", "targetHandle": "in"},
    ]}


def test_inputs_are_inferred_from_the_pipeline():
    inputs = {i["key"]: i for i in user_templates.infer_inputs(graph())}
    ds = inputs["dataset"]
    assert ds["kind"] == "dataset" and ds["use"] and ds["default"] == "ds1"
    assert ds["targets"] == [{"node": "src", "param": "dataset", "as_list": False}]
    group = inputs["agg_group_by"]
    assert group["kind"] == "columns" and group["use"] and group["from_input"] == "dataset" and group["default"] == ["region"]
    x = inputs["chart_x"]
    assert x["kind"] == "column" and x["from_input"] == "dataset" and x["use"]
    assert all(not i["use"] for i in inputs.values() if i["kind"] in ("number", "select", "text"))
    assert any(i["kind"] == "select" and i["choices"] for i in inputs.values())


def test_save_list_get_and_delete():
    chosen = [i for i in user_templates.infer_inputs(graph()) if i["use"]]
    t = user_templates.save("Units by region", "Sums units per region.", "", graph(), chosen, ["chart"])
    assert t.id == "my.units_by_region" and t.category == "My templates" and t.answer == ["chart"]
    assert [i.key for i in t.inputs] == [i["key"] for i in chosen]
    again = user_templates.save("Units by region", "", "Sales", graph(), chosen)
    assert again.id == "my.units_by_region_2"          # a new template never overwrites another
    assert [x.id for x in user_templates.list_all()] == ["my.units_by_region", "my.units_by_region_2"]
    assert user_templates.get("my.units_by_region").graph["nodes"][1]["data"]["label"] == "By region"
    assert user_templates.delete("my.units_by_region_2") and not user_templates.get("my.units_by_region_2")
    assert not user_templates.delete("medical.km") and not user_templates.delete("my.../x")


def test_invalid_templates_are_refused():
    with pytest.raises(ValueError, match="name"):
        user_templates.save(" ", "", "", graph(), [])
    with pytest.raises(ValueError, match="empty"):
        user_templates.save("x", "", "", {"nodes": [], "edges": []}, [])
    bad = [{"key": "k", "label": "K", "kind": "number", "targets": [{"node": "agg", "param": "nope"}]}]
    with pytest.raises(ValueError, match="does not have"):
        user_templates.save("x", "", "", graph(), bad)
    g = graph()
    g["nodes"][0]["type"] = "no_such_node"
    with pytest.raises(ValueError, match="unknown node type"):
        user_templates.save("x", "", "", g, [])


def test_api_lists_mine_first_and_protects_pack_templates():
    from services.packs import api
    app = FastAPI()
    app.include_router(api.router)
    client = TestClient(app)
    inferred = client.post("/api/templates/infer", json={"graph": graph()}).json()
    chosen = [i for i in inferred if i["use"]]
    body = {"name": "Units by region", "graph": graph(), "inputs": chosen, "answer": ["chart"]}
    assert client.post("/api/templates", json=body).status_code == 403
    r = client.post("/api/templates", json=body, headers=H)
    assert r.status_code == 201 and r.json()["editable"] and r.json()["pack"] == "my"
    listed = client.get("/api/templates").json()
    assert listed[0]["id"] == "my.units_by_region" and listed[0]["pack_name"] == "My templates" and listed[0]["nodes"] == 3
    assert all(not t["editable"] for t in listed[1:])
    assert client.get("/api/templates/my.units_by_region").json()["graph"]["edges"][0]["source"] == "src"
    assert client.post("/api/templates", json={**body, "name": ""}, headers=H).status_code == 400
    pack_id = next((t["id"] for t in listed if not t["editable"]), "medical.x")
    assert client.delete(f"/api/templates/{pack_id}", headers=H).status_code == 400
    assert client.delete("/api/templates/my.units_by_region", headers=H).json() == {"deleted": "my.units_by_region"}
    assert client.delete("/api/templates/my.units_by_region", headers=H).status_code == 404
