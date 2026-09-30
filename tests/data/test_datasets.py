"""Dataset service (F1): expression safety, ingest of every format, profile, queries, API."""

from __future__ import annotations

import json
import sqlite3
import time

import pytest

from services.common.are_types import Aggregate, CalculatedField, Filter, GroupBy, OrderBy, QuerySpec
from services.data import ingest, query
from services.data.catalog import Catalog
from services.data.expr import ExprError, compile_expr

COLS = {"price", "qty", "Unit Price", "country", "when"}


# ─── expressions ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("expr, sql", [
    ("price * qty", '("price" * "qty")'),
    ("[Unit Price] * 2", '("Unit Price" * 2)'),
    ("if(qty > 0, price / qty, null)", 'CASE WHEN ("qty" > 0) THEN ("price" / "qty") ELSE NULL END'),
    ("round(price)", 'round("price", 0)'),
    ("upper(country) in ('IN', 'US')", "(upper(\"country\") IN ('IN', 'US'))"),
    ("0 < price <= 10", '(("price" > 0) AND ("price" <= 10))'.replace('("price" > 0)', '(0 < "price")')),
    ("PRICE ** 2", 'power("price", 2)'),
    ("concat(country, ' – ', \"x'y\")", "concat(\"country\", ' – ', 'x''y')"),
    ("if(qty > 0, 'if(', 'b')", "CASE WHEN (\"qty\" > 0) THEN 'if(' ELSE 'b' END"),
    ("datediff('day', when, when)", "date_diff('day', \"when\", \"when\")"),
])
def test_expressions_compile(expr, sql):
    assert compile_expr(expr, COLS) == sql


@pytest.mark.parametrize("bad", [
    "__import__('os').system('x')", "price.__class__", "[price][0]", "lambda: 1", "open('x')",
    "price; DROP TABLE t", "missing_col + 1", "x = 1", "f'{price}'", "datediff('day; drop', when, when)",
    "price if", "", "a" * 3000,
])
def test_unsafe_or_invalid_expressions_are_rejected(bad):
    with pytest.raises(ExprError):
        compile_expr(bad, COLS)


def test_quotes_in_strings_and_names_cannot_escape():
    assert compile_expr("country == \"a') OR 1=1 --\"", COLS) == "(\"country\" = 'a'') OR 1=1 --')"
    assert compile_expr('[we"ird] + 1', {'we"ird'}) == '("we""ird" + 1)'


# ─── ingest + query ───────────────────────────────────────────────────────────

@pytest.fixture
def cat(tmp_path):
    return Catalog(tmp_path / "datasets")


def _csv(tmp_path, name="sales.csv"):
    p = tmp_path / name
    p.write_text("country,city,price,qty,day,lat,lon\n"
                 "IN,Delhi,10.5,3,2024-01-05,28.6,77.2\nIN,Pune,4,10,2024-02-01,18.5,73.8\n"
                 "US,Austin,20,1,2024-01-20,30.3,-97.7\nUS,Boise,,2,2024-03-02,43.6,-116.2\n", encoding="utf-8")
    return p


def test_csv_ingest_profile_and_geo(cat, tmp_path):
    [info] = ingest.import_file(cat, _csv(tmp_path))
    assert info.row_count == 4 and info.format == "csv" and info.kind == "file"
    types = {c.name: c.type for c in info.columns}
    assert types["price"] == "DOUBLE" and types["qty"] == "BIGINT" and types["day"] == "DATE"
    prof = {p.name: p for p in info.profile}
    assert prof["price"].nulls == 1 and prof["price"].max == 20 and prof["country"].top[0][1] == 2
    assert info.geo and (info.geo.lat, info.geo.lon) == ("lat", "lon")
    assert cat.parquet_path(info.id).is_file()


def test_query_groups_filters_calculated_fields(cat, tmp_path):
    [info] = ingest.import_file(cat, _csv(tmp_path))
    spec = QuerySpec(dataset_id=info.id, calculated=[CalculatedField(name="revenue", expr="coalesce(price, 0) * qty")],
                     filters=[Filter(field="qty", op="ge", value=1)], group_by=[GroupBy(field="country")],
                     aggregates=[Aggregate(fn="sum", field="revenue", alias="revenue"), Aggregate(fn="count")],
                     order_by=[OrderBy(field="revenue", desc=True)], count_total=True)
    r = query.run_query(spec, info, cat.parquet_path(info.id))
    assert r.rows == [{"country": "IN", "revenue": 71.5, "count": 2}, {"country": "US", "revenue": 20.0, "count": 2}]
    assert r.total == 2 and not r.truncated and "GROUP BY" in r.sql
    monthly = query.run_query(QuerySpec(dataset_id=info.id, group_by=[GroupBy(field="day", date_part="month")],
                                        aggregates=[Aggregate(fn="count")]), info, cat.parquet_path(info.id))
    assert [row["count"] for row in monthly.rows] == [2, 1, 1]


def test_query_values_are_parameters_and_fields_are_checked(cat, tmp_path):
    [info] = ingest.import_file(cat, _csv(tmp_path))
    pq = cat.parquet_path(info.id)
    r = query.run_query(QuerySpec(dataset_id=info.id, select=["city"],
                                  filters=[Filter(field="country", op="eq", value="IN' OR '1'='1")]), info, pq)
    assert r.rows == []
    with pytest.raises(query.QueryError):
        query.run_query(QuerySpec(dataset_id=info.id, select=["nope"]), info, pq)
    with pytest.raises(query.QueryError):
        query.run_query(QuerySpec(dataset_id=info.id, filters=[Filter(field="1; DROP", op="eq", value=1)]), info, pq)
    paged = query.run_query(QuerySpec(dataset_id=info.id, select=["city"], limit=2, offset=1,
                                      order_by=[OrderBy(field="city")]), info, pq)
    assert [x["city"] for x in paged.rows] == ["Boise", "Delhi"] and paged.truncated


def test_other_formats(cat, tmp_path):
    import pandas as pd
    (tmp_path / "a.tsv").write_text("x\ty\n1\tq\n2\tr\n", encoding="utf-8")
    (tmp_path / "b.jsonl").write_text('{"x": 1}\n{"x": 2}\n', encoding="utf-8")
    pd.DataFrame({"x": [1, 2, 3]}).to_parquet(tmp_path / "c.parquet")
    with pd.ExcelWriter(tmp_path / "d.xlsx") as w:
        pd.DataFrame({"x": [1]}).to_excel(w, sheet_name="one", index=False)
        pd.DataFrame({"y": ["a", "b"]}).to_excel(w, sheet_name="two", index=False)
    gj = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "sq"}, "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2]]]}}]}
    (tmp_path / "e.geojson").write_text(json.dumps(gj), encoding="utf-8")
    (tmp_path / "f.csv").write_bytes("name,v\nJos\xe9,1\n".encode("latin-1"))
    got = {p: ingest.import_file(cat, tmp_path / p) for p in ("a.tsv", "b.jsonl", "c.parquet", "d.xlsx", "e.geojson", "f.csv")}
    assert got["a.tsv"][0].row_count == 2 and got["b.jsonl"][0].row_count == 2 and got["c.parquet"][0].row_count == 3
    assert sorted(i.name for i in got["d.xlsx"]) == ["d — one", "d — two"]
    geo = got["e.geojson"][0]
    assert geo.geo and geo.geo.geometry == "geometry" and geo.profile
    assert got["f.csv"][0].row_count == 1
    with pytest.raises(ingest.IngestError):
        ingest.import_file(cat, tmp_path / "missing.csv")
    (tmp_path / "x.exe").write_text("no")
    with pytest.raises(ingest.IngestError):
        ingest.import_file(cat, tmp_path / "x.exe")


def test_database_import_is_read_only_and_select_only(cat, tmp_path):
    db = tmp_path / "shop.sqlite"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE orders (id INTEGER, total REAL)")
        c.executemany("INSERT INTO orders VALUES (?, ?)", [(1, 9.5), (2, 3.0)])
    assert ingest.db_tables(str(db)) == ["orders"]
    [info] = ingest.import_database(cat, str(db), table="orders")
    assert info.row_count == 2 and info.kind == "database"
    [q] = ingest.import_database(cat, str(db), query="SELECT id FROM orders WHERE total > 5")
    assert q.row_count == 1
    with pytest.raises(ingest.IngestError):
        ingest.import_database(cat, str(db), query="DELETE FROM orders")
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT count(*) FROM orders").fetchone()[0] == 2
    assert ingest.redact("postgresql://u:secret@h/db") == "postgresql://u:***@h/db"


def test_refresh_and_delete(cat, tmp_path):
    p = _csv(tmp_path)
    [info] = ingest.import_file(cat, p)
    p.write_text("country,price\nFR,1\n", encoding="utf-8")
    again = ingest.refresh(cat, info)
    assert again.id == info.id and again.row_count == 1 and again.created_at == info.created_at
    assert cat.delete(info.id) and not cat.dir_for(info.id).exists() and cat.get(info.id) is None
    assert cat.get("../etc") is None


def test_million_rows_group_by_is_fast(cat, tmp_path):
    from services.data import engine
    big = tmp_path / "big.parquet"
    con = engine.connect()
    con.execute(f"COPY (SELECT i % 50 AS grp, random() * 100 AS v FROM range(1000000) t(i)) TO '{big.as_posix()}' (FORMAT parquet)")
    con.close()
    [info] = ingest.import_file(cat, big)
    t0 = time.perf_counter()
    r = query.run_query(QuerySpec(dataset_id=info.id, group_by=[GroupBy(field="grp")],
                                  aggregates=[Aggregate(fn="avg", field="v")]), info, cat.parquet_path(info.id))
    assert len(r.rows) == 50 and time.perf_counter() - t0 < 2.0


# ─── API ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from services.data import api
    monkeypatch.setattr(api, "_catalog", Catalog(tmp_path / "datasets"))
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


H = {"X-ARE-Client": "test"}


def test_api_round_trip(client, tmp_path):
    p = _csv(tmp_path)
    r = client.post("/api/datasets/upload", files={"files": ("sales.csv", p.read_bytes(), "text/csv")}, headers=H)
    assert r.status_code == 200, r.text
    ds = r.json()["datasets"][0]
    assert client.get("/api/datasets").json()[0]["profile"] is None  # list is light
    assert client.get(f"/api/datasets/{ds['id']}").json()["profile"]
    prev = client.get(f"/api/datasets/{ds['id']}/preview?limit=2").json()
    assert len(prev["rows"]) == 2 and prev["truncated"]
    q = client.post("/api/query", json={"dataset_id": ds["id"], "group_by": [{"field": "country"}],
                                        "aggregates": [{"fn": "avg", "field": "price", "alias": "avg_price"}]}).json()
    assert {row["country"] for row in q["rows"]} == {"IN", "US"}
    assert client.post("/api/query/check-expr", json={"dataset_id": ds["id"], "expr": "price * 2"}).json() == \
        {"ok": True, "type": "DOUBLE", "role": "measure"}
    assert client.post("/api/query/check-expr", json={"dataset_id": ds["id"], "expr": "nope + 1"}).json()["ok"] is False
    csv_text = client.get(f"/api/datasets/{ds['id']}/export?format=csv").text
    assert csv_text.splitlines()[0].startswith("country,city,price")
    assert client.patch(f"/api/datasets/{ds['id']}", json={"name": "Sales"}, headers=H).json()["name"] == "Sales"
    assert client.delete(f"/api/datasets/{ds['id']}", headers=H).status_code == 200
    assert client.get(f"/api/datasets/{ds['id']}").status_code == 404


def test_api_mutations_need_client_header(client, tmp_path):
    assert client.post("/api/datasets/import", json={"kind": "file", "path": str(_csv(tmp_path))}).status_code == 403
    assert client.post("/api/datasets/samples").status_code == 403
    r = client.post("/api/datasets/import", json={"kind": "file", "path": str(_csv(tmp_path))}, headers=H)
    assert r.status_code == 200 and r.json()["datasets"][0]["row_count"] == 4
    assert client.post("/api/datasets/import", json={"kind": "url", "url": "file:///etc/passwd"}, headers=H).status_code == 400


def test_legacy_routes_use_the_catalog_and_never_invent_rows(client, tmp_path):
    r = client.post("/api/datasets/import", json={"kind": "file", "path": str(_csv(tmp_path))}, headers=H)
    ds = r.json()["datasets"][0]
    assert client.get("/api/data/nonexistent").status_code == 404
    listed = client.get("/api/data/datasets").json()["datasets"]
    assert listed[0]["id"] == ds["id"] and listed[0]["rowCount"] == 4
    rows = client.get(f"/api/data/{ds['id']}").json()
    assert rows["rowCount"] == 4 and {"name": "price", "type": "number"} in rows["columns"]
    by_name = client.get("/api/data/sales").json()
    assert by_name["ref"] == ds["id"]
    saved = client.post(f"/api/data/{ds['id']}/save", headers=H,
                        json={"columns": ["country", "price"], "rows": [["IN", "5"], ["US", 7]]}).json()
    assert saved["rowCount"] == 2
    after = client.get(f"/api/data/{ds['id']}").json()
    assert after["rows"] == [{"country": "IN", "price": 5}, {"country": "US", "price": 7}]
    assert client.post(f"/api/data/{ds['id']}/save", json={"columns": ["a"], "rows": []}).status_code == 403


def test_preview_keeps_the_file_column_order(cat, tmp_path):
    [info] = ingest.import_file(cat, _csv(tmp_path))
    r = query.preview(info, cat.parquet_path(info.id))
    assert [c.name for c in r.columns] == ["country", "city", "price", "qty", "day", "lat", "lon"]


def test_uploaded_database_becomes_one_dataset_per_table(client, tmp_path):
    import sqlite3
    db = tmp_path / "clinic.sqlite"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE patients (id INTEGER, age INTEGER)")
        c.executemany("INSERT INTO patients VALUES (?, ?)", [(1, 40), (2, 51), (3, 63)])
        c.execute("CREATE TABLE visits (patient INTEGER, day TEXT)")
        c.execute("INSERT INTO visits VALUES (1, '2026-10-01')")
    r = client.post("/api/datasets/upload", files={"files": ("clinic.sqlite", db.read_bytes(), "application/octet-stream")},
                    headers=H)
    assert r.status_code == 200, r.text
    got = {d["name"]: d for d in r.json()["datasets"]}
    assert set(got) == {"clinic — patients", "clinic — visits"}
    assert got["clinic — patients"]["row_count"] == 3
    assert got["clinic — patients"]["source"]["kind"] == "upload" and got["clinic — patients"]["source"]["database"] is None
    refresh = client.post(f"/api/datasets/{got['clinic — visits']['id']}/refresh", headers=H)
    assert refresh.status_code == 400 and "no longer available" in refresh.json()["detail"]
