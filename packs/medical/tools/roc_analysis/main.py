"""ROC curve, AUC with the DeLong confidence interval (fast algorithm of Sun & Xu 2014), Youden threshold."""

import numpy as np
import pandas as pd
from are_io import ToolInputError, binary, column, need, params, r, run, table, write_table
from scipy.stats import norm


def midrank(x: np.ndarray) -> np.ndarray:
    order = np.argsort(x, kind="mergesort")
    xs = x[order]
    ranks = np.empty(len(x))
    i = 0
    while i < len(xs):
        j = i
        while j < len(xs) and xs[j] == xs[i]:
            j += 1
        ranks[i:j] = 0.5 * (i + j - 1) + 1
        i = j
    out = np.empty(len(x))
    out[order] = ranks
    return out


def delong(pos: np.ndarray, neg: np.ndarray) -> tuple[float, float]:
    """AUC and its DeLong variance."""
    m, n = len(pos), len(neg)
    tx, ty = midrank(pos), midrank(neg)
    tz = midrank(np.concatenate([pos, neg]))
    auc = (tz[:m].sum() - m * (m + 1) / 2) / (m * n)
    v01 = (tz[:m] - tx) / n
    v10 = 1.0 - (tz[m:] - ty) / m
    var = np.var(v01, ddof=1) / m + np.var(v10, ddof=1) / n
    return float(auc), float(var)


def main() -> None:
    p = params()
    df = table("data")
    score = pd.to_numeric(column(df, need(p, "score"), "score column"), errors="coerce")
    truth = binary(column(df, need(p, "truth"), "reference column"), p.get("positive"), "reference column")
    keep = score.notna() & truth.notna()
    s, y = score[keep].to_numpy(float), truth[keep].to_numpy(int)
    if not p.get("higher_is_positive", True):
        s = -s
    pos, neg = s[y == 1], s[y == 0]
    if len(pos) < 2 or len(neg) < 2:
        raise ToolInputError("need at least 2 diseased and 2 non-diseased subjects")
    auc, var = delong(pos, neg)
    z = norm.ppf(1 - (1 - float(p.get("confidence") or 0.95)) / 2)
    lo, hi = max(0.0, auc - z * np.sqrt(var)), min(1.0, auc + z * np.sqrt(var))
    # "test positive" means score >= threshold; counts from sorted scores (fast for large studies)
    thr = np.unique(s)[::-1]
    ps, ns = np.sort(pos), np.sort(neg)
    tpr = (len(ps) - np.searchsorted(ps, thr, side="left")) / len(ps)
    fpr = (len(ns) - np.searchsorted(ns, thr, side="left")) / len(ns)
    sign = 1 if p.get("higher_is_positive", True) else -1
    curve = pd.DataFrame({"threshold": [None, *(sign * thr).round(10)], "sensitivity": [0.0, *tpr.round(6)],
                          "fpr": [0.0, *fpr.round(6)], "specificity": [1.0, *(1 - fpr).round(6)]})
    write_table("curve", curve)
    b = int(np.argmax(tpr - fpr))              # first (highest) threshold reaching the maximum J
    write_table("summary", pd.DataFrame([{
        "auc": r(auc), "auc_ci_lower": r(lo), "auc_ci_upper": r(hi), "auc_se": r(np.sqrt(var)),
        "youden_threshold": r(sign * thr[b]), "youden_j": r(tpr[b] - fpr[b]), "sensitivity_at_threshold": r(tpr[b]),
        "specificity_at_threshold": r(1 - fpr[b]), "n_diseased": int(len(pos)), "n_healthy": int(len(neg))}]))
    print(f"AUC {auc:.3f} ({lo:.3f}-{hi:.3f}) from {len(pos)} diseased and {len(neg)} healthy subjects")


if __name__ == "__main__":
    run(main)
