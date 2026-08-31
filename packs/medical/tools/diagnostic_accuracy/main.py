"""2x2 diagnostic accuracy with Wilson intervals (proportions) and log-method intervals (likelihood ratios, DOR)."""

import math

import pandas as pd
from are_io import ToolInputError, binary, column, need, params, r, run, table, write_table
from scipy.stats import norm


def wilson(k: int, n: int, z: float) -> tuple[float, float]:
    if n == 0:
        return float("nan"), float("nan")
    ph = k / n
    centre = (ph + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centre - half, centre + half


def log_ci(est: float, se: float, z: float) -> tuple[float, float]:
    if not (est > 0 and math.isfinite(se)):
        return float("nan"), float("nan")
    return math.exp(math.log(est) - z * se), math.exp(math.log(est) + z * se)


def main() -> None:
    p = params()
    df = table("data")
    truth = binary(column(df, need(p, "truth"), "reference column"), p.get("positive"), "reference column")
    raw = column(df, need(p, "test"), "test column")
    if p.get("threshold") not in (None, ""):
        test = (pd.to_numeric(raw, errors="coerce") >= float(p["threshold"])).astype(float).where(raw.notna())
    else:
        test = binary(raw, p.get("test_positive"), "test column")
    keep = truth.notna() & test.notna()
    y, t = truth[keep].astype(int), test[keep].astype(int)
    tp, fn = int(((t == 1) & (y == 1)).sum()), int(((t == 0) & (y == 1)).sum())
    fp, tn = int(((t == 1) & (y == 0)).sum()), int(((t == 0) & (y == 0)).sum())
    if tp + fn == 0 or fp + tn == 0:
        raise ToolInputError("the reference standard needs both diseased and non-diseased subjects")
    z = norm.ppf(1 - (1 - float(p.get("confidence") or 0.95)) / 2)
    rows = []

    def prop(name: str, k: int, n: int) -> None:
        lo, hi = wilson(k, n, z)
        rows.append({"metric": name, "value": r(k / n) if n else None, "ci_lower": r(lo), "ci_upper": r(hi), "numerator": k, "denominator": n})
    prop("sensitivity", tp, tp + fn)
    prop("specificity", tn, tn + fp)
    prop("ppv", tp, tp + fp)
    prop("npv", tn, tn + fn)
    prop("accuracy", tp + tn, tp + tn + fp + fn)
    prop("prevalence", tp + fn, tp + tn + fp + fn)
    sens, spec = tp / (tp + fn), tn / (tn + fp)
    lr_pos = sens / (1 - spec) if spec < 1 else float("inf")
    lr_neg = (1 - sens) / spec if spec > 0 else float("inf")
    se_pos = math.sqrt(1 / tp - 1 / (tp + fn) + 1 / fp - 1 / (fp + tn)) if tp and fp else float("nan")
    se_neg = math.sqrt(1 / fn - 1 / (tp + fn) + 1 / tn - 1 / (fp + tn)) if fn and tn else float("nan")
    for name, est, se in (("lr_positive", lr_pos, se_pos), ("lr_negative", lr_neg, se_neg)):
        lo, hi = log_ci(est, se, z)
        rows.append({"metric": name, "value": r(est) if math.isfinite(est) else None, "ci_lower": r(lo), "ci_upper": r(hi)})
    if tp and fp and fn and tn:
        dor = (tp * tn) / (fp * fn)
        lo, hi = log_ci(dor, math.sqrt(1 / tp + 1 / fp + 1 / fn + 1 / tn), z)
        rows.append({"metric": "diagnostic_odds_ratio", "value": r(dor), "ci_lower": r(lo), "ci_upper": r(hi)})
    write_table("metrics", pd.DataFrame(rows))
    write_table("confusion", pd.DataFrame([{"cell": "TP", "count": tp}, {"cell": "FP", "count": fp},
                                           {"cell": "FN", "count": fn}, {"cell": "TN", "count": tn}]))
    print(f"sensitivity {sens:.3f}, specificity {spec:.3f} (TP {tp}, FP {fp}, FN {fn}, TN {tn})")


if __name__ == "__main__":
    run(main)
