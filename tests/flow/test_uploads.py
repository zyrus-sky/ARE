"""Uploads for the file nodes (/api/flow/uploads): files land in data/flow/uploads/<id>/, a folder upload keeps its
subfolders without its top folder, names cannot escape the upload folder, the size limit holds, and the File folder
node reads what was uploaded."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.data import api as data_api
from services.flow import api as flow_api
from services.flow import engine

H = {"X-ARE-Client": "test"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "ROOT", tmp_path / "flow")
    app = FastAPI()
    app.include_router(flow_api.router)
    return TestClient(app)


def post(client, items, headers=H):
    files = [("files", (name, data)) for name, data, _ in items]
    paths = [("paths", (None, rel)) for _, _, rel in items]
    return client.post("/api/flow/uploads", files=files + paths, headers=headers)


def test_files_land_in_their_own_folder(client, tmp_path):
    r = post(client, [("a.png", b"aa", "a.png"), ("b.png", b"bbb", "b.png")])
    assert r.status_code == 200
    out = r.json()
    folder = Path(out["folder"])
    assert out["files"] == 2 and out["bytes"] == 5
    assert folder.parent == (tmp_path / "flow" / "uploads").resolve()
    assert sorted(p.name for p in folder.iterdir()) == ["a.png", "b.png"]


def test_folder_upload_keeps_subfolders_but_not_the_top_folder(client):
    r = post(client, [("1.dcm", b"x", "scan/series1/1.dcm"), ("2.dcm", b"y", "scan/series2/2.dcm")])
    folder = Path(r.json()["folder"])
    assert (folder / "series1" / "1.dcm").read_bytes() == b"x"
    assert (folder / "series2" / "2.dcm").read_bytes() == b"y"


def test_names_cannot_escape(client, tmp_path):
    r = post(client, [("evil.txt", b"no", "../../outside/evil.txt"), ("c.txt", b"c", "C:\\Windows\\c.txt")])
    assert r.status_code == 200
    folder = Path(r.json()["folder"])
    assert not (tmp_path / "outside").exists()
    written = sorted(str(p.relative_to(folder)).replace("\\", "/") for p in folder.rglob("*") if p.is_file())
    assert written == ["C_/Windows/c.txt", "outside/evil.txt"]


def test_size_limit_and_header(client, tmp_path, monkeypatch):
    monkeypatch.setattr(data_api, "MAX_UPLOAD_BYTES", 4)
    assert post(client, [("big.bin", b"12345", "big.bin")]).status_code == 413
    uploads = tmp_path / "flow" / "uploads"
    assert not uploads.exists() or not any(uploads.iterdir())             # a refused upload leaves nothing behind
    assert post(client, [("a.txt", b"a", "a.txt")], headers={}).status_code == 403


def test_the_file_folder_node_reads_the_upload(client):
    folder = post(client, [("p1.png", b"\x89PNG1", "imgs/p1.png"), ("p2.png", b"\x89PNG2", "imgs/p2.png")]).json()["folder"]
    graph = {"nodes": [{"id": "src", "type": "file_source", "data": {"params": {"folder": folder, "pattern": "*.png"}}}],
             "edges": []}
    run = engine.execute(engine.Run(id="t", graph=graph, target=None))
    st = run.states["src"]
    assert st.status == "done", st.error
    assert st.outputs["out"]["value"]["count"] == 2


def test_geo_outputs_list_tables_with_coordinates(client, tmp_path, monkeypatch):
    import pandas as pd
    from services.data import api as data_api
    from services.data import ingest
    from services.data.catalog import Catalog
    cat = Catalog(tmp_path / "datasets")
    monkeypatch.setattr(data_api, "_catalog", cat)
    csv = tmp_path / "sites.csv"
    pd.DataFrame({"site": ["a", "b"], "latitude": [10.0, 11.0], "longitude": [76.0, 77.0], "v": [1, 2]}).to_csv(csv, index=False)
    [info] = ingest.import_file(cat, csv)
    graph = {"nodes": [{"id": "src", "type": "dataset_source", "data": {"label": "Sites", "params": {"dataset": info.id}}},
                       {"id": "lim", "type": "limit_rows", "data": {"label": "First 1", "params": {"n": 1}}}],
             "edges": [{"source": "src", "target": "lim", "sourceHandle": None, "targetHandle": None}]}
    run = engine.register(graph)
    engine.execute(run)
    got = client.get("/api/flow/geo-outputs").json()
    labels = {g["label"]: g for g in got if g["run_id"] == run.id}          # other tests' runs are listed too
    assert set(labels) == {"Sites", "First 1"}
    assert labels["First 1"]["rows"] == 1 and labels["First 1"]["lat"] == "latitude" and labels["First 1"]["lon"] == "longitude"
