"""Simulation fitted to real data (implementation_plan.md §14).

Every node here learns from a real table or series, simulates, and reports how well the simulator reproduces real
data, so a simulation is never just numbers typed in:

- Fit distributions → Monte Carlo (distributions estimated by maximum likelihood, ranked by AIC, KS distance shown);
- Synthetic copy of a table (Gaussian copula) with a fidelity and a privacy report;
- Simulated futures of a series (exponential smoothing or a residual block bootstrap) with a backtest;
- Spread of posts (Hawkes self-exciting process) with interventions and a time-rescaling goodness-of-fit test;
- Vegetation-index scenarios (seasonal harmonic regression per region) with fit quality per region.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import optimize, stats

from services.flow.core import Ctx, NodeError, Param, Port, node

IN = [Port("in", "Real data")]
FREQ_SEASON = {"h": 24, "D": 7, "W": 52, "MS": 12, "QS": 4, "YS": 0}
UNIT_SECONDS = {"seconds": 1, "minutes": 60, "hours": 3600, "days": 86400}


def _numeric(df: pd.DataFrame, col: str) -> np.ndarray:
    return pd.to_numeric(df[col], errors="coerce").to_numpy(float)


# ─── fit distributions ────────────────────────────────────────────────────────

def _fits(x: np.ndarray) -> list[dict]:
    """Candidate distributions with parameters in the Monte Carlo node's convention."""
    out = []
    integer = bool(np.all(np.mod(x, 1) == 0)) and x.min() >= 0
    loc, scale = stats.norm.fit(x)
    out.append(("normal", loc, scale, None, stats.norm.logpdf(x, loc, scale).sum(), 2, stats.kstest(x, "norm", (loc, scale))))
    if (x > 0).all():
        s, _, sc = stats.lognorm.fit(x, floc=0)
        out.append(("lognormal", math.log(sc), s, None, stats.lognorm.logpdf(x, s, 0, sc).sum(), 2, stats.kstest(x, "lognorm", (s, 0, sc))))
        a, _, sc = stats.gamma.fit(x, floc=0)
        out.append(("gamma", a, sc, None, stats.gamma.logpdf(x, a, 0, sc).sum(), 2, stats.kstest(x, "gamma", (a, 0, sc))))
        c, _, sc = stats.weibull_min.fit(x, floc=0)
        out.append(("weibull", c, sc, None, stats.weibull_min.logpdf(x, c, 0, sc).sum(), 2, stats.kstest(x, "weibull_min", (c, 0, sc))))
    if (x >= 0).all():
        _, sc = stats.expon.fit(x, floc=0)
        out.append(("exponential", sc, 0.0, None, stats.expon.logpdf(x, 0, sc).sum(), 1, stats.kstest(x, "expon", (0, sc))))
    lo, hi = float(x.min()), float(x.max())
    if hi > lo:
        out.append(("uniform", lo, hi, None, float(len(x) * -math.log(hi - lo)), 2, stats.kstest(x, "uniform", (lo, hi - lo))))
    if integer:
        lam = float(x.mean())
        out.append(("poisson", lam, 0.0, None, stats.poisson.logpmf(x, lam).sum(), 1, None))
    rows = []
    for name, a, b, c, ll, k, ks in out:
        if not np.isfinite(ll):
            continue
        rows.append({"dist": name, "a": float(a), "b": float(b), "c": c, "log_likelihood": float(ll), "aic": float(2 * k - 2 * ll),
                     "ks_statistic": float(ks.statistic) if ks is not None else None, "ks_p": float(ks.pvalue) if ks is not None else None})
    return sorted(rows, key=lambda r: r["aic"])


@node("fit_distributions", "Fit distributions", "Simulation",
      "Fits normal, lognormal, gamma, Weibull, exponential, uniform and Poisson distributions to real numeric columns by "
      "maximum likelihood and keeps the best by AIC, with the Kolmogorov-Smirnov distance. Connect the result to Monte "
      "Carlo to simulate with distributions learned from data.", icon="📐",
      inputs=IN, outputs=[Port("out", "Best fit per column"), Port("all", "Every candidate")],
      params=[Param("columns", "Columns", "columns", [], required=True)])
def fit_distributions(ctx: Ctx, i, p):
    cols = ctx.require_columns(i["in"], p.get("columns"))
    df = ctx.df(i["in"])
    best, every = [], []
    for c in cols:
        x = _numeric(df, c)
        x = x[np.isfinite(x)]
        if len(x) < 8:
            raise NodeError(f"column '{c}' has fewer than 8 numeric values")
        fits = _fits(x)
        for rank, f in enumerate(fits, start=1):
            every.append({"name": c, "rank": rank, **f})
        best.append({"name": c, **fits[0], "n": len(x), "mean": float(x.mean()), "sd": float(x.std(ddof=1))})
        ctx.log(f"{c}: {fits[0]['dist']} (AIC {fits[0]['aic']:.1f})")
    return {"out": ctx.write_df(pd.DataFrame(best)), "all": ctx.write_df(pd.DataFrame(every))}


# ─── synthetic copy of a table (Gaussian copula) ─────────────────────────────

def _column_model(s: pd.Series, rng: np.random.Generator) -> tuple[np.ndarray, dict]:
    missing = s.isna().to_numpy()
    obs = s[~missing]
    z = rng.normal(size=len(s))                     # placeholder scores for missing cells
    if pd.api.types.is_datetime64_any_dtype(s) or (pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)):
        kind = "datetime" if pd.api.types.is_datetime64_any_dtype(s) else "numeric"
        x = obs.astype("int64").to_numpy(float) if kind == "datetime" else obs.to_numpy(float)
        u = (pd.Series(x).rank(method="average").to_numpy() - 0.5) / len(x)
        z[~missing] = stats.norm.ppf(u)
        model = {"kind": kind, "values": np.sort(x), "integer": kind == "numeric" and bool(np.all(np.mod(x, 1) == 0))}
    else:
        freq = obs.astype(str).value_counts(normalize=True)
        upper = np.cumsum(freq.to_numpy())
        lower = upper - freq.to_numpy()
        pos = {lev: k for k, lev in enumerate(freq.index)}
        idx = np.array([pos[v] for v in obs.astype(str)])
        u = lower[idx] + rng.random(len(idx)) * (upper[idx] - lower[idx])
        z[~missing] = stats.norm.ppf(np.clip(u, 1e-9, 1 - 1e-9))
        model = {"kind": "category", "levels": list(freq.index), "upper": upper}
    model["missing"] = float(missing.mean())
    return z, model


def _invert(u: np.ndarray, m: dict, rng: np.random.Generator) -> pd.Series:
    if m["kind"] == "category":
        out = pd.Series(np.array(m["levels"], dtype=object)[np.minimum(np.searchsorted(m["upper"], u), len(m["levels"]) - 1)])
    else:
        x = np.quantile(m["values"], u, method="linear")
        if m.get("integer"):
            x = np.rint(x)
        out = pd.Series(pd.to_datetime(x.astype("int64")) if m["kind"] == "datetime" else x)
    if m["missing"] > 0:
        out[rng.random(len(out)) < m["missing"]] = None
    return out


def _nearest_psd(c: np.ndarray) -> np.ndarray:
    w, v = np.linalg.eigh((c + c.T) / 2)
    c = (v * np.clip(w, 1e-6, None)) @ v.T
    d = np.sqrt(np.diag(c))
    return c / np.outer(d, d)


def _encode(df: pd.DataFrame, ref: pd.DataFrame) -> np.ndarray:
    """Numeric columns standardised by the real data, categories one-hot; for distances between rows."""
    parts = []
    for c in ref.columns:
        if pd.api.types.is_numeric_dtype(ref[c]) and not pd.api.types.is_bool_dtype(ref[c]):
            mu, sd = ref[c].mean(), ref[c].std() or 1.0
            parts.append(((pd.to_numeric(df[c], errors="coerce") - mu) / sd).fillna(0).to_numpy()[:, None])
        else:
            levels = ref[c].astype(str).unique()[:50]
            parts.append(np.stack([(df[c].astype(str) == lv).to_numpy(float) for lv in levels], axis=1))
    return np.hstack(parts)


@node("synthesize_table", "Synthetic copy of a table", "Simulation",
      "Learns each column's distribution and how the columns move together (Gaussian copula) from a real table, then "
      "generates new rows with the same statistical shape. Reports fidelity (per-column distance, correlation error) and "
      "privacy (rows copied exactly, distance to the closest real row compared with real rows' own distances).", icon="🧬",
      inputs=IN, outputs=[Port("out", "Synthetic rows"), Port("fidelity", "Fidelity report"), Port("privacy", "Privacy check")],
      params=[Param("columns", "Columns (empty: all)", "columns", []), Param("rows", "Rows to generate (0: as many as the input)", "integer", 0),
              Param("method", "Dependence", "select", "gaussian_copula", options=[["gaussian_copula", "Gaussian copula (keeps correlations)"],
                                                                                 ["independent", "Independent columns (baseline)"]]),
              Param("seed", "Random seed", "integer", 42)])
def synthesize_table(ctx: Ctx, i, p):
    real = ctx.df(i["in"])
    cols = ctx.require_columns(i["in"], p.get("columns")) or list(real.columns)
    real = real[cols]
    if len(real) < 10:
        raise NodeError("need at least 10 real rows")
    rng = np.random.default_rng(int(p.get("seed") or 42))
    scores, models = [], []
    for c in cols:
        z, m = _column_model(real[c], rng)
        scores.append(z)
        models.append(m)
    Z = np.column_stack(scores)
    corr = np.eye(len(cols)) if p.get("method") == "independent" or len(cols) == 1 else _nearest_psd(np.corrcoef(Z, rowvar=False))
    n = int(p.get("rows") or len(real))
    if not 1 <= n <= 2_000_000:
        raise NodeError("rows must be between 1 and 2,000,000")
    U = stats.norm.cdf(rng.multivariate_normal(np.zeros(len(cols)), corr, size=n, method="cholesky"))
    synth = pd.DataFrame({c: _invert(U[:, k], m, rng) for k, (c, m) in enumerate(zip(cols, models))})
    # fidelity
    fid = []
    for c, m in zip(cols, models):
        r_col, s_col = real[c], synth[c]
        row = {"column": c, "kind": m["kind"], "missing_real": float(r_col.isna().mean()), "missing_synthetic": float(s_col.isna().mean())}
        if m["kind"] == "category":
            pr = r_col.astype(str).value_counts(normalize=True)
            ps = s_col.dropna().astype(str).value_counts(normalize=True)
            row["distance"] = float(0.5 * pr.subtract(ps, fill_value=0).abs().sum())
            row["measure"] = "total variation"
        else:
            rv = pd.to_numeric(r_col.astype("int64") if m["kind"] == "datetime" else r_col, errors="coerce").dropna()
            sv = pd.to_numeric(s_col.astype("int64") if m["kind"] == "datetime" else s_col, errors="coerce").dropna()
            row.update(distance=float(stats.ks_2samp(rv, sv).statistic), measure="Kolmogorov-Smirnov",
                       real_mean=float(rv.mean()), synthetic_mean=float(sv.mean()), real_sd=float(rv.std()), synthetic_sd=float(sv.std()))
        fid.append(row)
    num = [c for c, m in zip(cols, models) if m["kind"] == "numeric"]
    if len(num) >= 2:
        cr, cs = real[num].corr(method="spearman").to_numpy(), synth[num].astype(float).corr(method="spearman").to_numpy()
        iu = np.triu_indices(len(num), 1)
        fid.append({"column": "(all numeric pairs)", "kind": "correlation", "measure": "mean |Spearman difference|",
                    "distance": float(np.nanmean(np.abs(cr[iu] - cs[iu])))})
    # privacy: exact copies and distance to the closest real row
    from sklearn.neighbors import NearestNeighbors
    key = lambda d: pd.util.hash_pandas_object(d.astype(str), index=False)  # noqa: E731
    copies = float(key(synth).isin(set(key(real))).mean())
    sample_r = real.sample(min(len(real), 5000), random_state=1)
    sample_s = synth.sample(min(len(synth), 2000), random_state=1)
    er, es = _encode(sample_r, real), _encode(sample_s, real)
    nn = NearestNeighbors(n_neighbors=2).fit(er)
    d_rr = nn.kneighbors(er)[0][:, 1]                 # each real row's closest other real row
    d_sr = nn.kneighbors(es, n_neighbors=1)[0][:, 0]
    priv = pd.DataFrame([
        {"measure": "synthetic rows identical to a real row", "value": copies},
        {"measure": "median distance synthetic → closest real", "value": float(np.median(d_sr))},
        {"measure": "median distance real → closest other real", "value": float(np.median(d_rr))},
        {"measure": "share of synthetic rows closer than 95% of real-real distances", "value": float((d_sr < np.quantile(d_rr, 0.05)).mean())}])
    ctx.log(f"{n} synthetic rows; exact copies {copies:.1%}")
    return {"out": ctx.write_df(synth), "fidelity": ctx.write_df(pd.DataFrame(fid)), "privacy": ctx.write_df(priv)}


# ─── simulated futures of a series ────────────────────────────────────────────

def _series(df: pd.DataFrame, t: str, v: str, freq: str) -> pd.Series:
    s = pd.Series(pd.to_numeric(df[v], errors="coerce").to_numpy(), index=pd.to_datetime(df[t], errors="coerce")).dropna()
    s = s[s.index.notna()].sort_index()
    if len(s) < 8:
        raise NodeError("need at least 8 dated numeric values")
    return s.resample(freq).mean().interpolate()


def _ets(y: pd.Series, season: int):
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    seasonal = "add" if season and len(y) >= 2 * season + 2 else None
    return ExponentialSmoothing(y.to_numpy(float), trend="add", damped_trend=True, seasonal=seasonal,
                                seasonal_periods=season if seasonal else None, initialization_method="estimated").fit()


def _paths(y: pd.Series, season: int, h: int, n: int, method: str, rng: np.random.Generator) -> np.ndarray:
    fit = _ets(y, season)
    if method == "ets":
        return np.asarray(fit.simulate(nsimulations=h, repetitions=n, error="add", random_state=int(rng.integers(2 ** 31))), float).reshape(h, n)
    # residual block bootstrap around the point forecast: keeps the residuals' autocorrelation and shape
    resid = np.asarray(fit.resid, float)
    block = max(2, season or 5)
    base = np.asarray(fit.forecast(h), float)
    out = np.empty((h, n))
    for k in range(n):
        noise = []
        while len(noise) < h:
            start = rng.integers(0, max(1, len(resid) - block))
            noise.extend(resid[start:start + block])
        out[:, k] = base + np.array(noise[:h])
    return out


@node("simulate_series", "Simulated futures of a series", "Simulation",
      "Fits exponential smoothing (trend and seasonality) to a real time series and simulates many possible futures, or "
      "resamples blocks of its residuals; an optional shock changes the level from a chosen period. A backtest on the last "
      "horizon of the real data shows how well the model would have predicted it.", icon="🌫️",
      inputs=IN, outputs=[Port("fan", "Fan (history and quantiles)"), Port("paths", "Simulated paths"), Port("backtest", "Backtest")],
      params=[Param("time", "Date/time column", "column", None, required=True), Param("value", "Value column", "column", None, required=True),
              Param("frequency", "Frequency", "select", "D", options=["h", "D", "W", "MS", "QS", "YS"]),
              Param("horizon", "Periods ahead", "integer", 30), Param("paths", "Simulated paths", "integer", 200),
              Param("method", "Method", "select", "ets", options=[["ets", "Exponential smoothing (simulated errors)"],
                                                                  ["block_bootstrap", "Forecast + resampled residual blocks"]]),
              Param("seasonal_periods", "Season length (0: from frequency)", "integer", 0),
              Param("shock_percent", "Shock: change the level by %", "number", 0.0),
              Param("shock_start", "Shock starts at period", "integer", 1), Param("seed", "Random seed", "integer", 42)])
def simulate_series(ctx: Ctx, i, p):
    t, v = ctx.require_columns(i["in"], [p.get("time"), p.get("value")])
    freq = p.get("frequency") or "D"
    y = _series(ctx.df(i["in"]), t, v, freq)
    h, n = int(p.get("horizon") or 30), int(p.get("paths") or 200)
    if not (1 <= h <= 5000 and 1 <= n <= 5000):
        raise NodeError("horizon and paths must be between 1 and 5000")
    season = int(p.get("seasonal_periods") or FREQ_SEASON.get(freq, 0))
    rng = np.random.default_rng(int(p.get("seed") or 42))
    method = p.get("method") or "ets"
    sims = _paths(y, season, h, n, method, rng)
    if p.get("shock_percent"):
        start = max(0, int(p.get("shock_start") or 1) - 1)
        sims[start:] *= 1 + float(p["shock_percent"]) / 100
    future = pd.date_range(y.index[-1], periods=h + 1, freq=freq)[1:]
    q = np.quantile(sims, [0.05, 0.25, 0.5, 0.75, 0.95], axis=1)
    fan = pd.concat([pd.DataFrame({t: y.index, "actual": y.to_numpy()}),
                     pd.DataFrame({t: future, "p5": q[0], "p25": q[1], "median": q[2], "p75": q[3], "p95": q[4], "mean": sims.mean(axis=1)})],
                    ignore_index=True)
    paths = pd.DataFrame({t: np.repeat(future, min(n, 500)), "path": np.tile(np.arange(min(n, 500)), h),
                          v: sims[:, : min(n, 500)].reshape(-1)})
    # backtest: refit without the last horizon (or a quarter of the data) and compare
    hb = min(h, max(2, len(y) // 4))
    bt = []
    if len(y) - hb >= 8:
        sb = _paths(y.iloc[:-hb], season, hb, min(n, 300), method, np.random.default_rng(int(p.get("seed") or 42)))
        actual = y.iloc[-hb:].to_numpy()
        qb = np.quantile(sb, [0.05, 0.5, 0.95], axis=1)
        nz = np.abs(actual) > 1e-12
        bt = [{"measure": "periods held out", "value": hb},
              {"measure": "MAPE of the median (%)", "value": float(np.mean(np.abs((qb[1][nz] - actual[nz]) / actual[nz])) * 100) if nz.any() else None},
              {"measure": "RMSE of the median", "value": float(np.sqrt(np.mean((qb[1] - actual) ** 2)))},
              {"measure": "share of actual values inside the 90% band", "value": float(np.mean((actual >= qb[0]) & (actual <= qb[2])))}]
    else:
        bt = [{"measure": "backtest", "value": None, "note": "series too short to hold data out"}]
    ctx.log(f"{n} paths × {h} periods ({method}, season {season or 'none'})")
    return {"fan": ctx.write_df(fan), "paths": ctx.write_df(paths), "backtest": ctx.write_df(pd.DataFrame(bt))}


# ─── spread of posts (Hawkes process) ────────────────────────────────────────

def _hawkes_nll(theta: np.ndarray, t: np.ndarray, T: float) -> float:
    mu, alpha, beta = math.exp(theta[0]), 1 / (1 + math.exp(-theta[1])) * 0.999, math.exp(theta[2])
    a, ll, prev = 0.0, 0.0, None
    for ti in t:
        if prev is not None:
            a = math.exp(-beta * (ti - prev)) * (1 + a)
        lam = mu + alpha * beta * a
        ll += math.log(lam)
        prev = ti
    ll -= mu * T + alpha * np.sum(1 - np.exp(-beta * (T - t)))
    return -ll


def fit_hawkes(t: np.ndarray, T: float) -> tuple[float, float, float, float]:
    """(mu, branching ratio alpha, decay beta, log-likelihood) of an exponential-kernel Hawkes process."""
    gaps = np.diff(t)
    beta0 = 1 / max(float(np.median(gaps[gaps > 0])) if (gaps > 0).any() else 1.0, 1e-6)
    best = None
    for a0 in (0.2, 0.5, 0.8):
        x0 = np.array([math.log(len(t) * (1 - a0) / T), math.log(a0 / (1 - a0)), math.log(beta0)])
        r = optimize.minimize(_hawkes_nll, x0, args=(t, T), method="L-BFGS-B", bounds=[(-20, 10), (-8, 8), (-12, 8)])
        if best is None or r.fun < best.fun:
            best = r
    mu, alpha, beta = math.exp(best.x[0]), 1 / (1 + math.exp(-best.x[1])) * 0.999, math.exp(best.x[2])
    return mu, alpha, beta, -float(best.fun)


def simulate_hawkes(mu: float, alpha: float, beta: float, T: float, rng: np.random.Generator, cap: int = 50_000) -> np.ndarray:
    """Ogata's thinning algorithm."""
    t, events, excite = 0.0, [], 0.0           # excite = sum over past events of alpha*beta*exp(-beta (t - t_j))
    while len(events) < cap:
        lam_bar = mu + excite
        w = rng.exponential(1 / lam_bar)
        excite *= math.exp(-beta * w)
        t += w
        if t > T:
            break
        if rng.random() * lam_bar <= mu + excite:
            events.append(t)
            excite += alpha * beta
    return np.array(events)


@node("hawkes_spread", "Spread of posts (self-exciting process)", "Simulation",
      "Fits a Hawkes process to real event times such as posts, reshares or reported cases: a baseline rate plus each event "
      "triggering follow-ups that fade exponentially. Simulates the spread as observed and with an intervention that changes "
      "how many follow-ups each event triggers (e.g. -20% for slower resharing). Goodness of fit uses the time-rescaling "
      "theorem (rescaled gaps should be exponential).", icon="📣",
      inputs=IN, outputs=[Port("fit", "Fitted process"), Port("timeline", "Observed vs simulated"), Port("runs", "Simulated totals")],
      params=[Param("time", "Event time column", "column", None, required=True),
              Param("unit", "Time unit", "select", "hours", options=["seconds", "minutes", "hours", "days"]),
              Param("intervention_percent", "Intervention: change follow-ups per event by %", "number", -20.0),
              Param("runs", "Simulated runs per scenario", "integer", 200), Param("bins", "Timeline bins", "integer", 40),
              Param("seed", "Random seed", "integer", 42)])
def hawkes_spread(ctx: Ctx, i, p):
    col = ctx.require_columns(i["in"], p.get("time"))[0]
    raw = ctx.df(i["in"])[col]
    ts = pd.to_datetime(raw, errors="coerce") if not pd.api.types.is_numeric_dtype(raw) else None
    if ts is not None and ts.notna().sum() >= 0.8 * raw.notna().sum():
        secs = (ts.dropna().astype("int64") / 1e9).to_numpy()
    else:
        secs = pd.to_numeric(raw, errors="coerce").dropna().to_numpy(float) * UNIT_SECONDS[p.get("unit") or "hours"]
    t = np.sort(secs - secs.min()) / UNIT_SECONDS[p.get("unit") or "hours"]
    if len(t) < 20:
        raise NodeError("need at least 20 events")
    if len(t) > 20_000:
        raise NodeError("more than 20,000 events: filter to one cascade or period first")
    T = float(t[-1]) * 1.0001 + 1e-9
    mu, alpha, beta, ll = fit_hawkes(t, T)
    # time-rescaling goodness of fit: compensator increments should be Exp(1)
    comp, a, prev = [], 0.0, 0.0
    lam_int = 0.0
    for k, ti in enumerate(t):
        dt = ti - prev
        lam_int = mu * dt + alpha * a * (1 - math.exp(-beta * dt))
        a = math.exp(-beta * dt) * a + 1
        comp.append(lam_int)
        prev = ti
    ks = stats.kstest(np.array(comp[1:]), "expon")
    rng = np.random.default_rng(int(p.get("seed") or 42))
    runs = int(p.get("runs") or 200)
    alpha_int = min(0.999, max(0.0, alpha * (1 + float(p.get("intervention_percent") or 0) / 100)))
    edges = np.linspace(0, T, int(p.get("bins") or 40) + 1)
    counts = {"baseline": [], "intervention": []}
    totals = []
    for scen, a_s in (("baseline", alpha), ("intervention", alpha_int)):
        for r in range(runs):
            ev = simulate_hawkes(mu, a_s, beta, T, rng)
            counts[scen].append(np.histogram(ev, edges)[0])
            totals.append({"scenario": scen, "run": r, "events": len(ev)})
    obs = np.histogram(t, edges)[0]
    timeline = pd.DataFrame({"time_start": edges[:-1], "time_end": edges[1:], "observed": obs})
    for scen in counts:
        q = np.quantile(np.array(counts[scen]), [0.05, 0.5, 0.95], axis=0)
        timeline[f"{scen}_p5"], timeline[f"{scen}_median"], timeline[f"{scen}_p95"] = q[0], q[1], q[2]
    tot = pd.DataFrame(totals)
    base_tot = tot[tot.scenario == "baseline"]["events"]
    unit = p.get("unit") or "hours"
    fit = pd.DataFrame([
        {"measure": "observed events", "value": len(t)}, {"measure": f"observed span ({unit})", "value": T},
        {"measure": f"baseline rate per {unit[:-1]}", "value": mu}, {"measure": "branching ratio (follow-ups per event)", "value": alpha},
        {"measure": f"decay rate per {unit[:-1]}", "value": beta}, {"measure": f"half-life of excitement ({unit})", "value": math.log(2) / beta},
        {"measure": "share of events triggered by earlier events", "value": alpha},
        {"measure": "log-likelihood", "value": ll},
        {"measure": "time-rescaling KS statistic", "value": float(ks.statistic)}, {"measure": "time-rescaling KS p-value", "value": float(ks.pvalue)},
        {"measure": "observed total inside simulated 90% range", "value": float(base_tot.quantile(0.05) <= len(t) <= base_tot.quantile(0.95))},
        {"measure": "intervention branching ratio", "value": alpha_int},
        {"measure": "median simulated total, baseline", "value": float(base_tot.median())},
        {"measure": "median simulated total, intervention", "value": float(tot[tot.scenario == "intervention"]["events"].median())}])
    ctx.log(f"mu {mu:.4g}/{unit[:-1]}, branching ratio {alpha:.3f}, half-life {math.log(2) / beta:.3g} {unit}")
    return {"fit": ctx.write_df(fit), "timeline": ctx.write_df(timeline), "runs": ctx.write_df(tot)}


# ─── vegetation-index scenarios (satellite) ───────────────────────────────────

def _design(tyears: np.ndarray, harmonics: int) -> np.ndarray:
    cols = [np.ones_like(tyears), tyears]
    for k in range(1, harmonics + 1):
        cols += [np.sin(2 * np.pi * k * tyears), np.cos(2 * np.pi * k * tyears)]
    return np.column_stack(cols)


@node("vegetation_scenarios", "Vegetation index scenarios (satellite)", "Simulation",
      "Fits a seasonal harmonic model with a trend to a satellite vegetation-index series (NDVI or EVI per region, e.g. "
      "exported from Sentinel-2 or Landsat), then simulates the coming seasons: business as usual, drought (a lower seasonal "
      "peak) and degradation (a steeper decline), with residual noise resampled from the fit. Fit quality per region "
      "includes a holdout of the last 20% of the record.", icon="🛰️",
      inputs=IN, outputs=[Port("scenarios", "Scenario quantiles"), Port("fit", "Fit per region")],
      params=[Param("time", "Date column", "column", None, required=True), Param("value", "Index column (NDVI/EVI)", "column", None, required=True),
              Param("region", "Region column (optional)", "column", None),
              Param("horizon_days", "Days to simulate", "integer", 365), Param("step_days", "Step (days)", "integer", 10),
              Param("drought_percent", "Drought: seasonal peak lower by %", "number", 30.0),
              Param("degradation_per_year", "Degradation: extra decline per year", "number", 0.03),
              Param("harmonics", "Seasonal harmonics", "integer", 2), Param("runs", "Runs", "integer", 200),
              Param("seed", "Random seed", "integer", 42)])
def vegetation_scenarios(ctx: Ctx, i, p):
    t, v = ctx.require_columns(i["in"], [p.get("time"), p.get("value")])
    df = ctx.df(i["in"])
    region = p.get("region")
    if region:
        ctx.require_columns(i["in"], region)
    df = df.assign(__t=pd.to_datetime(df[t], errors="coerce"), __v=pd.to_numeric(df[v], errors="coerce")).dropna(subset=["__t", "__v"])
    groups = df.groupby(df[region].astype(str)) if region else [("all", df)]
    rng = np.random.default_rng(int(p.get("seed") or 42))
    H, runs = int(p.get("harmonics") or 2), int(p.get("runs") or 200)
    out, fits = [], []
    for name, g in groups:
        g = g.sort_values("__t")
        if len(g) < 4 * H + 4:
            fits.append({"region": name, "note": f"only {len(g)} observations; skipped"})
            continue
        t0 = g["__t"].iloc[0]
        ty = ((g["__t"] - t0).dt.total_seconds() / (365.25 * 86400)).to_numpy()
        y = g["__v"].to_numpy(float)
        X = _design(ty, H)
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        resid = y - X @ beta
        r2 = 1 - resid.var() / y.var() if y.var() > 0 else float("nan")
        cut = int(len(y) * 0.8)
        hold = None
        if len(y) - cut >= 3 and cut >= 4 * H + 4:
            bh, *_ = np.linalg.lstsq(X[:cut], y[:cut], rcond=None)
            hold = float(np.sqrt(np.mean((X[cut:] @ bh - y[cut:]) ** 2)))
        fits.append({"region": name, "observations": len(y), "r_squared": float(r2), "rmse": float(np.sqrt(np.mean(resid ** 2))),
                     "holdout_rmse_last_20pct": hold, "trend_per_year": float(beta[1]),
                     "seasonal_amplitude": float(np.hypot(beta[2], beta[3])), "mean_level": float(y.mean())})
        future = pd.date_range(g["__t"].iloc[-1] + pd.Timedelta(days=int(p.get("step_days") or 10)),
                               periods=max(1, int(p.get("horizon_days") or 365) // int(p.get("step_days") or 10)),
                               freq=f"{int(p.get('step_days') or 10)}D")
        tf = ((future - t0).total_seconds() / (365.25 * 86400)).to_numpy()
        Xf = _design(tf, H)
        trend = Xf[:, :2] @ beta[:2]
        seasonal = Xf[:, 2:] @ beta[2:]
        t_end = ty[-1]
        scen = {"business as usual": trend + seasonal,
                "drought": trend + seasonal * (1 - float(p.get("drought_percent") or 0) / 100) - abs(seasonal).mean() * float(p.get("drought_percent") or 0) / 100,
                "degradation": trend + seasonal - float(p.get("degradation_per_year") or 0) * (tf - t_end)}
        for sname, base in scen.items():
            sims = np.clip(base[:, None] + rng.choice(resid, size=(len(tf), runs), replace=True), -1, 1)
            q = np.quantile(sims, [0.05, 0.5, 0.95], axis=1)
            out.append(pd.DataFrame({"region": name, "scenario": sname, t: future, "p5": q[0], "median": q[1], "p95": q[2]}))
        out.append(pd.DataFrame({"region": name, "scenario": "observed", t: g["__t"].to_numpy(), "median": y}))
    if not out:
        raise NodeError("no region has enough observations for the seasonal model")
    return {"scenarios": ctx.write_df(pd.concat(out, ignore_index=True)), "fit": ctx.write_df(pd.DataFrame(fits))}
