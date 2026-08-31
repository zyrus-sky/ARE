"""Calibration of predicted probabilities: grouped table, Brier, calibration-in-the-large and slope, O/E, Hosmer-Lemeshow."""

import numpy as np
import pandas as pd
import statsmodels.api as sm
from are_io import ToolInputError, binary, column, need, params, r, run, table, write_table
from scipy.stats import chi2


def main() -> None:
    p = params()
    df = table("data")
    prob = pd.to_numeric(column(df, need(p, "probability"), "probability column"), errors="coerce")
    y = binary(column(df, need(p, "outcome"), "outcome column"), p.get("positive"), "outcome column")
    keep = prob.notna() & y.notna()
    pr, yy = prob[keep].to_numpy(float), y[keep].to_numpy(float)
    if ((pr < 0) | (pr > 1)).any():
        raise ToolInputError("predicted probabilities must be between 0 and 1")
    if len(np.unique(yy)) < 2:
        raise ToolInputError("the outcome needs both events and non-events")
    k = int(p.get("groups") or 10)
    order = np.argsort(pr, kind="mergesort")
    rows, hl = [], 0.0
    for gi, idx in enumerate(np.array_split(order, k), start=1):
        if not len(idx):
            continue
        n, e, ex = len(idx), float(yy[idx].sum()), float(pr[idx].sum())
        rows.append({"group": gi, "n": n, "mean_predicted": r(pr[idx].mean()), "observed_rate": r(e / n), "events": int(e),
                     "expected_events": r(ex)})
        mean_p = ex / n
        if 0 < mean_p < 1:
            hl += (e - ex) ** 2 / (n * mean_p * (1 - mean_p))
    write_table("groups", pd.DataFrame(rows))
    eps = 1e-12
    lp = np.log(np.clip(pr, eps, 1 - eps) / (1 - np.clip(pr, eps, 1 - eps)))
    slope_fit = sm.GLM(yy, sm.add_constant(lp), family=sm.families.Binomial()).fit()
    citl_fit = sm.GLM(yy, np.ones((len(yy), 1)), family=sm.families.Binomial(), offset=lp).fit()
    summary = [
        ("subjects", len(yy)), ("events", int(yy.sum())), ("brier_score", r(np.mean((pr - yy) ** 2))),
        ("expected_events", r(pr.sum())), ("observed_expected_ratio", r(yy.sum() / pr.sum())),
        ("calibration_in_the_large", r(citl_fit.params[0])), ("calibration_slope", r(slope_fit.params[1])),
        ("calibration_slope_ci_lower", r(slope_fit.conf_int()[1][0])), ("calibration_slope_ci_upper", r(slope_fit.conf_int()[1][1])),
        ("hosmer_lemeshow_chi2", r(hl)), ("hosmer_lemeshow_df", len(rows) - 2),
        ("hosmer_lemeshow_p", r(chi2.sf(hl, max(len(rows) - 2, 1)), 10)),
    ]
    write_table("summary", pd.DataFrame(summary, columns=["measure", "value"]))
    print(f"Brier {np.mean((pr - yy) ** 2):.4f}, slope {slope_fit.params[1]:.3f}, O/E {yy.sum() / pr.sum():.3f}")


if __name__ == "__main__":
    run(main)
