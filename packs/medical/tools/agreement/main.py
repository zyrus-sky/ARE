"""Agreement: Cohen's / weighted / Fleiss' kappa, intraclass correlation (pingouin), Bland-Altman."""

import math

import numpy as np
import pandas as pd
import pingouin as pg
from are_io import ToolInputError, column, need, params, r, run, table, write_table
from scipy.stats import norm, t as student_t
from sklearn.metrics import cohen_kappa_score
from statsmodels.stats.inter_rater import aggregate_raters, fleiss_kappa


# pingouin labels (McGraw & Wong 1996 in 0.7+, Shrout & Fleiss before) -> (Shrout-Fleiss name, McGraw-Wong name, meaning)
ICC_FORMS = {}
for sf_name, mw_name, what in (
        ("ICC1", "ICC(1,1)", "one-way random effects, single rater"),
        ("ICC2", "ICC(A,1)", "two-way random effects, absolute agreement, single rater"),
        ("ICC3", "ICC(C,1)", "two-way mixed effects, consistency, single rater"),
        ("ICC1k", "ICC(1,k)", "one-way random effects, mean of k raters"),
        ("ICC2k", "ICC(A,k)", "two-way random effects, absolute agreement, mean of k raters"),
        ("ICC3k", "ICC(C,k)", "two-way mixed effects, consistency, mean of k raters")):
    ICC_FORMS[sf_name] = ICC_FORMS[mw_name] = (sf_name, mw_name, what)


def kappa_rows(a: pd.Series, b: pd.Series, weights: str | None) -> list[dict]:
    k = cohen_kappa_score(a.astype(str), b.astype(str), weights=weights) if weights is None else \
        cohen_kappa_score(a.astype(float), b.astype(float), weights=weights)
    n = len(a)
    po = float((a.astype(str) == b.astype(str)).mean())
    cats = sorted(set(a.astype(str)) | set(b.astype(str)))
    pe = sum((a.astype(str) == c).mean() * (b.astype(str) == c).mean() for c in cats)
    se = math.sqrt(po * (1 - po) / (n * (1 - pe) ** 2)) if pe < 1 else float("nan")
    name = {None: "cohen_kappa", "linear": "weighted_kappa_linear", "quadratic": "weighted_kappa_quadratic"}[weights]
    detail = f"observed agreement {po:.3f}" + (f", chance agreement {pe:.3f}" if weights is None else "")
    lo, hi = (k - 1.96 * se, k + 1.96 * se) if weights is None else (float("nan"), float("nan"))
    return [{"measure": name, "value": r(k), "ci_lower": r(lo), "ci_upper": r(hi), "detail": detail}]


def main() -> None:
    p = params()
    df = table("data")
    raters = need(p, "raters", "two or more rater columns")
    raters = [raters] if isinstance(raters, str) else list(raters)
    if len(raters) < 2:
        raise ToolInputError("choose at least two rater or method columns")
    data = pd.concat([column(df, c, "rater column") for c in raters], axis=1).dropna()
    numeric = all(pd.api.types.is_numeric_dtype(data[c]) for c in raters)
    method = p.get("method") or "auto"
    if method == "auto":
        method = ("icc" if numeric and data.nunique().max() > 10 else "fleiss_kappa" if len(raters) > 2 else "kappa")
    rows: list[dict] = []
    if method in ("kappa", "weighted_kappa_linear", "weighted_kappa_quadratic"):
        if len(raters) != 2:
            raise ToolInputError("Cohen's kappa compares exactly two raters (use Fleiss' kappa for more)")
        w = {"kappa": None, "weighted_kappa_linear": "linear", "weighted_kappa_quadratic": "quadratic"}[method]
        rows += kappa_rows(data[raters[0]], data[raters[1]], w)
    elif method == "fleiss_kappa":
        table_, _ = aggregate_raters(data.astype(str).to_numpy())
        rows.append({"measure": "fleiss_kappa", "value": r(fleiss_kappa(table_, method="fleiss")), "detail": f"{len(raters)} raters"})
    if method == "icc" or (p.get("method") in (None, "auto") and method == "icc"):
        if not numeric:
            raise ToolInputError("ICC needs numeric ratings")
        long = data.reset_index(names="subject").melt(id_vars="subject", value_vars=raters, var_name="rater", value_name="score")
        icc = pg.intraclass_corr(long, targets="subject", raters="rater", ratings="score")
        ci_col = next(c for c in icc.columns if str(c).upper().startswith("CI"))   # "CI95%" or "CI95" by version
        for _, row in icc.iterrows():
            sf_name, mw_name, what = ICC_FORMS.get(str(row["Type"]), (str(row["Type"]), str(row["Type"]), ""))
            rows.append({"measure": sf_name, "value": r(row["ICC"]), "ci_lower": r(row[ci_col][0]), "ci_upper": r(row[ci_col][1]),
                         "detail": f"{mw_name}: {what}"})
    if method == "bland_altman" or (method == "icc" and len(raters) == 2 and p.get("method") in (None, "auto")):
        a, b = data[raters[0]].astype(float), data[raters[1]].astype(float)
        d = a - b
        n, mean_d, sd = len(d), float(d.mean()), float(d.std(ddof=1))
        tq = student_t.ppf(0.975, n - 1)
        se_mean, se_loa = sd / math.sqrt(n), sd * math.sqrt(3 / n)
        for name, est, se in (("bias (mean difference)", mean_d, se_mean), ("lower limit of agreement", mean_d - 1.96 * sd, se_loa),
                              ("upper limit of agreement", mean_d + 1.96 * sd, se_loa)):
            rows.append({"measure": name, "value": r(est), "ci_lower": r(est - tq * se), "ci_upper": r(est + tq * se),
                         "detail": f"{raters[0]} - {raters[1]}, n={n}, SD of differences {sd:.4g}"})
    if not rows:
        raise ToolInputError(f"method {method} does not apply to these columns")
    write_table("results", pd.DataFrame(rows))
    print(f"{len(rows)} agreement measure(s) over {len(data)} subjects")


if __name__ == "__main__":
    run(main)
