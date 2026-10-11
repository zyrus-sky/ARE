"""Canvas engine (F3): every node family on real data, caching, partial runs, errors, cancellation, API."""

from __future__ import annotations

import json
import time

import pandas as pd
import pytest

from services.data import ingest
from services.data.catalog import Catalog
from services.flow import engine
from services.flow.core import REGISTRY


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    from services.data import api
    cat = Catalog(tmp_path / "datasets")
    monkeypatch.setattr(api, "_catalog", cat)
    monkeypatch.setattr(engine, "ROOT", tmp_path / "flow")
    csv = tmp_path / "sales.csv"
    rows = ["region,product,price,qty,day,lat,lon"]
    for d in range(1, 41):
        rows.append(f"{'North' if d % 2 else 'South'},{'A' if d % 3 else 'B'},{10 + d % 7},{d % 5 + 1},2026-01-{(d % 28) + 1:02d},{10 + d / 10},{70 + d / 10}")
    csv.write_text("\n".join(rows) + "\n", encoding="utf-8")
    [info] = ingest.import_file(cat, csv)
    other = tmp_path / "targets.csv"
    other.write_text("region,target\nNorth,100\nSouth,80\nWest,50\n", encoding="utf-8")
    [tinfo] = ingest.import_file(cat, other)
    return {"cat": cat, "sales": info.id, "targets": tinfo.id}


def n(id, type, **params):
    return {"id": id, "type": type, "data": {"params": params}}


def e(src, dst, sh=None, th=None):
    return {"source": src, "target": dst, "sourceHandle": sh, "targetHandle": th}


def run(graph, target=None, use_cache=True):
    return engine.execute(engine.Run(id="t", graph=graph, target=target), use_cache)


def table(r, node_id, port="out"):
    art = engine.load_output(r.states[node_id].key, port)
    return pd.read_parquet(art.path)


def test_transform_chain_join_and_aggregate(isolated):
    g = {"nodes": [n("src", "dataset_source", dataset=isolated["sales"]),
                   n("f", "filter_rows", conditions=[{"field": "qty", "op": "ge", "value": 2}]),
                   n("calc", "formula_column", name="revenue", expression="price * qty"),
                   n("agg", "aggregate", group_by=["region"], aggregations=[{"fn": "sum", "field": "revenue", "alias": "revenue"},
                                                                            {"fn": "count", "field": None, "alias": "orders"}]),
                   n("tgt", "dataset_source", dataset=isolated["targets"]),
                   n("j", "join", how="left", left_on=["region"], right_on=["region"]),
                   n("fm", "formula_column", name="vs_target", expression="round(revenue / target, 2)"),
                   n("s", "sort_rows", columns=["revenue"], descending=True)],
         "edges": [e("src", "f"), e("f", "calc"), e("calc", "agg"), e("agg", "j", "out", "left"), e("tgt", "j", "out", "right"),
                   e("j", "fm"), e("fm", "s")]}
    r = run(g)
    assert r.status == "done", {k: v.error for k, v in r.states.items() if v.error}
    out = table(r, "s")
    raw = pd.read_parquet(isolated["cat"].parquet_path(isolated["sales"]))
    raw = raw[raw.qty >= 2]
    expect = (raw.price * raw.qty).groupby(raw.region).sum()
    assert dict(zip(out.region, out.revenue)) == pytest.approx(expect.to_dict())
    assert list(out.columns) == ["region", "revenue", "orders", "target", "vs_target"]
    assert r.states["f"].queries and "WHERE" in r.states["f"].queries[0]


def test_cache_reuse_partial_runs_and_invalidation(isolated):
    g = {"nodes": [n("src", "dataset_source", dataset=isolated["sales"]), n("lim", "limit_rows", n=5),
                   n("sel", "select_columns", columns=["region", "price"])],
         "edges": [e("src", "lim"), e("lim", "sel")]}
    first = run(g)
    assert all(s.status == "done" for s in first.states.values())
    again = run(g)
    assert all(s.status == "cached" for s in again.states.values())
    g["nodes"][2]["data"]["params"]["columns"] = ["region"]
    third = run(g)
    assert [third.states[k].status for k in ("src", "lim", "sel")] == ["cached", "cached", "done"]
    partial = run(g, target="lim")
    assert set(partial.states) == {"src", "lim"}
    # refreshing the dataset changes its version and invalidates downstream caches
    info = isolated["cat"].get(isolated["sales"])
    isolated["cat"].put(info.model_copy(update={"updated_at": "2099-01-01T00:00:00+00:00"}))
    assert run(g).states["src"].status == "done"
    assert run(g, use_cache=False).states["sel"].status == "done"


def test_errors_skip_downstream_and_report_on_the_node(isolated):
    g = {"nodes": [n("src", "dataset_source", dataset=isolated["sales"]), n("bad", "select_columns", columns=["nope"]),
                   n("after", "limit_rows", n=1), n("ok", "describe")],
         "edges": [e("src", "bad"), e("bad", "after"), e("src", "ok")]}
    r = run(g)
    assert r.status == "error"
    assert r.states["bad"].status == "error" and "nope" in r.states["bad"].error
    assert r.states["after"].status == "skipped" and r.states["ok"].status == "done"
    missing = run({"nodes": [n("j", "join", left_on=["a"], right_on=["a"])], "edges": []})
    assert missing.states["j"].status == "error" and "connect" in missing.states["j"].error
    cyc = run({"nodes": [n("a", "limit_rows", n=1), n("b", "limit_rows", n=1)], "edges": [e("a", "b"), e("b", "a")]})
    assert cyc.status == "error" and "cycle" in cyc.states["__graph__"].error
    unknown = run({"nodes": [{"id": "x", "type": "teleport", "data": {}}], "edges": []})
    assert "teleport" in unknown.states["__graph__"].error


def test_statistics_and_machine_learning(isolated):
    src = n("src", "dataset_source", dataset=isolated["sales"])
    g = {"nodes": [src, n("d", "describe"), n("c", "correlation", columns=["price", "qty", "lat"]),
                   n("h", "hypothesis_test", test="welch_t_test", value="price", group="region"),
                   n("ols", "linear_regression", target="price", features=["qty", "region"]),
                   n("tm", "train_model", task="classification", algorithm="random_forest", target="region", features=["price", "qty", "lat"]),
                   n("pr", "predict"), n("cl", "clustering", columns=["price", "qty"], k=3), n("an", "anomaly_detection", columns=["price"], method="iqr"),
                   n("pc", "pca", columns=["price", "qty", "lat", "lon"], n=2), n("vc", "value_counts", columns=["region"]),
                   n("ts", "time_series", time="day", value="price", operation="rolling", frequency="D", window=3)],
         "edges": [e("src", x) for x in ("d", "c", "h", "ols", "tm", "cl", "an", "pc", "vc", "ts")] +
                  [e("tm", "pr", "model", "model"), e("src", "pr", "out", "in")]}
    r = run(g)
    assert r.status == "done", {k: v.error for k, v in r.states.items() if v.error}
    assert set(table(r, "d").column) >= {"price", "region"}
    assert len(table(r, "c")) == 9
    h = table(r, "h").iloc[0]
    assert 0 <= h.p_value <= 1 and isinstance(h.conclusion, str)
    assert "qty" in set(table(r, "ols", "coefficients").term)
    metrics = dict(zip(*table(r, "tm", "metrics")[["metric", "value"]].T.values))
    assert 0 <= metrics["accuracy"] <= 1 and metrics["test_rows"] == 10
    assert {"prediction", "p_North", "p_South"} <= set(table(r, "pr").columns)
    assert table(r, "cl").cluster.nunique() == 3 and len(table(r, "cl", "summary")) == 3
    assert "anomaly" in table(r, "an").columns
    assert table(r, "pc", "variance").explained_variance.sum() <= 1.0001
    assert table(r, "vc")["count"].sum() == 40
    assert "price_rolling_3" in table(r, "ts").columns


def test_text_simulation_chart_report_and_sql(isolated):
    g = {"nodes": [n("syn", "synthetic_data", rows=50, columns=[{"name": "id", "kind": "id"},
                                                                {"name": "note", "kind": "category", "values": ["solar panel output fell", "wind turbine output rose", "solar storage grew"]},
                                                                {"name": "score", "kind": "normal", "mean": 5, "sd": 1}]),
                   n("clean", "text_clean", column="note", stopwords=True), n("kw", "keywords", column="note", top=5),
                   n("tp", "topics", column="note", n_topics=2), n("mc", "monte_carlo", trials=2000, formula="price * volume - 9000",
                                                                    variables=[{"name": "price", "dist": "normal", "a": 10, "b": 1},
                                                                               {"name": "volume", "dist": "uniform", "a": 800, "b": 1200}]),
                   n("tsg", "time_series_generator", periods=30), n("plume", "gaussian_plume", lat=12.97, lon=77.59, x_max=2000, y_max=500, resolution=100),
                   n("ch", "chart", mark="bar", x="note", y=["score"], agg="avg"), n("sq", "sql_query", sql="SELECT note, count(*) AS n FROM input GROUP BY note ORDER BY n DESC"),
                   n("rep", "report", title="Findings", intro="Summary of the run.", headings="Chart\nCounts")],
         "edges": [e("syn", "clean"), e("syn", "kw"), e("syn", "tp"), e("syn", "ch"), e("syn", "sq"),
                   e("ch", "rep", "chart", "a"), e("sq", "rep", "out", "b")]}
    r = run(g)
    assert r.status == "done", {k: v.error for k, v in r.states.items() if v.error}
    assert "solar" in set(" ".join(table(r, "kw", "terms").term).split())
    assert table(r, "tp", "topics").shape[0] == 2
    summ = table(r, "mc", "summary").iloc[0]
    assert summ["trials"] == 2000 and summ["p5"] < summ["median"] < summ["p95"]
    plume = table(r, "plume")
    assert {"lat", "lon", "concentration_ug_m3"} <= set(plume.columns) and plume.concentration_ug_m3.max() > 0
    chart = engine.load_output(r.states["ch"].key, "chart").value
    assert chart["mark"] == "bar" and chart["result"]["rows"]
    rep = engine.load_output(r.states["rep"].key, "report").value
    assert [b["type"] for b in rep["blocks"]] == ["text", "heading", "chart", "heading", "table"]
    bad_sql = run({"nodes": [n("syn", "synthetic_data", rows=5, columns=[{"name": "id", "kind": "id"}]),
                             n("sq", "sql_query", sql="SELECT * FROM read_csv('C:/secret.csv')")], "edges": [e("syn", "sq")]})
    assert bad_sql.states["sq"].status == "error"


def test_side_effect_nodes_save_and_export(isolated, tmp_path):
    out_file = tmp_path / "exports" / "result.csv"
    g = {"nodes": [n("src", "dataset_source", dataset=isolated["sales"]), n("save", "save_dataset", name="Sales copy"),
                   n("exp", "export_file", path=str(out_file), format="csv")],
         "edges": [e("src", "save"), e("src", "exp")]}
    run(g)
    run(g)  # saving twice replaces, not duplicates
    copies = [d for d in isolated["cat"].list() if d.name == "Sales copy"]
    assert len(copies) == 1 and copies[0].row_count == 40 and copies[0].kind == "derived"
    assert out_file.read_text().splitlines()[0].startswith("region,product")


def test_export_without_a_path_keeps_the_file_for_download(isolated):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from services.flow.api import router
    g = {"nodes": [n("src", "dataset_source", dataset=isolated["sales"]), n("exp", "export_file", name="Sales: Q1/24", format="xlsx")],
         "edges": [e("src", "exp")]}
    st = run(g).states["exp"]
    assert st.status == "done", st.error
    f = st.outputs["file"]
    assert f["kind"] == "files" and f["value"]["files"] == ["Sales_Q1_24.xlsx"] and f["value"]["count"] == 1
    assert st.outputs["out"]["rows"] == 40                               # the table still flows on
    app = FastAPI()
    app.include_router(router)
    res = TestClient(app).get(f"/api/flow/outputs/{st.key}/file", params={"port": "file", "name": "Sales_Q1_24.xlsx"})
    assert res.status_code == 200 and res.content[:2] == b"PK" and "Sales_Q1_24.xlsx" in res.headers["content-disposition"]
    bad = run({"nodes": [n("src", "dataset_source", dataset=isolated["sales"]), n("exp", "export_file", path="relative/out.csv")],
               "edges": [e("src", "exp")]}).states["exp"]
    assert bad.status == "error" and "full path" in bad.error


def test_cancellation_stops_the_run(isolated):
    g = {"nodes": [n("syn", "synthetic_data", rows=10, columns=[{"name": "id", "kind": "id"}]), n("l", "limit_rows", n=1)],
         "edges": [e("syn", "l")]}
    r = engine.Run(id="c", graph=g, target=None)
    r.cancel.set()
    engine.execute(r)
    assert r.status == "cancelled" and all(s.status == "cancelled" for s in r.states.values())


def test_every_node_has_ports_params_and_a_category():
    assert len(REGISTRY) >= 40
    for spec in REGISTRY.values():
        meta = spec.meta()
        assert meta["label"] and meta["category"] and meta["description"]
        assert all(p["key"] for p in meta["params"])
        json.dumps(meta)


@pytest.fixture
def client(isolated):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from services.flow import api
    from services.flow.engine import ROOT
    api.PIPELINES = ROOT / "pipelines"
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


H = {"X-ARE-Client": "test"}


def test_api_run_preview_schema_save_pipeline_export(client, isolated):
    assert len(client.get("/api/flow/nodes").json()) >= 40
    g = {"nodes": [n("src", "dataset_source", dataset=isolated["sales"]), n("agg", "aggregate", group_by=["region"],
                                                                             aggregations=[{"fn": "avg", "field": "price", "alias": "avg_price"}])],
         "edges": [e("src", "agg")]}
    assert client.post("/api/flow/runs", json={"graph": g}).status_code == 403
    run_id = client.post("/api/flow/runs", json={"graph": g}, headers=H).json()["id"]
    for _ in range(100):
        state = client.get(f"/api/flow/runs/{run_id}").json()
        if state["status"] != "running":
            break
        time.sleep(0.05)
    assert state["status"] == "done"
    key = state["states"]["agg"]["key"]
    out = client.get(f"/api/flow/outputs/{key}?port=out").json()
    assert out["kind"] == "table" and {r["region"] for r in out["table"]["rows"]} == {"North", "South"}
    schema = client.post("/api/flow/schema", json={"graph": g, "node_id": "agg"}, headers=H).json()
    assert [c["name"] for c in schema["columns"]["in"]][:3] == ["region", "product", "price"]
    ds = client.post(f"/api/flow/outputs/{key}/save-dataset", json={"name": "Avg price"}, headers=H).json()
    assert ds["row_count"] == 2
    saved = client.post("/api/flow/pipelines", json={"name": "Demo", "graph": g}, headers=H).json()
    assert client.get("/api/flow/pipelines").json()[0]["nodes"] == 2
    assert client.get(f"/api/flow/pipelines/{saved['id']}").json()["graph"]["nodes"][1]["type"] == "aggregate"
    script = client.post("/api/flow/export", json={"graph": g, "name": "Demo", "run_id": run_id}).text
    assert "GRAPH = json.loads" in script and "-- node agg" in script
    compile(script, "export.py", "exec")
    assert client.delete(f"/api/flow/pipelines/{saved['id']}", headers=H).status_code == 200


def test_time_series_resample_decompose_and_forecast(isolated):
    g = {"nodes": [n("gen", "time_series_generator", periods=120, season=7, noise=0.5),
                   n("rs", "time_series", time="time", value="value", operation="resample", frequency="W", agg="mean"),
                   n("dc", "time_series", time="time", value="value", operation="decompose", window=7),
                   n("fc", "time_series", time="time", value="value", operation="forecast", window=7, horizon=14)],
         "edges": [e("gen", "rs"), e("gen", "dc"), e("gen", "fc")]}
    r = run(g)
    assert r.status == "done", {k: v.error for k, v in r.states.items() if v.error}
    assert list(table(r, "rs").columns) == ["time", "value"]
    assert {"trend", "seasonal", "residual"} <= set(table(r, "dc").columns)
    fc = table(r, "fc")
    assert (fc.kind == "forecast").sum() == 14 and fc[fc.kind == "forecast"].lower.notna().all()
