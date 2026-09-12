"""Writes the golden tests of the psychology pack (packs/psychology/tools/<tool>/tests/<case>/).

Expected values never come from the tool under test:
- scale scores: computed by hand in this file;
- reliability: Cronbach's alpha, standardised alpha, corrected item-total correlations and alpha-if-dropped from their
  closed-form formulas (numpy); omega against the population value of the one-factor model the data were drawn from;
- EFA and mediation: data simulated from known parameters, which the tools must recover;
- CFA and measurement invariance: the Holzinger-Swineford (1939) data against the lavaan tutorial
  (https://lavaan.ugent.be/tutorial/cfa.html, /groups.html);
- mixed model: lme4's sleepstudy against Bates et al. (2015), J Stat Softw 67(1), Table/summary of fm1;
- power: Cohen (1988), computed independently with statsmodels and the correlation test's formula.
The two published datasets were exported from the lavaan and lme4 packages (data/ folder of this script's input).

Run from the repository root: python packs/psychology/tests_fixtures.py <folder with hs1939.csv and sleepstudy.csv>
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).parent / "tools"


def case(tool: str, name: str, description: str, inputs: dict, params: dict, expected: dict, files: dict) -> None:
    d = ROOT / tool / "tests" / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    for fname, content in files.items():
        if isinstance(content, pd.DataFrame):
            content.to_csv(d / fname, index=False)
        elif isinstance(content, Path):
            shutil.copyfile(content, d / fname)
        else:
            (d / fname).write_text(content, encoding="utf-8")
    (d / "case.json").write_text(json.dumps({"description": description, "inputs": inputs, "params": params, "expected": expected},
                                            indent=1), encoding="utf-8")


# ─── scale scores (hand-computed) ─────────────────────────────────────────────
likert = pd.DataFrame({"id": [1, 2, 3, 4, 5], "q1": [4, 1, 3, None, 5], "q2": [2, 5, None, None, 1],
                       "q3": [5, 2, 4, 5, 5], "q4": [1, 4, 2, 5, 1]})
# reversed (1-5 scale): q2' = 6 - q2, q4' = 6 - q4
#   1: 4, 4, 5, 5 -> mean 4.5        2: 1, 1, 2, 2 -> 1.5        3: 3, -, 4, 4 -> 11/3 (3 of 4 answered)
#   4: -, -, 5, 1 -> 2 of 4 answered, below 0.75 -> empty          5: 5, 5, 5, 5 -> 5
case("scale_scores", "likert_reverse", "Hand-computed: two reverse-keyed items, one missing answer (scored), two missing (not scored)",
     {"data": "data.csv"},
     {"items": ["q1", "q2", "q3", "q4"], "reverse": ["q2", "q4"], "scale_min": 1, "scale_max": 5, "method": "mean",
      "min_answered": 0.75, "score_name": "anxiety"},
     {"scores": {"file": "scores_expected.csv", "key": "id", "columns": ["anxiety"], "rtol": 1e-5},
      "summary": {"rows": 1, "contains": {"n_scored": ["4"]}}},
     {"data.csv": likert, "scores_expected.csv": "id,anxiety\n1,4.5\n2,1.5\n3,3.666667\n4,\n5,5\n"})
case("scale_scores", "prorated_sum", "Hand-computed prorated sums: the mean of the answered items times the number of items",
     {"data": "data.csv"},
     {"items": ["q1", "q2", "q3", "q4"], "reverse": ["q2", "q4"], "scale_min": 1, "scale_max": 5, "method": "sum",
      "min_answered": 0.75, "score_name": "total"},
     {"scores": {"file": "scores_expected.csv", "key": "id", "columns": ["total"], "rtol": 1e-5}},
     {"data.csv": likert, "scores_expected.csv": "id,total\n1,18\n2,6\n3,14.666667\n4,\n5,20\n"})

# ─── reliability (closed form; omega against the population value) ──────────
rng = np.random.default_rng(20261004)
lam = np.array([0.8, 0.7, 0.7, 0.6, 0.6, 0.5])
n = 3000
eta = rng.standard_normal(n)
X = np.round(eta[:, None] * lam + rng.standard_normal((n, lam.size)) * np.sqrt(1 - lam ** 2), 3)
items = [f"i{j + 1}" for j in range(lam.size)]
rel = pd.DataFrame(X, columns=items)
Xr = rel.to_numpy()


def alpha(M: np.ndarray) -> float:
    k = M.shape[1]
    return k / (k - 1) * (1 - M.var(axis=0, ddof=1).sum() / M.sum(axis=1).var(ddof=1))


R = np.corrcoef(Xr, rowvar=False)
rbar = R[np.triu_indices_from(R, 1)].mean()
k = Xr.shape[1]
omega_pop = lam.sum() ** 2 / (lam.sum() ** 2 + (1 - lam ** 2).sum())   # 0.8169
item_rows = []
for j, name in enumerate(items):
    rest = np.delete(Xr, j, axis=1)
    item_rows.append({"item": name, "r_drop": np.corrcoef(Xr[:, j], rest.sum(axis=1))[0, 1], "alpha_if_dropped": alpha(rest)})
case("reliability", "one_factor_closed_form",
     f"Six items drawn from a one-factor model (n = {n}); alpha, standardised alpha, corrected item-total correlations and "
     f"alpha-if-dropped from their closed-form formulas; omega within 0.02 of the population value {omega_pop:.4f}",
     {"data": "data.csv"}, {"items": items},
     {"summary": {"file": "summary_expected.csv", "columns": ["alpha", "std_alpha", "average_r"], "rtol": 1e-5,
                  "range": {"omega_total": [round(omega_pop - 0.02, 4), round(omega_pop + 0.02, 4)]}},
      "items": {"file": "items_expected.csv", "key": "item", "columns": ["r_drop", "alpha_if_dropped"], "rtol": 1e-5}},
     {"data.csv": rel,
      "summary_expected.csv": pd.DataFrame([{"alpha": alpha(Xr), "std_alpha": k * rbar / (1 + (k - 1) * rbar), "average_r": rbar}]),
      "items_expected.csv": pd.DataFrame(item_rows)})

# ─── EFA (recover a simulated two-factor structure) ──────────────────────────
rng = np.random.default_rng(1965)
L = np.array([[0.8, 0], [0.7, 0], [0.7, 0], [0.6, 0], [0, 0.75], [0, 0.7], [0, 0.6], [0, 0.6]])
phi = np.array([[1, 0.3], [0.3, 1]])
n = 1500
F = rng.multivariate_normal([0, 0], phi, size=n)
common = F @ L.T
uniq = 1 - (L ** 2).sum(axis=1)                       # simple structure: communality = squared loading
E = rng.standard_normal((n, L.shape[0])) * np.sqrt(uniq)
efa_items = [f"v{j + 1}" for j in range(L.shape[0])]
efa = pd.DataFrame(np.round(common + E, 3), columns=efa_items)
case("efa", "two_factor_simulated",
     "Eight items drawn from two correlated factors (r = 0.3, n = 1500): parallel analysis must find 2 factors and the "
     "oblimin pattern must recover every loading within 0.08 and the factor correlation within 0.06",
     {"data": "data.csv"}, {"items": efa_items, "nfactors": 0, "fm": "minres", "rotate": "oblimin", "seed": 7},
     {"loadings": {"file": "loadings_expected.csv", "key": "item", "columns": ["F1", "F2"], "rtol": 0, "atol": 0.08},
      "factor_correlations": {"file": "phi_expected.csv", "key": "factor", "columns": ["F1", "F2"], "rtol": 0, "atol": 0.06},
      "fit": {"range": {"parallel_factors": [2, 2], "n_factors": [2, 2], "kmo": [0.6, 1.0]}}},
     {"data.csv": efa,
      "loadings_expected.csv": pd.DataFrame({"item": efa_items, "F1": L[:, 0], "F2": L[:, 1]}),
      "phi_expected.csv": pd.DataFrame({"factor": ["F1", "F2"], "F1": phi[:, 0], "F2": phi[:, 1]})})

# ─── mediation (recover a simulated indirect effect) ─────────────────────────
rng = np.random.default_rng(2008)
n = 1000
x = rng.standard_normal(n)
m = 0.5 * x + rng.standard_normal(n) * 0.8
y = 0.4 * m + 0.2 * x + rng.standard_normal(n) * 0.8
med = pd.DataFrame({"stress": np.round(x, 4), "rumination": np.round(m, 4), "sleep_problems": np.round(y, 4)})
case("mediation", "simulated_known_paths",
     "Simulated X -> M -> Y (n = 1000) with a = 0.5, b = 0.4, direct 0.2: indirect 0.2 and total 0.4 recovered within 0.06",
     {"data": "data.csv"}, {"x": "stress", "m": "rumination", "y": "sleep_problems", "bootstrap": 300, "seed": 3},
     {"effects": {"file": "effects_expected.csv", "key": "effect", "columns": ["estimate"], "rtol": 0, "atol": 0.06,
                  "range": {"ci_lower": [-0.1, 0.6], "ci_upper": [0.1, 0.7]}}},
     {"data.csv": med,
      "effects_expected.csv": pd.DataFrame({"effect": ["a", "b", "direct", "indirect", "total"], "estimate": [0.5, 0.4, 0.2, 0.2, 0.4]})})

# ─── power (Cohen 1988; statsmodels and the correlation formula) ─────────────
for name, params, n_exp in (("t_two_sample_medium", {"test": "t_two_sample", "effect": 0.5, "power": 0.8}, 63.765610587854006),
                            ("correlation_medium", {"test": "correlation", "effect": 0.3, "power": 0.8}, 84.07363774429606),
                            ("anova_three_groups", {"test": "anova_oneway", "effect": 0.25, "power": 0.8, "groups": 3}, 52.39659747377437)):
    case("power_analysis", name,
         f"Cohen (1988): {params['test']} with effect {params['effect']} at power 0.80 needs {n_exp:.2f} per group "
         "(computed independently with statsmodels / the test's formula)",
         {}, {**params, "alpha": 0.05},
         {"result": {"file": "result_expected.csv", "columns": ["n_per_group", "n_per_group_rounded_up"], "rtol": 1e-4}},
         {"result_expected.csv": pd.DataFrame([{"n_per_group": n_exp, "n_per_group_rounded_up": int(np.ceil(n_exp))}])})

# ─── published datasets ───────────────────────────────────────────────────────
src = Path(sys.argv[1]) if len(sys.argv) > 1 else None
if src:
    HS_MODEL = "visual =~ x1 + x2 + x3\ntextual =~ x4 + x5 + x6\nspeed =~ x7 + x8 + x9"
    case("cfa", "holzinger_swineford",
         "Holzinger & Swineford (1939), three-factor model: values published in the lavaan tutorial (Rosseel), to 3 decimals",
         {"data": "hs1939.csv"}, {"model": HS_MODEL, "estimator": "ML"},
         {"fit": {"file": "fit_expected.csv", "columns": ["chisq", "df", "cfi", "tli", "rmsea", "rmsea_ci_lower", "rmsea_ci_upper", "srmr", "aic", "bic"],
                  "rtol": 0, "atol": 0.0006},
          "estimates": {"file": "estimates_expected.csv", "key": ["lhs", "op", "rhs"], "columns": ["est", "se"], "rtol": 0, "atol": 0.0006}},
         {"hs1939.csv": src / "hs1939.csv",
          "fit_expected.csv": "chisq,df,cfi,tli,rmsea,rmsea_ci_lower,rmsea_ci_upper,srmr,aic,bic\n85.306,24,0.931,0.896,0.092,0.071,0.114,0.065,7517.490,7595.339\n",
          "estimates_expected.csv": "lhs,op,rhs,est,se\nvisual,=~,x2,0.554,0.100\nvisual,=~,x3,0.729,0.109\ntextual,=~,x5,1.113,0.065\n"
                                    "textual,=~,x6,0.926,0.055\nspeed,=~,x8,1.180,0.165\nspeed,=~,x9,1.082,0.151\n"
                                    "visual,~~,textual,0.408,0.074\nvisual,~~,speed,0.262,0.056\ntextual,~~,speed,0.173,0.049\n"})
    case("measurement_invariance", "holzinger_swineford_by_school",
         "Holzinger & Swineford (1939) by school: configural, metric and scalar chi-squares and the difference tests "
         "published in the lavaan tutorial",
         {"data": "hs1939.csv"}, {"model": HS_MODEL, "group": "school", "up_to": "scalar"},
         {"models": {"file": "models_expected.csv", "key": "model", "columns": ["chisq", "df", "aic", "bic"], "rtol": 0, "atol": 0.051},
          "comparisons": {"file": "comparisons_expected.csv", "key": "comparison", "columns": ["chisq_diff", "df_diff", "p"],
                          "rtol": 0.0005, "atol": 1e-9}},
         {"hs1939.csv": src / "hs1939.csv",
          "models_expected.csv": "model,chisq,df,aic,bic\nconfigural,115.85,48,7484.4,7706.8\nmetric,124.04,54,7480.6,7680.8\nscalar,164.10,60,7508.6,7686.6\n",
          "comparisons_expected.csv": "comparison,chisq_diff,df_diff,p\nmetric vs configural,8.192,6,0.2244\nscalar vs metric,40.059,6,4.435e-07\n"})
    case("mixed_model", "sleepstudy_bates_2015",
         "lme4 sleepstudy, Reaction ~ Days + (Days | Subject), REML: fixed effects, random-effect SDs and the residual SD "
         "as published by Bates et al. (2015); Satterthwaite df of the Days effect = 17",
         {"data": "sleepstudy.csv"}, {"formula": "Reaction ~ Days + (Days | Subject)", "estimation": "REML"},
         {"fixed": {"file": "fixed_expected.csv", "key": "term", "columns": ["estimate", "se"], "rtol": 0, "atol": 0.0006,
                    "range": {"df": [16.9, 17.1]}},
          "random": {"file": "random_expected.csv", "key": ["group", "term"], "columns": ["sd"], "rtol": 0, "atol": 0.0006},
          "fit": {"range": {"reml_criterion": [1743.55, 1743.65]}}},
         {"sleepstudy.csv": src / "sleepstudy.csv",
          "fixed_expected.csv": "term,estimate,se\n(Intercept),251.405,6.825\nDays,10.467,1.546\n",
          "random_expected.csv": "group,term,sd\nSubject,(Intercept),24.741\nSubject,Days,5.922\nResidual,Residual,25.592\n"})
print("ok")
