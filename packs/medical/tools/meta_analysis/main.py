"""Fixed-effect and random-effects meta-analysis (DerSimonian-Laird or REML), from effects or 2x2 counts."""

import math

import numpy as np
import pandas as pd
from are_io import ToolInputError, column, need, params, r, run, table, write_table
from scipy.stats import chi2, norm, t as student_t


def from_counts(df: pd.DataFrame, p: dict, measure: str) -> tuple[np.ndarray, np.ndarray]:
    a = column(df, need(p, "events_treatment"), "events (treatment)").astype(float).to_numpy()
    n1 = column(df, need(p, "n_treatment"), "total (treatment)").astype(float).to_numpy()
    c = column(df, need(p, "events_control"), "events (control)").astype(float).to_numpy()
    n2 = column(df, need(p, "n_control"), "total (control)").astype(float).to_numpy()
    b, d = n1 - a, n2 - c
    zero = (a == 0) | (b == 0) | (c == 0) | (d == 0)
    if measure != "RD" and zero.any():      # 0.5 continuity correction for studies with an empty cell
        a, b, c, d = (np.where(zero, x + 0.5, x) for x in (a, b, c, d))
        n1, n2 = a + b, c + d
    if measure == "RR":
        return np.log((a / n1) / (c / n2)), 1 / a - 1 / n1 + 1 / c - 1 / n2
    if measure == "OR":
        return np.log((a * d) / (b * c)), 1 / a + 1 / b + 1 / c + 1 / d
    p1, p2 = a / n1, c / n2
    return p1 - p2, p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2


def tau2_dl(y: np.ndarray, v: np.ndarray) -> float:
    w = 1 / v
    q = float(np.sum(w * (y - np.sum(w * y) / np.sum(w)) ** 2))
    c = np.sum(w) - np.sum(w ** 2) / np.sum(w)
    return max(0.0, (q - (len(y) - 1)) / c)


def tau2_reml(y: np.ndarray, v: np.ndarray, iters: int = 200) -> float:
    tau2 = tau2_dl(y, v)
    for _ in range(iters):
        w = 1 / (v + tau2)
        mu = np.sum(w * y) / np.sum(w)
        # fixed-point form of the REML estimating equation (Viechtbauer 2005)
        new = max(0.0, float(np.sum(w ** 2 * ((y - mu) ** 2 - v)) / np.sum(w ** 2) + 1 / np.sum(w)))
        if abs(new - tau2) < 1e-10:
            return new
        tau2 = new
    return tau2


def main() -> None:
    p = params()
    df = table("studies")
    names = column(df, need(p, "study"), "study column").astype(str).to_numpy()
    measure = p.get("measure") or "RR"
    if (p.get("input") or "effects") == "counts":
        y, v = from_counts(df, p, measure)
        log_scale = measure in ("RR", "OR")
    else:
        y = pd.to_numeric(column(df, need(p, "effect"), "effect column"), errors="coerce").to_numpy(float)
        v = pd.to_numeric(column(df, need(p, "se"), "standard error column"), errors="coerce").to_numpy(float) ** 2
        log_scale, measure = False, "effect"
    ok = np.isfinite(y) & np.isfinite(v) & (v > 0)
    if ok.sum() < 2:
        raise ToolInputError("need at least two studies with an effect and a positive standard error")
    names, y, v = names[ok], y[ok], v[ok]
    k = len(y)
    w = 1 / v
    fe = float(np.sum(w * y) / np.sum(w))
    se_fe = math.sqrt(1 / np.sum(w))
    q = float(np.sum(w * (y - fe) ** 2))
    i2 = max(0.0, (q - (k - 1)) / q) * 100 if q > 0 else 0.0
    tau2 = tau2_reml(y, v) if (p.get("tau_method") or "DL") == "REML" else tau2_dl(y, v)
    wr = 1 / (v + tau2)
    re = float(np.sum(wr * y) / np.sum(wr))
    se_re = math.sqrt(1 / np.sum(wr))
    z = norm.ppf(0.975)
    tq = student_t.ppf(0.975, k - 2) if k > 2 else float("nan")
    pi = (re - tq * math.sqrt(tau2 + se_re ** 2), re + tq * math.sqrt(tau2 + se_re ** 2))
    ex = (lambda x: r(math.exp(x)) if log_scale and math.isfinite(x) else None)
    forest = pd.DataFrame({"study": names, "effect": [r(x) for x in y], "ci_lower": [r(x) for x in y - z * np.sqrt(v)],
                           "ci_upper": [r(x) for x in y + z * np.sqrt(v)], "weight_fixed": [r(x) for x in 100 * w / w.sum()],
                           "weight_random": [r(x) for x in 100 * wr / wr.sum()]})
    if log_scale:
        for c in ("effect", "ci_lower", "ci_upper"):
            forest[f"{measure}_{c}" if c != "effect" else measure] = forest[c].map(lambda x: r(math.exp(x)))
    write_table("forest", forest)
    pooled = []
    for model, est, se in (("fixed", fe, se_fe), (f"random ({p.get('tau_method') or 'DL'})", re, se_re)):
        zz = est / se
        pooled.append({"model": model, "measure": measure, "estimate": r(est), "se": r(se), "ci_lower": r(est - z * se),
                       "ci_upper": r(est + z * se), "z": r(zz), "p": r(2 * norm.sf(abs(zz)), 12),
                       "estimate_exp": ex(est), "ci_lower_exp": ex(est - z * se), "ci_upper_exp": ex(est + z * se),
                       "tau2": r(tau2) if model != "fixed" else None, "I2_percent": r(i2), "Q": r(q), "Q_df": k - 1,
                       "Q_p": r(chi2.sf(q, k - 1), 12),
                       "prediction_lower": r(pi[0]) if model != "fixed" else None, "prediction_upper": r(pi[1]) if model != "fixed" else None})
    write_table("pooled", pd.DataFrame(pooled))
    print(f"{k} studies: fixed {fe:.4f}, random {re:.4f} (tau2 {tau2:.4f}, I2 {i2:.1f}%)")


if __name__ == "__main__":
    run(main)
