"""Plugin knowledge banks (services/orchestrator/knowledge.py, implementation_plan.md §21.9): listed, searched, their
local files served only from inside the plugin, and placed on the workspace map."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.embeddings.workspace_map import collect_items
from services.orchestrator import knowledge


@pytest.fixture
def plugins(tmp_path, monkeypatch):
    root = tmp_path / "plugins"
    p = root / "eia"
    (p / "kb" / "refs").mkdir(parents=True)
    (p / "plugin.json").write_text(json.dumps({"id": "eia", "name": "EIA Environmental",
                                               "knowledge_bank": {"index": "kb/index.csv", "local_refs_dir": "kb/refs"}}), encoding="utf-8")
    (p / "kb" / "refs" / "primer.pdf").write_bytes(b"%PDF-1.4 primer")
    (tmp_path / "secret.txt").write_text("no", encoding="utf-8")
    (p / "kb" / "index.csv").write_text(
        "id,title,type,url_or_path,tags,description\n"
        "r1,EPA Guidelines,methodology,https://epa.gov/eia,eia;baseline,Thresholds for canopy disturbance.\n"
        "r2,Dispersion Primer,paper,refs/primer.pdf,pollution;simulation,Reference methodology.\n"
        "r3,Missing Atlas,dataset,refs/atlas.pdf,gis,Not shipped.\n"
        "r4,Escape,paper,../../../secret.txt,,Points outside the plugin.\n"
        ",No id,paper,https://x.org,,\n", encoding="utf-8")
    (root / "no-bank").mkdir()
    (root / "no-bank" / "plugin.json").write_text(json.dumps({"id": "no-bank"}), encoding="utf-8")
    monkeypatch.setattr(knowledge, "PLUGINS_DIR", root)
    return root


def test_banks_are_read_from_installed_plugins(plugins):
    refs = {r.id: r for r in knowledge.references(plugins)}
    assert set(refs) == {"eia:r1", "eia:r2", "eia:r3", "eia:r4"}
    assert refs["eia:r1"].url == "https://epa.gov/eia" and refs["eia:r1"].available and refs["eia:r1"].tags == ["eia", "baseline"]
    assert refs["eia:r2"].path == "refs/primer.pdf" and refs["eia:r2"].available and refs["eia:r2"].plugin_name == "EIA Environmental"
    assert refs["eia:r3"].path and not refs["eia:r3"].available
    assert refs["eia:r4"].path is None and not refs["eia:r4"].available          # outside the plugin: never a file
    assert knowledge.reference_file("eia:r2", plugins).read_bytes().startswith(b"%PDF")
    assert knowledge.reference_file("eia:r4", plugins) is None and knowledge.reference_file("eia:r3", plugins) is None


def test_api_lists_searches_and_serves_files(plugins):
    app = FastAPI()
    app.include_router(knowledge.router)
    c = TestClient(app)
    assert len(c.get("/api/knowledge").json()) == 4
    assert [r["id"] for r in c.get("/api/knowledge", params={"q": "canopy thresholds"}).json()] == ["eia:r1"]
    assert [r["id"] for r in c.get("/api/knowledge", params={"q": "simulation"}).json()] == ["eia:r2"]
    assert c.get("/api/knowledge", params={"plugin": "other"}).json() == []
    f = c.get("/api/knowledge/eia:r2/file")
    assert f.status_code == 200 and f.content.startswith(b"%PDF") and "primer.pdf" in f.headers["content-disposition"]
    assert c.get("/api/knowledge/eia:r4/file").status_code == 404
    assert c.get("/api/knowledge/eia:r1/file").status_code == 404                # a web address has no file here


def test_references_are_placed_on_the_map(plugins):
    items = collect_items([], [], None, knowledge.references(plugins))
    ref = next(i for i in items if i.ref == "eia:r2")
    assert ref.id == "reference:eia:r2" and ref.kind == "reference" and ref.sublabel == "paper · EIA Environmental"
    assert "Reference methodology" in ref.text and "pollution" in ref.text
