"""Simulation fitted to real data (§14): every simulator must recover what generated its training data."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from services.data import ingest
from services.data.catalog import Catalog
from services.flow import engine, nodes_sim


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    from services.data import api
    cat = Catalog(tmp_path / "datasets")
    monkeypatch.setattr(api, "_catalog", cat)
    monkeypatch.setattr(engine, "ROOT", tmp_path / "flow")
    return {"cat": cat, "tmp": tmp_path}


def dataset(isolated, name: str, df: pd.DataFrame) -> str:
    path = isolated["tmp"] / f"{name}.csv"
    df.to_csv(path, index=False)
    return ingest.import_file(isolated["cat"], path)[0].id


def run(nodes, edges):
    r = engine.execute(engine.Run(id="t", graph={"nodes": nodes, "edges": edges}, target=None))
    assert r.status == "done", {k: v.error for k, v in r.states.items() if v.error}
    return r


def out(r, node, port="out") -> pd.DataFrame:
    return pd.read_parquet(engine.load_output(r.states[node].key, port).path)


def n(id, type, **params):
    return {"id": id, "type": type, "data": {"params": params}}


def e(s, t, sh="out", th="in"):
    return {"source": s, "sourceHandle": sh, "target": t, "targetHandle": th}


def test_fit_distributions_recovers_a_gamma_and_feeds_monte_carlo(isolated):
    rng = np.random.default_rng(0)
    ds = dataset(isolated, "waits", pd.DataFrame({"wait": rng.gamma(3.0, 2.0, 3000)}))
    r = run([n("d", "dataset_source", dataset=ds), n("fit", "fit_distributions", columns=["wait"]),
             n("mc", "monte_carlo", variables=[], formula="wait * 2", trials=50000, seed=1)],
            [e("d", "fit"), e("fit", "mc", "out", "fitted")])
    best = out(r, "fit").iloc[0]
    assert best["dist"] == "gamma" and abs(best["a"] - 3.0) < 0.3 and abs(best["b"] - 2.0) < 0.25
    summary = out(r, "mc", "summary").iloc[0]
    assert abs(summary["mean"] - 12.0) / 12.0 < 0.03          # 2 x (3 x 2)


def test_synthetic_copy_keeps_marginals_and_dependence(isolated):
    rng = np.random.default_rng(1)
    x = rng.normal(50, 10, 3000)
    y = 2 * x + rng.normal(0, 5, 3000)
    y[rng.random(3000) < 0.1] = np.nan
    real = pd.DataFrame({"x": x.round(3), "y": y, "visits": rng.poisson(3, 3000),
                         "group": np.where(x + rng.normal(0, 5, 3000) > 50, "high", "low")})
    ds = dataset(isolated, "real", real)
    r = run([n("d", "dataset_source", dataset=ds), n("syn", "synthesize_table", rows=3000, seed=2),
             n("ind", "synthesize_table", rows=3000, seed=2, method="independent")],
            [e("d", "syn"), e("d", "ind")])
    syn, fid = out(r, "syn"), out(r, "syn", "fidelity").set_index("column")
    assert len(syn) == 3000 and set(syn.columns) == set(real.columns)
    assert fid.loc["x", "distance"] < 0.05 and fid.loc["y", "distance"] < 0.05 and fid.loc["group", "distance"] < 0.05
    assert abs(fid.loc["y", "missing_synthetic"] - 0.1) < 0.03
    assert (syn["visits"].dropna() % 1 == 0).all()                       # counts stay whole numbers
    assert fid.loc["(all numeric pairs)", "distance"] < 0.05
    assert out(r, "ind", "fidelity").set_index("column").loc["(all numeric pairs)", "distance"] > 0.3   # baseline loses it
    priv = out(r, "syn", "privacy").set_index("measure")["value"]
    assert priv["synthetic rows identical to a real row"] < 0.01


def test_series_futures_backtest_and_shock(isolated):
    rng = np.random.default_rng(3)
    days = pd.date_range("2024-01-01", periods=400, freq="D")
    y = 100 + 0.05 * np.arange(400) + 10 * np.sin(2 * np.pi * np.arange(400) / 7) + rng.normal(0, 1.5, 400)
    ds = dataset(isolated, "series", pd.DataFrame({"day": days, "visits": y}))
    r = run([n("d", "dataset_source", dataset=ds),
             n("sim", "simulate_series", time="day", value="visits", frequency="D", horizon=14, paths=300, seed=4),
             n("shock", "simulate_series", time="day", value="visits", frequency="D", horizon=14, paths=300, seed=4, shock_percent=50)],
            [e("d", "sim"), e("d", "shock")])
    fan, bt = out(r, "sim", "fan"), out(r, "sim", "backtest").set_index("measure")["value"]
    future = fan[fan["median"].notna()]
    assert len(future) == 14 and fan["actual"].notna().sum() == 400
    assert bt["MAPE of the median (%)"] < 5 and bt["share of actual values inside the 90% band"] >= 0.6
    shocked = out(r, "shock", "fan")
    ratio = shocked[shocked["median"].notna()]["median"].mean() / future["median"].mean()
    assert abs(ratio - 1.5) < 0.02


def test_hawkes_fit_recovers_parameters_and_intervention_slows_spread(isolated):
    rng = np.random.default_rng(5)
    t = nodes_sim.simulate_hawkes(0.4, 0.6, 1.5, 3000.0, rng)
    mu, alpha, beta, _ = nodes_sim.fit_hawkes(t, 3000.0)
    assert abs(alpha - 0.6) < 0.08 and abs(beta - 1.5) / 1.5 < 0.35 and abs(mu - 0.4) / 0.4 < 0.3
    ds = dataset(isolated, "posts", pd.DataFrame({"hour": t}))
    r = run([n("d", "dataset_source", dataset=ds),
             n("h", "hawkes_spread", time="hour", unit="hours", intervention_percent=-50, runs=60, seed=6)], [e("d", "h")])
    fit = out(r, "h", "fit").set_index("measure")["value"]
    assert fit["time-rescaling KS p-value"] > 0.01                    # the model describes the data
    assert fit["median simulated total, intervention"] < 0.75 * fit["median simulated total, baseline"]
    assert fit["observed total inside simulated 90% range"] == 1.0


def test_vegetation_fit_and_scenarios(isolated):
    rng = np.random.default_rng(7)
    rows = []
    for region, level in (("north", 0.55), ("south", 0.35)):
        for d in pd.date_range("2021-01-01", "2024-12-31", freq="10D"):
            ty = (d - pd.Timestamp("2021-01-01")).days / 365.25
            rows.append({"date": d, "region": region, "ndvi": level + 0.2 * np.sin(2 * np.pi * ty) - 0.02 * ty + rng.normal(0, 0.02)})
    ds = dataset(isolated, "ndvi", pd.DataFrame(rows))
    r = run([n("d", "dataset_source", dataset=ds),
             n("v", "vegetation_scenarios", time="date", value="ndvi", region="region", horizon_days=365, runs=100, seed=8)], [e("d", "v")])
    fit = out(r, "v", "fit").set_index("region")
    assert (fit["r_squared"] > 0.9).all() and (abs(fit["trend_per_year"] + 0.02) < 0.01).all()
    assert (abs(fit["seasonal_amplitude"] - 0.2) < 0.02).all()
    sc = out(r, "v", "scenarios")
    north = sc[sc.region == "north"]
    peak = lambda s: north[north.scenario == s]["median"].max()  # noqa: E731
    assert peak("drought") < peak("business as usual") - 0.05
    last = lambda s: north[north.scenario == s]["median"].iloc[-1]  # noqa: E731
    assert last("degradation") < last("business as usual")
