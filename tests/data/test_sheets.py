"""Sheets and dashboards (F2): shelf → query translation, automatic chart choice, storage, API."""

from __future__ import annotations

import pytest
from test_datasets import H, _csv  # noqa: F401 — shared fixtures/helpers

from services.common.are_types import Filter, OrderBy, SheetSpec, ShelfField
from services.data import ingest
from services.data.catalog import Catalog
from services.data.sheets import RECORDS, SheetError, WorkbookStore, compile_sheet, run_sheet, suggest_sheet


@pytest.fixture
def sales(tmp_path):
    cat = Catalog(tmp_path / "datasets")
    [info] = ingest.import_file(cat, _csv(tmp_path))
    return cat, info


def _run(cat, info, **kw):
    return run_sheet(SheetSpec(dataset_id=info.id, **kw), info, cat.parquet_path(info.id))


def test_dimension_and_measure_make_a_bar_chart(sales):
    cat, info = sales
    r = _run(cat, info, columns=[ShelfField(field="country")], rows=[ShelfField(field="qty", agg="sum")],
             sort=OrderBy(field="SUM(qty)", desc=True))
    assert r.mark == "bar" and r.encoding.x == ["country"] and r.encoding.y == ["SUM(qty)"]
    assert r.result.rows == [{"country": "IN", "SUM(qty)": 13}, {"country": "US", "SUM(qty)": 3}]


def test_date_dimension_makes_a_line_chart_and_only_dimensions_count_records(sales):
    cat, info = sales
    r = _run(cat, info, columns=[ShelfField(field="day", date_part="month")], rows=[ShelfField(field="price", agg="avg")])
    assert r.mark == "line" and r.encoding.x == ["MONTH(day)"] and len(r.result.rows) == 3
    counts = _run(cat, info, rows=[ShelfField(field="country")])
    assert counts.encoding.x == [RECORDS] and counts.encoding.y == ["country"] and counts.mark == "bar"


def test_kpi_scatter_map_histogram_and_pie_fallback(sales):
    cat, info = sales
    kpi = _run(cat, info, rows=[ShelfField(field="qty", agg="sum")])
    assert kpi.mark == "kpi" and kpi.result.rows == [{"SUM(qty)": 16}]
    sc = _run(cat, info, columns=[ShelfField(field="price", agg="none")], rows=[ShelfField(field="qty", agg="none")])
    assert sc.mark == "scatter" and len(sc.result.rows) == 4
    mp = _run(cat, info, columns=[ShelfField(field="lon", agg="none")], rows=[ShelfField(field="lat", agg="none")],
              color=ShelfField(field="country"))
    assert mp.mark == "map" and mp.encoding.lat == "lat" and mp.encoding.color == "country" and mp.result.total == 4
    hist = _run(cat, info, columns=[ShelfField(field="qty")], mark="histogram")
    assert hist.mark == "histogram" and sum(r[RECORDS] for r in hist.result.rows) == 4
    pie = _run(cat, info, columns=[ShelfField(field="country"), ShelfField(field="city")],
               rows=[ShelfField(field="qty", agg="sum")], mark="pie")
    assert pie.mark == "bar" and pie.notes


def test_calculated_fields_filters_and_unknown_fields(sales):
    cat, info = sales
    r = _run(cat, info, calculated=[{"name": "revenue", "expr": "coalesce(price, 0) * qty"}],
             columns=[ShelfField(field="country")], rows=[ShelfField(field="revenue", agg="sum")],
             filters=[Filter(field="country", op="eq", value="IN")])
    assert r.result.rows == [{"country": "IN", "SUM(revenue)": 71.5}]
    with pytest.raises(SheetError):
        compile_sheet(SheetSpec(dataset_id=info.id, columns=[ShelfField(field="nope")]), info)
    extra = run_sheet(SheetSpec(dataset_id=info.id, rows=[ShelfField(field="qty", agg="sum")]), info,
                      cat.parquet_path(info.id), [Filter(field="country", op="eq", value="US"), Filter(field="missing", op="eq", value=1)])
    assert extra.result.rows == [{"SUM(qty)": 3}]   # dashboard filters on absent fields are ignored


def test_suggestion_and_store(sales, tmp_path):
    cat, info = sales
    s = suggest_sheet(info)
    assert s.columns and s.rows and run_sheet(s, info, cat.parquet_path(info.id)).result.rows
    store = WorkbookStore(tmp_path / "wb.db")
    saved = store.save_sheet(s)
    assert saved.id and store.get_sheet(saved.id).name == s.name and store.list_sheets(info.id)[0].id == saved.id
    assert store.delete_sheet(saved.id) and store.get_sheet(saved.id) is None


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from services.data import api, workbook_api
    monkeypatch.setattr(api, "_catalog", Catalog(tmp_path / "datasets"))
    monkeypatch.setattr(workbook_api, "_store", None)
    app = FastAPI()
    app.include_router(api.router)
    app.include_router(workbook_api.router)
    return TestClient(app)


def test_api_sheet_dashboard_and_derived_dataset(client, tmp_path):
    ds = client.post("/api/datasets/import", json={"kind": "file", "path": str(_csv(tmp_path))}, headers=H).json()["datasets"][0]
    sheet = {"name": "By country", "dataset_id": ds["id"], "columns": [{"field": "country"}],
             "rows": [{"field": "qty", "agg": "sum"}]}
    assert client.post("/api/sheets", json=sheet).status_code == 403
    saved = client.post("/api/sheets", json=sheet, headers=H).json()
    run = client.post(f"/api/sheets/{saved['id']}/run", json={"filters": [{"field": "country", "op": "eq", "value": "IN"}]}).json()
    assert run["mark"] == "bar" and run["result"]["rows"] == [{"country": "IN", "SUM(qty)": 13}]
    bad = {**sheet, "columns": [{"field": "nope"}]}
    assert client.post("/api/sheets", json=bad, headers=H).status_code == 400
    dash = {"name": "Sales", "widgets": [{"id": "w1", "kind": "sheet", "sheet_id": saved["id"], "x": 0, "y": 0, "w": 6, "h": 4},
                                         {"id": "w2", "kind": "text", "text": "# Notes", "x": 6, "y": 0, "w": 6, "h": 2}]}
    d = client.post("/api/dashboards", json=dash, headers=H).json()
    assert client.get(f"/api/dashboards/{d['id']}").json()["widgets"][1]["text"] == "# Notes"
    broken = {**dash, "widgets": [{"id": "w3", "kind": "sheet", "sheet_id": "missing1", "x": 0, "y": 0, "w": 6, "h": 4}]}
    assert client.post("/api/dashboards", json=broken, headers=H).status_code == 400
    overflow = {**dash, "widgets": [{"id": "w4", "kind": "text", "x": 8, "y": 0, "w": 6, "h": 4}]}
    assert client.post("/api/dashboards", json=overflow, headers=H).status_code == 400
    derived = client.post("/api/sheets/save-as-dataset", json={"sheet": sheet, "name": "Qty by country"}, headers=H).json()
    assert derived["kind"] == "derived" and derived["row_count"] == 2
    assert client.get(f"/api/datasets/{derived['id']}/preview").json()["rows"][0] == {"country": "IN", "SUM(qty)": 13}
    assert client.get(f"/api/sheets/suggest/{ds['id']}").json()["dataset_id"] == ds["id"]
    assert client.delete(f"/api/dashboards/{d['id']}", headers=H).status_code == 200
    assert client.delete(f"/api/sheets/{saved['id']}", headers=H).status_code == 200


def test_suggestion_picks_grouping_and_aggregation_from_the_data(tmp_path):
    from services.data.sheets import default_agg
    assert default_agg("volume") == "sum" and default_agg("close") == "avg" and default_agg("growth_pct") == "avg"
    cat = Catalog(tmp_path / "datasets")
    p = tmp_path / "ts.csv"
    p.write_text("date,close,volume\n" + "".join(f"2026-09-{d:02d},{100 + d},{1000 * d}\n" for d in range(1, 29)), encoding="utf-8")
    [info] = ingest.import_file(cat, p)
    s = suggest_sheet(info)
    assert s.columns[0].date_part == "day" and s.rows[0].agg == "avg"
    assert len(run_sheet(s, info, cat.parquet_path(info.id)).result.rows) == 28


def test_raw_values_with_a_colour_plot_every_row_without_a_record_count(sales):
    # the Canvas chart node with "aggregate: none": one line per colour category, no count series
    cat, info = sales
    r = _run(cat, info, mark="line", columns=[ShelfField(field="day", agg="none")],
             rows=[ShelfField(field="qty", agg="none")], color=ShelfField(field="country"))
    assert r.encoding.y == ["qty"] and r.encoding.color == "country"
    assert RECORDS not in [c.name for c in r.result.columns] and len(r.result.rows) == 4
    days = [row["day"] for row in r.result.rows]
    assert days == sorted(days)                                   # lines are drawn in x order


def test_a_coarse_date_grouping_that_collapses_to_one_point_says_so(sales):
    cat, info = sales
    r = _run(cat, info, mark="line", columns=[ShelfField(field="day", date_part="year")],
             rows=[ShelfField(field="qty", agg="sum")])
    assert len(r.result.rows) == 1 and any("group 'day' by day" in n for n in r.notes)
    fine = _run(cat, info, mark="line", columns=[ShelfField(field="day", date_part="month")],
                rows=[ShelfField(field="qty", agg="sum")])
    assert len(fine.result.rows) == 3 and not any("by day" in n for n in fine.notes)


def test_box_plot_gives_the_five_numbers_per_category(sales):
    cat, info = sales
    r = _run(cat, info, mark="box", columns=[ShelfField(field="country")], rows=[ShelfField(field="qty", agg="sum")])
    assert r.mark == "box" and r.encoding.x == ["country"]
    assert r.encoding.y == ["MIN(qty)", "P25(qty)", "MEDIAN(qty)", "P75(qty)", "MAX(qty)"]
    india = r.result.rows[0]
    assert india["country"] == "IN" and india["MIN(qty)"] == 3 and india["MAX(qty)"] == 10 and india["MEDIAN(qty)"] == 6.5
    assert india[RECORDS] == 2
    assert any("spread of qty itself" in n for n in r.notes)
    whole = _run(cat, info, mark="box", rows=[ShelfField(field="price", agg="none")])     # no category: one box
    assert whole.encoding.x == [] and len(whole.result.rows) == 1 and whole.result.rows[0]["MAX(price)"] == 20
    with pytest.raises(SheetError):
        _run(cat, info, mark="box", columns=[ShelfField(field="city")])


def test_heatmap_colours_cells_by_the_measure_or_a_count(sales):
    cat, info = sales
    r = _run(cat, info, mark="heatmap", columns=[ShelfField(field="country")], rows=[ShelfField(field="city")],
             color=ShelfField(field="qty", agg="sum"))
    assert r.mark == "heatmap" and r.encoding.x == ["country"] and r.encoding.y == ["city"] and r.encoding.color == "SUM(qty)"
    assert {(x["country"], x["city"], x["SUM(qty)"]) for x in r.result.rows} == {("IN", "Delhi", 3), ("IN", "Pune", 10), ("US", "Austin", 1), ("US", "Boise", 2)}
    counts = _run(cat, info, mark="heatmap", columns=[ShelfField(field="day", date_part="month")], rows=[ShelfField(field="country")])
    assert counts.encoding.color == RECORDS and counts.encoding.y == ["country"]
    with pytest.raises(SheetError):
        _run(cat, info, mark="heatmap", columns=[ShelfField(field="country")], rows=[ShelfField(field="qty", agg="sum")])


def test_report_charts_draw_box_plots_and_heatmaps(sales, tmp_path):
    from services.reports import charts
    cat, info = sales
    for mark, kw in (("box", {"columns": [ShelfField(field="country")], "rows": [ShelfField(field="qty", agg="none")]}),
                     ("heatmap", {"columns": [ShelfField(field="country")], "rows": [ShelfField(field="city")]})):
        r = _run(cat, info, mark=mark, **kw)
        png, _ = charts.draw({**r.model_dump(), "title": mark}, tmp_path / f"{mark}.png")
        assert png and png.read_bytes()[:4] == b"\x89PNG"
