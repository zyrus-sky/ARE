"""Statistics and machine learning nodes (pandas, scipy, statsmodels, scikit-learn). Each node also emits the Python
that reproduces it, for pipeline export."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from services.flow.core import Artifact, Ctx, NodeError, Param, Port, node

IN, OUT = [Port("in", "Table")], [Port("out", "Table")]


def _numeric(df: pd.DataFrame, cols: list[str] | None = None) -> pd.DataFrame:
    sub = df[cols] if cols else df.select_dtypes(include="number")
    bad = [c for c in sub.columns if not pd.api.types.is_numeric_dtype(sub[c])]
    if bad:
        raise NodeError(f"not numeric: {', '.join(bad)}")
    if sub.shape[1] == 0:
        raise NodeError("no numeric columns")
    return sub


def _clean(v):
    if isinstance(v, (np.floating, float)):
        return None if math.isnan(float(v)) or math.isinf(float(v)) else float(v)
    if isinstance(v, np.integer):
        return int(v)
    return v


@node("describe", "Summary statistics", "Statistics", "Count, mean, spread and quantiles of each column.", icon="📋",
      inputs=IN, outputs=OUT, params=[Param("columns", "Columns (empty: all)", "columns", [])])
def describe(ctx: Ctx, i, p):
    df = ctx.df(i["in"])
    cols = ctx.require_columns(i["in"], p.get("columns")) or list(df.columns)
    rows = []
    for c in cols:
        s = df[c]
        num = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
        x = pd.to_numeric(s, errors="coerce") if num else None
        top = s.dropna().astype(str).value_counts()
        rows.append({
            "column": c, "type": str(s.dtype), "count": int(s.notna().sum()), "missing": int(s.isna().sum()),
            "distinct": int(s.nunique(dropna=True)), "top": top.index[0] if len(top) else None,
            "top_count": int(top.iloc[0]) if len(top) else None,
            **({k: _clean(v) for k, v in {"mean": x.mean(), "std": x.std(), "min": x.min(), "p25": x.quantile(0.25),
                                          "median": x.median(), "p75": x.quantile(0.75), "max": x.max()}.items()} if num else
               dict.fromkeys(["mean", "std", "min", "p25", "median", "p75", "max"])),
        })
    out = pd.DataFrame(rows)
    for k in ("mean", "std", "min", "p25", "median", "p75", "max"):
        out[k] = pd.to_numeric(out[k], errors="coerce")
    return {"out": ctx.write_df(out)}


@node("correlation", "Correlation matrix", "Statistics", "Pairwise correlation of numeric columns (long format: one row per pair).", icon="⊡",
      inputs=IN, outputs=OUT,
      params=[Param("columns", "Columns (empty: all numeric)", "columns", []),
              Param("method", "Method", "select", "pearson", options=["pearson", "spearman", "kendall"])])
def correlation(ctx: Ctx, i, p):
    df = _numeric(ctx.df(i["in"]), ctx.require_columns(i["in"], p.get("columns")) or None)
    c = df.corr(method=p.get("method") or "pearson")
    long = c.stack().rename("correlation").reset_index()
    long.columns = ["column_a", "column_b", "correlation"]
    return {"out": ctx.write_df(long)}


@node("value_counts", "Value counts", "Statistics", "How often each value (or combination) occurs, with shares.", icon="#",
      inputs=IN, outputs=OUT, params=[Param("columns", "Columns", "columns", [], required=True), Param("top", "Keep top N (0: all)", "integer", 0)])
def value_counts(ctx: Ctx, i, p):
    cols = ctx.require_columns(i["in"], p.get("columns"))
    if not cols:
        raise NodeError("choose columns")
    vc = ctx.df(i["in"]).value_counts(cols, dropna=False).rename("count").reset_index()
    vc["share"] = vc["count"] / vc["count"].sum()
    if int(p.get("top") or 0) > 0:
        vc = vc.head(int(p["top"]))
    return {"out": ctx.write_df(vc)}


TESTS = ["t_test", "welch_t_test", "mann_whitney", "anova", "kruskal", "chi_square", "pearson", "spearman", "shapiro"]


@node("hypothesis_test", "Hypothesis test", "Statistics",
      "Compare groups or test association: t-test, Welch, Mann-Whitney, ANOVA, Kruskal-Wallis, chi-square, correlation, normality.",
      icon="H₀", inputs=IN, outputs=[Port("out", "Result")],
      params=[Param("test", "Test", "select", "welch_t_test", options=TESTS),
              Param("value", "Value column (or first variable)", "column"),
              Param("group", "Group column (or second variable)", "column"),
              Param("alpha", "Significance level", "number", 0.05)])
def hypothesis_test(ctx: Ctx, i, p):
    from scipy import stats
    df = ctx.df(i["in"])
    test, a, b = p.get("test") or "welch_t_test", p.get("value"), p.get("group")
    alpha = float(p.get("alpha") or 0.05)
    ctx.require_columns(i["in"], [x for x in (a, b) if x])
    res: dict = {"test": test}
    if test == "shapiro":
        x = df[a].dropna()
        s, pv = stats.shapiro(x.sample(min(len(x), 5000), random_state=0))
        res.update(statistic=s, p_value=pv, n=len(x))
    elif test in ("pearson", "spearman"):
        sub = df[[a, b]].dropna()
        s, pv = (stats.pearsonr if test == "pearson" else stats.spearmanr)(sub[a], sub[b])
        res.update(statistic=s, p_value=pv, n=len(sub))
    elif test == "chi_square":
        table = pd.crosstab(df[a], df[b])
        s, pv, dof, _ = stats.chi2_contingency(table)
        res.update(statistic=s, p_value=pv, dof=dof, n=int(table.values.sum()))
    else:
        groups = [g[a].dropna().to_numpy() for _, g in df.groupby(b)]
        names = [str(k) for k, _ in df.groupby(b)]
        if test in ("t_test", "welch_t_test", "mann_whitney"):
            if len(groups) != 2:
                raise NodeError(f"{test} needs exactly 2 groups in '{b}', found {len(groups)}: {', '.join(names[:6])}")
            if test == "mann_whitney":
                s, pv = stats.mannwhitneyu(groups[0], groups[1])
            else:
                s, pv = stats.ttest_ind(groups[0], groups[1], equal_var=test == "t_test")
            res.update(group_a=names[0], group_b=names[1], mean_a=groups[0].mean(), mean_b=groups[1].mean())
        else:
            if len(groups) < 2:
                raise NodeError("needs at least 2 groups")
            s, pv = (stats.f_oneway if test == "anova" else stats.kruskal)(*groups)
            res.update(groups=len(groups))
        res.update(statistic=s, p_value=pv, n=int(sum(len(g) for g in groups)))
    res["significant"] = bool(res["p_value"] < alpha)
    res["conclusion"] = (f"p = {res['p_value']:.4g} {'<' if res['significant'] else '≥'} {alpha}: "
                         + ("the difference/association is statistically significant" if res["significant"] else "no significant difference/association"))
    return {"out": ctx.write_df(pd.DataFrame([{k: _clean(v) for k, v in res.items()}]))}


@node("linear_regression", "Linear regression (OLS)", "Statistics", "Coefficients, standard errors, p-values and R² (statsmodels).", icon="ŷ",
      inputs=IN, outputs=[Port("coefficients", "Coefficients"), Port("predictions", "Predictions")],
      params=[Param("target", "Target", "column", required=True), Param("features", "Predictors", "columns", [], required=True)])
def linear_regression(ctx: Ctx, i, p):
    import statsmodels.api as sm
    y, xs = p.get("target"), ctx.require_columns(i["in"], p.get("features"))
    ctx.require_columns(i["in"], y, "target")
    if not xs:
        raise NodeError("choose predictors")
    d = ctx.df(i["in"])[[y, *xs]].dropna()
    if len(d) <= len(xs) + 1:
        raise NodeError("not enough complete rows for this many predictors")
    X = sm.add_constant(pd.get_dummies(d[xs], drop_first=True, dtype=float))
    try:
        m = sm.OLS(pd.to_numeric(d[y]), X).fit()
    except ValueError as e:
        raise NodeError(f"regression failed: {e}") from e
    ci = m.conf_int()
    coef = pd.DataFrame({"term": m.params.index, "coef": m.params.values, "std_err": m.bse.values, "t": m.tvalues.values,
                         "p_value": m.pvalues.values, "ci_low": ci[0].values, "ci_high": ci[1].values})
    coef.attrs = {}
    ctx.log(f"R² = {m.rsquared:.4f}, adjusted R² = {m.rsquared_adj:.4f}, n = {int(m.nobs)}, F p-value = {m.f_pvalue:.4g}")
    out_coef = ctx.write_df(coef)
    out_coef.value = {"r2": _clean(m.rsquared), "adj_r2": _clean(m.rsquared_adj), "n": int(m.nobs), "f_pvalue": _clean(m.f_pvalue)}
    return {"coefficients": out_coef, "predictions": ctx.write_df(d.assign(prediction=m.fittedvalues, residual=m.resid))}


MODELS = {
    "classification": ["logistic_regression", "random_forest", "gradient_boosting", "decision_tree", "knn"],
    "regression": ["linear", "ridge", "random_forest", "gradient_boosting", "decision_tree", "knn"],
}


def _estimator(task: str, algo: str, seed: int):
    from sklearn import ensemble, linear_model, neighbors, tree
    if task == "classification":
        return {"logistic_regression": lambda: linear_model.LogisticRegression(max_iter=2000),
                "random_forest": lambda: ensemble.RandomForestClassifier(n_estimators=300, random_state=seed),
                "gradient_boosting": lambda: ensemble.GradientBoostingClassifier(random_state=seed),
                "decision_tree": lambda: tree.DecisionTreeClassifier(random_state=seed),
                "knn": lambda: neighbors.KNeighborsClassifier()}[algo]()
    return {"linear": lambda: linear_model.LinearRegression(), "ridge": lambda: linear_model.Ridge(),
            "random_forest": lambda: ensemble.RandomForestRegressor(n_estimators=300, random_state=seed),
            "gradient_boosting": lambda: ensemble.GradientBoostingRegressor(random_state=seed),
            "decision_tree": lambda: tree.DecisionTreeRegressor(random_state=seed),
            "knn": lambda: neighbors.KNeighborsRegressor()}[algo]()


def _pipeline(task: str, algo: str, num: list[str], cat: list[str], seed: int):
    from sklearn.compose import ColumnTransformer
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import Pipeline, make_pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler
    pre = ColumnTransformer([
        ("num", make_pipeline(SimpleImputer(strategy="median"), StandardScaler()), num),
        ("cat", make_pipeline(SimpleImputer(strategy="most_frequent"), OneHotEncoder(handle_unknown="ignore")), cat),
    ])
    return Pipeline([("prep", pre), ("model", _estimator(task, algo, seed))])


@node("train_model", "Train model", "Machine learning",
      "Fit a classifier or regressor with a held-out test split; reports metrics and feature importance.", icon="🧠",
      inputs=IN, outputs=[Port("model", "Model", "model"), Port("metrics", "Metrics"), Port("importance", "Feature importance"),
                          Port("test_predictions", "Test predictions")],
      params=[Param("task", "Task", "select", "classification", options=list(MODELS)),
              Param("algorithm", "Algorithm", "select", "random_forest", options=sorted({a for v in MODELS.values() for a in v})),
              Param("target", "Target", "column", required=True), Param("features", "Features", "columns", [], required=True),
              Param("test_size", "Test share", "number", 0.25), Param("seed", "Random seed", "integer", 42)])
def train_model(ctx: Ctx, i, p):
    import joblib
    from sklearn import metrics
    from sklearn.inspection import permutation_importance
    from sklearn.model_selection import train_test_split
    task, algo = p.get("task") or "classification", p.get("algorithm") or "random_forest"
    if algo not in MODELS.get(task, []):
        raise NodeError(f"{algo} is not available for {task}; choose one of {', '.join(MODELS.get(task, []))}")
    y_col, xs = p.get("target"), ctx.require_columns(i["in"], p.get("features"))
    ctx.require_columns(i["in"], y_col, "target")
    if not xs or y_col in xs:
        raise NodeError("choose features (not including the target)")
    d = ctx.df(i["in"])
    d = d[d[y_col].notna()]
    if len(d) < 10:
        raise NodeError("need at least 10 rows with a target value")
    num = [c for c in xs if pd.api.types.is_numeric_dtype(d[c])]
    cat = [c for c in xs if c not in num]
    seed = int(p.get("seed") or 42)
    y = d[y_col] if task == "classification" else pd.to_numeric(d[y_col], errors="coerce")
    strat = y if task == "classification" and y.value_counts().min() >= 2 else None
    Xtr, Xte, ytr, yte = train_test_split(d[xs], y, test_size=float(p.get("test_size") or 0.25), random_state=seed, stratify=strat)
    model = _pipeline(task, algo, num, cat, seed)
    ctx.check()
    model.fit(Xtr, ytr)
    pred = model.predict(Xte)
    if task == "classification":
        rows = [("accuracy", metrics.accuracy_score(yte, pred)), ("balanced_accuracy", metrics.balanced_accuracy_score(yte, pred)),
                ("f1_macro", metrics.f1_score(yte, pred, average="macro"))]
        if len(set(y)) == 2 and hasattr(model, "predict_proba"):
            rows.append(("roc_auc", metrics.roc_auc_score(yte, model.predict_proba(Xte)[:, 1])))
    else:
        rows = [("r2", metrics.r2_score(yte, pred)), ("mae", metrics.mean_absolute_error(yte, pred)),
                ("rmse", math.sqrt(metrics.mean_squared_error(yte, pred)))]
    rows += [("train_rows", len(Xtr)), ("test_rows", len(Xte))]
    ctx.check()
    imp = permutation_importance(model, Xte, yte, n_repeats=5, random_state=seed)
    importance = pd.DataFrame({"feature": xs, "importance": imp.importances_mean, "std": imp.importances_std}).sort_values("importance", ascending=False)
    path = ctx.new_path(".joblib")
    joblib.dump(model, path)
    meta = {"task": task, "algorithm": algo, "target": y_col, "features": xs, "metrics": {k: _clean(v) for k, v in rows}}
    return {"model": Artifact(kind="model", path=str(path), value=meta),
            "metrics": ctx.write_df(pd.DataFrame(rows, columns=["metric", "value"])),
            "importance": ctx.write_df(importance),
            "test_predictions": ctx.write_df(Xte.assign(**{y_col: yte.values, "prediction": pred}))}


@node("predict", "Predict", "Machine learning", "Apply a trained model to a table (adds a prediction column, and class probabilities).", icon="🔮",
      inputs=[Port("model", "Model", "model"), Port("in", "Table")], outputs=OUT)
def predict(ctx: Ctx, i, p):
    import joblib
    m = i["model"]
    if m.kind != "model" or not m.path:
        raise NodeError("connect a trained model")
    feats = m.value["features"]
    ctx.require_columns(i["in"], feats, "feature")
    model = joblib.load(m.path)  # written by this app's own train_model node
    df = ctx.df(i["in"])
    out = df.assign(prediction=model.predict(df[feats]))
    if m.value["task"] == "classification" and hasattr(model, "predict_proba"):
        proba = model.predict_proba(df[feats])
        for k, cls in enumerate(model.classes_):
            out[f"p_{cls}"] = proba[:, k]
    return {"out": ctx.write_df(out)}


@node("clustering", "Clustering", "Machine learning", "Group similar rows (k-means, DBSCAN, hierarchical); adds a cluster column.", icon="⁂",
      inputs=IN, outputs=[Port("out", "Table with clusters"), Port("summary", "Cluster summary")],
      params=[Param("columns", "Numeric columns", "columns", [], required=True),
              Param("method", "Method", "select", "kmeans", options=["kmeans", "dbscan", "hierarchical"]),
              Param("k", "Clusters (k-means, hierarchical)", "integer", 3), Param("eps", "DBSCAN radius (scaled units)", "number", 0.5),
              Param("seed", "Random seed", "integer", 42)])
def clustering(ctx: Ctx, i, p):
    from sklearn import cluster
    from sklearn.metrics import silhouette_score
    from sklearn.preprocessing import StandardScaler
    cols = ctx.require_columns(i["in"], p.get("columns"))
    if not cols:
        raise NodeError("choose numeric columns")
    df = ctx.df(i["in"])
    X = _numeric(df, cols)
    Z = StandardScaler().fit_transform(X.fillna(X.median()))
    method, k = p.get("method") or "kmeans", int(p.get("k") or 3)
    if method == "kmeans":
        labels = cluster.KMeans(k, n_init=10, random_state=int(p.get("seed") or 42)).fit_predict(Z)
    elif method == "dbscan":
        labels = cluster.DBSCAN(eps=float(p.get("eps") or 0.5)).fit_predict(Z)
    else:
        labels = cluster.AgglomerativeClustering(k).fit_predict(Z)
    out = df.assign(cluster=labels)
    if len(set(labels)) > 1:
        ctx.log(f"silhouette = {silhouette_score(Z, labels):.3f} (closer to 1 is better separated)")
    summary = out.groupby("cluster")[cols].mean().assign(rows=out.groupby("cluster").size()).reset_index()
    return {"out": ctx.write_df(out), "summary": ctx.write_df(summary)}


@node("anomaly_detection", "Anomaly detection", "Machine learning", "Flag unusual rows (isolation forest, z-score or IQR).", icon="⚠",
      inputs=IN, outputs=OUT,
      params=[Param("columns", "Numeric columns", "columns", [], required=True),
              Param("method", "Method", "select", "isolation_forest", options=["isolation_forest", "zscore", "iqr"]),
              Param("threshold", "Contamination (forest) / z (z-score) / k (IQR)", "number", 0.05)])
def anomaly_detection(ctx: Ctx, i, p):
    from sklearn.ensemble import IsolationForest
    cols = ctx.require_columns(i["in"], p.get("columns"))
    if not cols:
        raise NodeError("choose numeric columns")
    df = ctx.df(i["in"])
    X = _numeric(df, cols)
    X = X.fillna(X.median())
    t, method = float(p.get("threshold") or 0.05), p.get("method") or "isolation_forest"
    if method == "isolation_forest":
        if not 0 < t < 0.5:
            raise NodeError("contamination must be between 0 and 0.5")
        f = IsolationForest(contamination=t, random_state=0).fit(X)
        out = df.assign(anomaly=f.predict(X) == -1, anomaly_score=-f.score_samples(X))
    elif method == "zscore":
        z = ((X - X.mean()) / X.std(ddof=0)).abs()
        out = df.assign(anomaly=(z > (t if t >= 1 else 3)).any(axis=1), anomaly_score=z.max(axis=1))
    else:
        q1, q3 = X.quantile(0.25), X.quantile(0.75)
        k = t if t >= 0.5 else 1.5
        mask = (X < q1 - k * (q3 - q1)) | (X > q3 + k * (q3 - q1))
        out = df.assign(anomaly=mask.any(axis=1), anomaly_score=mask.sum(axis=1))
    ctx.log(f"{int(out['anomaly'].sum())} of {len(out)} rows flagged")
    return {"out": ctx.write_df(out)}


@node("pca", "PCA", "Machine learning", "Principal components of numeric columns, with explained variance.", icon="⊥",
      inputs=IN, outputs=[Port("out", "Components per row"), Port("variance", "Explained variance"), Port("loadings", "Loadings")],
      params=[Param("columns", "Numeric columns", "columns", [], required=True), Param("n", "Components", "integer", 2)])
def pca(ctx: Ctx, i, p):
    from sklearn.decomposition import PCA
    from sklearn.preprocessing import StandardScaler
    cols = ctx.require_columns(i["in"], p.get("columns"))
    if len(cols) < 2:
        raise NodeError("choose at least two numeric columns")
    df = ctx.df(i["in"])
    X = _numeric(df, cols)
    n = max(1, min(int(p.get("n") or 2), len(cols)))
    model = PCA(n).fit(StandardScaler().fit_transform(X.fillna(X.median())))
    comps = model.transform(StandardScaler().fit_transform(X.fillna(X.median())))
    names = [f"PC{k + 1}" for k in range(n)]
    out = df.join(pd.DataFrame(comps, columns=names, index=df.index))
    var = pd.DataFrame({"component": names, "explained_variance": model.explained_variance_ratio_,
                        "cumulative": np.cumsum(model.explained_variance_ratio_)})
    load = pd.DataFrame(model.components_.T, columns=names, index=cols).reset_index(names="column")
    return {"out": ctx.write_df(out), "variance": ctx.write_df(var), "loadings": ctx.write_df(load)}


@node("time_series", "Time series", "Statistics", "Resample to a regular frequency, add rolling averages, decompose trend/seasonality, or forecast.",
      icon="〰", inputs=IN, outputs=OUT,
      params=[Param("time", "Time column", "column", required=True), Param("value", "Value column", "column", required=True),
              Param("operation", "Operation", "select", "resample", options=["resample", "rolling", "decompose", "forecast"]),
              Param("frequency", "Frequency", "select", "D", options=["h", "D", "W", "MS", "QS", "YS"]),
              Param("agg", "Resample with", "select", "mean", options=["mean", "sum", "min", "max", "median", "count"]),
              Param("window", "Rolling window / season length", "integer", 7), Param("horizon", "Forecast steps", "integer", 12)])
def time_series(ctx: Ctx, i, p):
    t, v = p.get("time"), p.get("value")
    ctx.require_columns(i["in"], [t, v])
    df = ctx.df(i["in"])
    s = pd.Series(pd.to_numeric(df[v], errors="coerce").values, index=pd.to_datetime(df[t], errors="coerce")).dropna()
    s = s[s.index.notna()].sort_index()
    if len(s) < 3:
        raise NodeError("need at least 3 dated numeric values")
    freq, op, w = p.get("frequency") or "D", p.get("operation") or "resample", int(p.get("window") or 7)
    reg = getattr(s.resample(freq), p.get("agg") or "mean")()
    if op == "resample":
        out = reg.rename(v).rename_axis(t).reset_index()
    elif op == "rolling":
        out = pd.DataFrame({t: reg.index, v: reg.values, f"{v}_rolling_{w}": reg.rolling(w, min_periods=1).mean().values})
    elif op == "decompose":
        from statsmodels.tsa.seasonal import seasonal_decompose
        filled = reg.interpolate()
        if len(filled) < 2 * w:
            raise NodeError(f"decomposition needs at least {2 * w} points at this frequency (have {len(filled)})")
        dec = seasonal_decompose(filled, period=w)
        out = pd.DataFrame({t: filled.index, v: filled.values, "trend": dec.trend.values, "seasonal": dec.seasonal.values, "residual": dec.resid.values})
    else:
        from statsmodels.tsa.holtwinters import ExponentialSmoothing
        filled = reg.interpolate()
        seasonal = "add" if len(filled) >= 2 * w and w > 1 else None
        fit = ExponentialSmoothing(filled, trend="add", seasonal=seasonal, seasonal_periods=w if seasonal else None).fit()
        h = int(p.get("horizon") or 12)
        fc = fit.forecast(h)
        resid_sd = float(np.nanstd(fit.resid))
        hist = pd.DataFrame({t: filled.index, v: filled.values, "kind": "actual"})
        fut = pd.DataFrame({t: fc.index, v: fc.values, "kind": "forecast", "lower": fc.values - 1.96 * resid_sd, "upper": fc.values + 1.96 * resid_sd})
        out = pd.concat([hist, fut], ignore_index=True)
    return {"out": ctx.write_df(out)}
