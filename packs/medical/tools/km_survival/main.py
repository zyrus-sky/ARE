"""Kaplan-Meier curves, median survival and the log-rank test (lifelines)."""

import numpy as np
import pandas as pd
from are_io import binary, column, need, params, r, run, table, write_table
from lifelines import KaplanMeierFitter
from lifelines.statistics import multivariate_logrank_test
from lifelines.utils import median_survival_times


def main() -> None:
    p = params()
    df = table("data")
    t = pd.to_numeric(column(df, need(p, "time", "follow-up time column"), "time column"), errors="coerce")
    e = binary(column(df, need(p, "event", "event column"), "event column"), p.get("event_value"), "event column")
    g = column(df, p["group"], "group column").astype(str) if p.get("group") else pd.Series(["all"] * len(df), index=df.index)
    keep = t.notna() & e.notna() & (t >= 0)
    if (~keep).any():
        print(f"{int((~keep).sum())} row(s) without a valid time or event were left out")
    t, e, g = t[keep], e[keep].astype(int), g[keep]
    alpha = 1 - float(p.get("confidence") or 0.95)
    curves, summary = [], []
    for name in sorted(g.unique()):
        m = g == name
        kmf = KaplanMeierFitter(alpha=alpha).fit(t[m], e[m], label=str(name))
        sf = kmf.survival_function_.iloc[:, 0]
        ci = kmf.confidence_interval_survival_function_
        events = kmf.event_table
        for time in sf.index:
            curves.append({"group": name, "time": float(time), "survival": r(sf[time]), "ci_lower": r(ci.loc[time].iloc[0]),
                           "ci_upper": r(ci.loc[time].iloc[1]),
                           "at_risk": int(events.loc[time, "at_risk"]) if time in events.index else None,
                           "events": int(events.loc[time, "observed"]) if time in events.index else 0})
        median = kmf.median_survival_time_
        mci = median_survival_times(kmf.confidence_interval_)
        finite = lambda v: r(v) if np.isfinite(v) else None  # noqa: E731 — "not reached" stays empty
        summary.append({"group": name, "n": int(m.sum()), "events": int(e[m].sum()), "median": finite(median),
                        "median_ci_lower": finite(mci.iloc[0, 0]), "median_ci_upper": finite(mci.iloc[0, 1])})
    if g.nunique() > 1:
        lr = multivariate_logrank_test(t, g, e)
        for s in summary:
            s.update(logrank_chi2=r(lr.test_statistic), logrank_df=int(g.nunique() - 1), logrank_p=r(lr.p_value, 10))
    write_table("curves", pd.DataFrame(curves))
    write_table("summary", pd.DataFrame(summary))
    print(f"{len(summary)} group(s), {int(e.sum())} events in {len(t)} subjects")


if __name__ == "__main__":
    run(main)
