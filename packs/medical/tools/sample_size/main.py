"""Sample size and power (statsmodels power classes; Schoenfeld's formula for the log-rank test)."""

import math

import numpy as np
import pandas as pd
from are_io import ToolInputError, params, r, run, write_table
from scipy.stats import norm
from statsmodels.stats.power import NormalIndPower, TTestIndPower, TTestPower
from statsmodels.stats.proportion import proportion_effectsize


def main() -> None:
    p = params()
    design = p.get("design") or "two_proportions"
    alpha, power, ratio = float(p.get("alpha") or 0.05), float(p.get("power") or 0.8), float(p.get("ratio") or 1.0)
    alt = "two-sided" if p.get("two_sided", True) else "larger"
    dropout = float(p.get("dropout") or 0.0)
    rows: list[tuple[str, object]] = [("design", design), ("alpha", alpha), ("power", power)]
    curve = []
    if design == "survival_logrank":
        hr, pe = float(p.get("hazard_ratio") or 0.7), float(p.get("event_probability") or 0.5)
        if hr == 1:
            raise ToolInputError("a hazard ratio of 1 means no difference to detect")
        alloc = 1 / (1 + ratio)                     # share in group 1
        za = norm.ppf(1 - alpha / (2 if alt == "two-sided" else 1))
        zb = norm.ppf(power)
        events = (za + zb) ** 2 / (alloc * (1 - alloc) * math.log(hr) ** 2)
        total = events / pe
        rows += [("hazard_ratio", hr), ("events_required", math.ceil(events)), ("total_subjects", math.ceil(total)),
                 ("total_with_dropout", math.ceil(total / (1 - dropout)))]
        for e in np.linspace(max(events * 0.3, 4), events * 2, 25):
            curve.append({"events": int(round(e)), "power": r(norm.cdf(math.sqrt(e * alloc * (1 - alloc)) * abs(math.log(hr)) - za))})
    else:
        if design == "two_proportions":
            p1, p2 = float(p.get("p1")), float(p.get("p2"))
            effect, solver = proportion_effectsize(p1, p2), NormalIndPower()
            rows += [("p1", p1), ("p2", p2), ("cohen_h", r(effect))]
        elif design == "two_means":
            effect, solver = float(p.get("difference")) / float(p.get("sd")), TTestIndPower()
            rows += [("cohen_d", r(effect))]
        elif design == "paired_means":
            effect, solver = float(p.get("difference")) / float(p.get("sd")), TTestPower()
            rows += [("cohen_dz", r(effect))]
        else:
            raise ToolInputError(f"unknown design {design}")
        if effect == 0:
            raise ToolInputError("the two groups are identical: there is no difference to detect")
        kw = {} if design == "paired_means" else {"ratio": ratio}
        n1 = solver.solve_power(effect_size=abs(effect), alpha=alpha, power=power, alternative=alt, **kw)
        n1c = math.ceil(n1 - 1e-9)
        if design == "paired_means":
            rows += [("pairs", n1c), ("pairs_with_dropout", math.ceil(n1c / (1 - dropout)))]
        else:
            n2c = math.ceil(n1c * ratio - 1e-9)
            rows += [("n_group1", n1c), ("n_group2", n2c), ("total", n1c + n2c),
                     ("total_with_dropout", math.ceil((n1c + n2c) / (1 - dropout)))]
        for n in np.unique(np.linspace(max(2, n1 * 0.3), n1 * 2, 25).round().astype(int)):
            curve.append({"n_per_group": int(n), "power": r(solver.power(effect_size=abs(effect), nobs1=n, alpha=alpha, alternative=alt, **kw))})
    write_table("result", pd.DataFrame([{"quantity": k, "value": str(v)} for k, v in rows]))
    write_table("power_curve", pd.DataFrame(curve))
    print("; ".join(f"{k}={v}" for k, v in rows[3:]))


if __name__ == "__main__":
    run(main)
