"""Cox proportional-hazards regression (lifelines, Efron ties) with the proportional-hazards test."""

import numpy as np
import pandas as pd
from are_io import ToolInputError, binary, column, need, params, r, run, table, write_table
from lifelines import CoxPHFitter
from lifelines.statistics import proportional_hazard_test


def design(df: pd.DataFrame, covariates: list[str]) -> pd.DataFrame:
    parts = []
    for c in covariates:
        s = column(df, c, "covariate")
        num = pd.to_numeric(s, errors="coerce")
        if num.notna().sum() == s.notna().sum() and s.nunique() > 2:
            parts.append(num.rename(c))
        else:   # categorical or binary: compare each level with the first (sorted) level
            levels = sorted(s.dropna().astype(str).unique())
            if len(levels) < 2:
                raise ToolInputError(f"covariate '{c}' has a single value")
            for lv in levels[1:]:
                parts.append((s.astype(str) == lv).astype(float).where(s.notna()).rename(f"{c}={lv} (vs {levels[0]})"))
    return pd.concat(parts, axis=1)


def main() -> None:
    p = params()
    df = table("data")
    covs = need(p, "covariates", "covariate columns")
    covs = [covs] if isinstance(covs, str) else list(covs)
    X = design(df, covs)
    X["__T"] = pd.to_numeric(column(df, need(p, "time"), "time column"), errors="coerce")
    X["__E"] = binary(column(df, need(p, "event"), "event column"), p.get("event_value"), "event column")
    if p.get("strata"):
        X["__S"] = column(df, p["strata"], "strata column").astype(str)
    before = len(X)
    X = X.dropna()
    if len(X) < before:
        print(f"{before - len(X)} row(s) with missing values were left out")
    if X["__E"].sum() < 2:
        raise ToolInputError("fewer than 2 events: a Cox model cannot be fitted")
    cph = CoxPHFitter(penalizer=float(p.get("penalizer") or 0.0))
    cph.fit(X, duration_col="__T", event_col="__E", strata=["__S"] if p.get("strata") else None)
    s = cph.summary
    hr = pd.DataFrame({"term": s.index, "coef": s["coef"].map(r), "hazard_ratio": s["exp(coef)"].map(r),
                       "hr_ci_lower": s["exp(coef) lower 95%"].map(r), "hr_ci_upper": s["exp(coef) upper 95%"].map(r),
                       "se": s["se(coef)"].map(r), "z": s["z"].map(r), "p": s["p"].map(lambda v: r(v, 10))})
    write_table("hazard_ratios", hr)
    lr = cph.log_likelihood_ratio_test()
    write_table("fit", pd.DataFrame([
        {"measure": "subjects", "value": len(X)}, {"measure": "events", "value": int(X["__E"].sum())},
        {"measure": "concordance", "value": r(cph.concordance_index_)},
        {"measure": "partial_log_likelihood", "value": r(cph.log_likelihood_)},
        {"measure": "likelihood_ratio_chi2", "value": r(lr.test_statistic)},
        {"measure": "likelihood_ratio_df", "value": int(getattr(lr, "degrees_freedom", getattr(lr, "degrees_of_freedom", len(cph.params_))))},
        {"measure": "likelihood_ratio_p", "value": r(lr.p_value, 10)}]))
    try:
        ph = proportional_hazard_test(cph, X, time_transform="rank")
        write_table("ph_test", pd.DataFrame({"term": [i if isinstance(i, str) else i[0] for i in ph.summary.index],
                                             "test_statistic": ph.summary["test_statistic"].map(r),
                                             "p": ph.summary["p"].map(lambda v: r(v, 10))}))
    except Exception as e:  # e.g. too few events per term; the hazard ratios are still valid
        write_table("ph_test", pd.DataFrame([{"term": "(not computed)", "test_statistic": np.nan, "p": np.nan, "note": str(e)[:200]}]))
    print(f"Cox model on {len(X)} subjects, {int(X['__E'].sum())} events, concordance {cph.concordance_index_:.3f}")


if __name__ == "__main__":
    run(main)
