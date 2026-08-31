"""Writes the golden tests of the medical pack's tools (packs/medical/tools/*/tests/).

Expected values come from published results (Freireich/Gehan remission data, Shrout & Fleiss 1979, the BCG vaccine
meta-analysis as reported by metafor) or are computed here independently of the tools (statsmodels' PHReg for Cox,
statsmodels' Wilson intervals, explicit DeLong structural components), so a test fails if a tool is wrong.

Run from the repository root: python packs/medical/tests_fixtures.py
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import numpy as np
import pandas as pd

TOOLS = Path(__file__).parent / "tools"


def case(tool: str, name: str, description: str, inputs: dict, params: dict, expected: dict, files: dict) -> None:
    d = TOOLS / tool / "tests" / name
    d.mkdir(parents=True, exist_ok=True)
    for fname, obj in files.items():
        if isinstance(obj, pd.DataFrame):
            obj.to_csv(d / fname, index=False)
        elif isinstance(obj, bytes):
            (d / fname).parent.mkdir(parents=True, exist_ok=True)
            (d / fname).write_bytes(obj)
    (d / "case.json").write_text(json.dumps({"description": description, "inputs": inputs, "params": params,
                                             "expected": expected}, indent=1), encoding="utf-8")


# ─── survival: Freireich 1963 6-MP remission data (as tabulated by Gehan 1965) ─────────────────────────────
MP = [(6, 1), (6, 1), (6, 1), (6, 0), (7, 1), (9, 0), (10, 1), (10, 0), (11, 0), (13, 1), (16, 1), (17, 0), (19, 0), (20, 0),
      (22, 1), (23, 1), (25, 0), (32, 0), (32, 0), (34, 0), (35, 0)]
PL = [(t, 1) for t in (1, 1, 2, 2, 3, 4, 4, 5, 5, 8, 8, 8, 8, 11, 11, 12, 12, 15, 17, 22, 23)]
gehan = pd.DataFrame([{"weeks": t, "relapse": e, "arm": "6-MP"} for t, e in MP] + [{"weeks": t, "relapse": e, "arm": "placebo"} for t, e in PL])


def km(rows):
    s, out = 1.0, {}
    times = sorted({t for t, e in rows if e})
    for t in times:
        n = sum(1 for u, _ in rows if u >= t)
        d = sum(1 for u, e in rows if u == t and e)
        s *= 1 - d / n
        out[t] = s
    return out


def logrank(a, b):
    times = sorted({t for t, e in a + b if e})
    o_minus_e, var = 0.0, 0.0
    for t in times:
        na, nb = sum(u >= t for u, _ in a), sum(u >= t for u, _ in b)
        da, db = sum(u == t and e for u, e in a), sum(u == t and e for u, e in b)
        n, d = na + nb, da + db
        o_minus_e += da - d * na / n
        var += d * (na / n) * (nb / n) * (n - d) / (n - 1) if n > 1 else 0
    return o_minus_e ** 2 / var


km_mp, km_pl = km(MP), km(PL)
chi2 = logrank(MP, PL)
assert abs(chi2 - 16.79) < 0.01, chi2           # the published log-rank statistic for these data
curves = pd.DataFrame([{"group": "6-MP", "time": t, "survival": s} for t, s in km_mp.items()]
                      + [{"group": "placebo", "time": t, "survival": s} for t, s in km_pl.items()])
case("km_survival", "gehan_remission", "Freireich 6-MP vs placebo: medians 23 and 8 weeks, log-rank chi-square 16.79",
     {"data": "data.csv"}, {"time": "weeks", "event": "relapse", "group": "arm"},
     {"curves": {"file": "curves_expected.csv", "key": ["group", "time"], "columns": ["survival"], "rtol": 1e-5, "atol": 1e-6},
      "summary": {"file": "summary_expected.csv", "key": "group", "columns": ["n", "events", "median", "logrank_chi2"], "rtol": 1e-4}},
     {"data.csv": gehan, "curves_expected.csv": curves,
      "summary_expected.csv": pd.DataFrame([{"group": "6-MP", "n": 21, "events": 9, "median": 23, "logrank_chi2": chi2},
                                            {"group": "placebo", "n": 21, "events": 21, "median": 8, "logrank_chi2": chi2}])})

from statsmodels.duration.hazard_regression import PHReg  # noqa: E402 — an independent Cox implementation

ph = PHReg(gehan["weeks"], (gehan["arm"] == "placebo").astype(float).to_numpy()[:, None], status=gehan["relapse"], ties="efron").fit()
coef = float(ph.params[0])
case("cox_regression", "gehan_remission", "Placebo vs 6-MP hazard ratio (Efron ties), checked against statsmodels PHReg",
     {"data": "data.csv"}, {"time": "weeks", "event": "relapse", "covariates": ["arm"]},
     {"hazard_ratios": {"file": "hr_expected.csv", "key": "term", "columns": ["coef", "hazard_ratio", "se"], "rtol": 2e-3}},
     {"data.csv": gehan, "hr_expected.csv": pd.DataFrame([{"term": "arm=placebo (vs 6-MP)", "coef": coef, "hazard_ratio": math.exp(coef),
                                                          "se": float(ph.bse[0])}])})

# ─── ROC: a hand-countable example (27 of 30 pairs ordered correctly) ─────────────────────────────────────
pos, neg = [0.9, 0.8, 0.7, 0.55, 0.4], [0.6, 0.5, 0.35, 0.3, 0.2, 0.1]
psi = lambda x, y: 1.0 if x > y else 0.5 if x == y else 0.0  # noqa: E731
v10 = [np.mean([psi(x, y) for y in neg]) for x in pos]
v01 = [np.mean([psi(x, y) for x in pos]) for y in neg]
auc = float(np.mean(v10))
se = math.sqrt(np.var(v10, ddof=1) / len(pos) + np.var(v01, ddof=1) / len(neg))
assert abs(auc - 0.9) < 1e-12
case("roc_analysis", "hand_counted", "AUC 27/30 = 0.9; best Youden J at threshold 0.4 (sensitivity 1, specificity 4/6)",
     {"data": "data.csv"}, {"score": "score", "truth": "disease"},
     {"summary": {"file": "summary_expected.csv", "columns": ["auc", "auc_se", "youden_threshold", "sensitivity_at_threshold",
                                                             "specificity_at_threshold", "n_diseased", "n_healthy"], "rtol": 1e-5}},
     {"data.csv": pd.DataFrame({"score": pos + neg, "disease": [1] * 5 + [0] * 6}),
      "summary_expected.csv": pd.DataFrame([{"auc": 0.9, "auc_se": se, "youden_threshold": 0.4, "sensitivity_at_threshold": 1.0,
                                             "specificity_at_threshold": 4 / 6, "n_diseased": 5, "n_healthy": 6}])})

# ─── 2x2 diagnostic accuracy: TP 90, FN 10, FP 20, TN 80 ──────────────────────────────────────────────────
from statsmodels.stats.proportion import proportion_confint  # noqa: E402

two = pd.DataFrame({"disease": [1] * 100 + [0] * 100, "test": [1] * 90 + [0] * 10 + [1] * 20 + [0] * 80})
rows = []
for name, k, n in (("sensitivity", 90, 100), ("specificity", 80, 100), ("ppv", 90, 110), ("npv", 80, 90), ("accuracy", 170, 200)):
    lo, hi = proportion_confint(k, n, alpha=0.05, method="wilson")
    rows.append({"metric": name, "value": k / n, "ci_lower": lo, "ci_upper": hi})
se_lr = math.sqrt(1 / 90 - 1 / 100 + 1 / 20 - 1 / 100)
rows.append({"metric": "lr_positive", "value": 4.5, "ci_lower": 4.5 * math.exp(-1.959964 * se_lr), "ci_upper": 4.5 * math.exp(1.959964 * se_lr)})
se_dor = math.sqrt(1 / 90 + 1 / 20 + 1 / 10 + 1 / 80)
rows.append({"metric": "diagnostic_odds_ratio", "value": 36.0, "ci_lower": 36 * math.exp(-1.959964 * se_dor), "ci_upper": 36 * math.exp(1.959964 * se_dor)})
case("diagnostic_accuracy", "two_by_two", "Sensitivity 0.9, specificity 0.8, PPV 0.818, NPV 0.889, LR+ 4.5, DOR 36 (Wilson CIs from statsmodels)",
     {"data": "data.csv"}, {"truth": "disease", "test": "test"},
     {"metrics": {"file": "metrics_expected.csv", "key": "metric", "columns": ["value", "ci_lower", "ci_upper"], "rtol": 1e-4}},
     {"data.csv": two, "metrics_expected.csv": pd.DataFrame(rows)})

# ─── calibration: ten risk groups whose observed rates equal their predicted risks ────────────────────────
p_levels = [0.05 + 0.1 * i for i in range(10)]
cal = pd.DataFrame([{"risk": p, "event": int(j < round(p * 20))} for p in p_levels for j in range(20)])
brier = float(np.mean((cal["risk"] - cal["event"]) ** 2))
case("calibration", "perfect_groups", "Observed = predicted in every risk group: O/E 1, groups match exactly",
     {"data": "data.csv"}, {"probability": "risk", "outcome": "event", "groups": 10},
     {"groups": {"file": "groups_expected.csv", "key": "group", "columns": ["n", "mean_predicted", "observed_rate"], "rtol": 1e-6},
      "summary": {"file": "summary_expected.csv", "key": "measure", "columns": ["value"], "rtol": 1e-6}},
     {"data.csv": cal,
      "groups_expected.csv": pd.DataFrame([{"group": i + 1, "n": 20, "mean_predicted": p, "observed_rate": round(p * 20) / 20}
                                           for i, p in enumerate(p_levels)]),
      "summary_expected.csv": pd.DataFrame([{"measure": "brier_score", "value": brier}, {"measure": "observed_expected_ratio", "value": 1.0},
                                            {"measure": "events", "value": 100}])})

# ─── Table 1 ──────────────────────────────────────────────────────────────────────────────────────────────
rng = np.random.default_rng(1)
t1 = pd.DataFrame({"age": rng.normal(60, 10, 40).round(1), "sex": rng.choice(["F", "M"], 40), "arm": ["A"] * 20 + ["B"] * 20})
case("table_one", "two_arms", "Structure of Table 1 by arm: the variables, Overall and both arms, with p-values",
     {"data": "data.csv"}, {"columns": ["age", "sex"], "group": "arm"},
     {"table": {"has_columns": ["variable", "level", "Overall", "A", "B"], "min_rows": 4,
                "contains": {"variable": ["age", "sex"]}}},
     {"data.csv": t1})

# ─── agreement ────────────────────────────────────────────────────────────────────────────────────────────
kap = pd.DataFrame([{"a": "yes", "b": "yes"}] * 20 + [{"a": "yes", "b": "no"}] * 5 + [{"a": "no", "b": "yes"}] * 10 + [{"a": "no", "b": "no"}] * 15)
case("agreement", "cohen_kappa", "Observed agreement 0.7, chance 0.5: kappa 0.4",
     {"data": "data.csv"}, {"raters": ["a", "b"], "method": "kappa"},
     {"results": {"file": "expected.csv", "key": "measure", "columns": ["value"], "rtol": 1e-6}},
     {"data.csv": kap, "expected.csv": pd.DataFrame([{"measure": "cohen_kappa", "value": 0.4}])})

sf = np.array([[9, 2, 5, 8], [6, 1, 3, 2], [8, 4, 6, 8], [7, 1, 2, 6], [10, 5, 6, 9], [6, 2, 4, 7]], dtype=float)
n_s, k_r = sf.shape
grand = sf.mean()
bms = k_r * ((sf.mean(1) - grand) ** 2).sum() / (n_s - 1)
jms = n_s * ((sf.mean(0) - grand) ** 2).sum() / (k_r - 1)
wms = ((sf - sf.mean(1, keepdims=True)) ** 2).sum() / (n_s * (k_r - 1))
ems = (((sf - sf.mean(1, keepdims=True) - sf.mean(0, keepdims=True) + grand) ** 2).sum()) / ((n_s - 1) * (k_r - 1))
icc = {"ICC1": (bms - wms) / (bms + (k_r - 1) * wms), "ICC2": (bms - ems) / (bms + (k_r - 1) * ems + k_r * (jms - ems) / n_s),
       "ICC3": (bms - ems) / (bms + (k_r - 1) * ems), "ICC1k": (bms - wms) / bms,
       "ICC2k": (bms - ems) / (bms + (jms - ems) / n_s), "ICC3k": (bms - ems) / bms}
for k_, published in {"ICC1": 0.17, "ICC2": 0.29, "ICC3": 0.71, "ICC1k": 0.44, "ICC2k": 0.62, "ICC3k": 0.91}.items():
    assert abs(icc[k_] - published) < 0.006, (k_, icc[k_])      # Shrout & Fleiss 1979, Table 4
case("agreement", "icc_shrout_fleiss", "Shrout & Fleiss (1979) six subjects, four judges: ICC(1,1) .17 … ICC(3,k) .91",
     {"data": "data.csv"}, {"raters": ["j1", "j2", "j3", "j4"], "method": "icc"},
     {"results": {"file": "expected.csv", "key": "measure", "columns": ["value"], "rtol": 1e-4}},
     {"data.csv": pd.DataFrame(sf, columns=["j1", "j2", "j3", "j4"]),
      "expected.csv": pd.DataFrame([{"measure": k_, "value": v} for k_, v in icc.items()])})

a_, b_ = np.array([10, 12, 11, 14, 13.0]), np.array([9, 12, 12, 13, 11.0])
d_ = a_ - b_
case("agreement", "bland_altman", "Bias 0.6; limits of agreement 0.6 ± 1.96 SD of differences",
     {"data": "data.csv"}, {"raters": ["method_a", "method_b"], "method": "bland_altman"},
     {"results": {"file": "expected.csv", "key": "measure", "columns": ["value"], "rtol": 1e-6}},
     {"data.csv": pd.DataFrame({"method_a": a_, "method_b": b_}),
      "expected.csv": pd.DataFrame([{"measure": "bias (mean difference)", "value": d_.mean()},
                                    {"measure": "lower limit of agreement", "value": d_.mean() - 1.96 * d_.std(ddof=1)},
                                    {"measure": "upper limit of agreement", "value": d_.mean() + 1.96 * d_.std(ddof=1)}])})

# ─── sample size ──────────────────────────────────────────────────────────────────────────────────────────
z = 1.959963984540054 + 0.8416212335729143
events = 4 * z ** 2 / math.log(0.7) ** 2
case("sample_size", "two_proportions", "60% vs 40%, alpha 0.05 two-sided, power 0.8: 97 per group",
     {}, {"design": "two_proportions", "p1": 0.6, "p2": 0.4},
     {"result": {"file": "expected.csv", "key": "quantity", "columns": ["value"], "rtol": 0}},
     {"expected.csv": pd.DataFrame([{"quantity": "n_group1", "value": 97}, {"quantity": "total", "value": 194}])})
case("sample_size", "two_means", "Cohen's d 0.5, alpha 0.05, power 0.8: 64 per group (Cohen 1988)",
     {}, {"design": "two_means", "difference": 5, "sd": 10},
     {"result": {"file": "expected.csv", "key": "quantity", "columns": ["value"], "rtol": 0}},
     {"expected.csv": pd.DataFrame([{"quantity": "n_group1", "value": 64}, {"quantity": "n_group2", "value": 64}])})
case("sample_size", "logrank", "Hazard ratio 0.7, 1:1, alpha 0.05, power 0.8: Schoenfeld gives 247 events",
     {}, {"design": "survival_logrank", "hazard_ratio": 0.7, "event_probability": 0.5},
     {"result": {"file": "expected.csv", "key": "quantity", "columns": ["value"], "rtol": 0}},
     {"expected.csv": pd.DataFrame([{"quantity": "events_required", "value": math.ceil(events)},
                                    {"quantity": "total_subjects", "value": math.ceil(events / 0.5)}])})

# ─── meta-analysis: BCG vaccine trials (13 studies), as reported by metafor ──────────────────────────────
bcg = pd.DataFrame([
    ("Aronson 1948", 4, 119, 11, 128), ("Ferguson & Simes 1949", 6, 300, 29, 274), ("Rosenthal 1960", 3, 228, 11, 209),
    ("Hart & Sutherland 1977", 62, 13536, 248, 12619), ("Frimodt-Moller 1973", 33, 5036, 47, 5761),
    ("Stein & Aronson 1953", 180, 1361, 372, 1079), ("Vandiviere 1973", 8, 2537, 10, 619), ("TPT Madras 1980", 505, 87886, 499, 87892),
    ("Coetzee & Berjak 1968", 29, 7470, 45, 7232), ("Rosenthal 1961", 17, 1699, 65, 1600), ("Comstock 1974", 186, 50448, 141, 27197),
    ("Comstock & Webster 1969", 5, 2493, 3, 2338), ("Comstock 1976", 27, 16886, 29, 17825)],
    columns=["trial", "tpos", "tneg", "cpos", "cneg"])
bcg["n_t"], bcg["n_c"] = bcg["tpos"] + bcg["tneg"], bcg["cpos"] + bcg["cneg"]
y = np.log((bcg.tpos / bcg.n_t) / (bcg.cpos / bcg.n_c)).to_numpy()
v = (1 / bcg.tpos - 1 / bcg.n_t + 1 / bcg.cpos - 1 / bcg.n_c).to_numpy()
w = 1 / v
q = float(np.sum(w * (y - np.sum(w * y) / np.sum(w)) ** 2))
tau2 = max(0.0, (q - 12) / (w.sum() - (w ** 2).sum() / w.sum()))
est = float(np.sum(y / (v + tau2)) / np.sum(1 / (v + tau2)))
assert abs(est + 0.7141) < 5e-4 and abs(tau2 - 0.3088) < 5e-4 and abs(q - 152.2330) < 1e-3, (est, tau2, q)   # metafor, method="DL"
for name, method, published in (("bcg_dl", "DL", {"estimate": -0.7141, "tau2": 0.3088, "I2_percent": 92.12, "Q": 152.2330}),
                                ("bcg_reml", "REML", {"estimate": -0.7145, "tau2": 0.3132, "Q": 152.2330})):
    case("meta_analysis", name, f"BCG vaccine trials, log risk ratio, random effects ({method}); values as reported by metafor",
         {"studies": "studies.csv"},
         {"study": "trial", "input": "counts", "events_treatment": "tpos", "n_treatment": "n_t", "events_control": "cpos",
          "n_control": "n_c", "measure": "RR", "tau_method": method},
         {"pooled": {"file": "expected.csv", "key": "model", "columns": list(published), "rtol": 1e-3}},
         {"studies.csv": bcg, "expected.csv": pd.DataFrame([{"model": f"random ({method})", **published}])})


# ─── imaging: NIfTI fixtures written here (little-endian NIfTI-1, single file) ────────────────────────────
def nifti(data: np.ndarray, spacing=(1.0, 1.0, 1.0)) -> bytes:
    codes = {np.dtype(np.uint8): (2, 8), np.dtype(np.int16): (4, 16), np.dtype(np.float32): (16, 32)}
    code, bits = codes[data.dtype]
    hdr = bytearray(352)
    struct.pack_into("<i", hdr, 0, 348)
    struct.pack_into("<8h", hdr, 40, 3, *data.shape, 1, 1, 1, 1)
    struct.pack_into("<hh", hdr, 70, code, bits)
    struct.pack_into("<8f", hdr, 76, 1, *spacing, 1, 1, 1, 1)
    struct.pack_into("<fff", hdr, 108, 352.0, 1.0, 0.0)
    struct.pack_into("<b", hdr, 123, 2)
    struct.pack_into("<hh", hdr, 252, 0, 1)
    struct.pack_into("<12f", hdr, 280, spacing[0], 0, 0, 0, 0, spacing[1], 0, 0, 0, 0, spacing[2], 0)
    hdr[344:348] = b"n+1\x00"
    return bytes(hdr) + np.ascontiguousarray(data.transpose(2, 1, 0)).tobytes()


labels = np.zeros((20, 20, 12), dtype=np.uint8)
labels[2:7, 2:7, 2:7] = 1          # 125 voxels of 2x2x2 mm = 1.0 mL
labels[8:18, 8:18, 1:11] = 2       # 1000 voxels = 8.0 mL
ct = np.where(labels == 1, 100, np.where(labels == 2, 50, -1000)).astype(np.float32)
case("label_volumes", "two_labels", "Label 1: 125 voxels of 8 mm³ = 1 mL, mean 100; label 2: 1000 voxels = 8 mL, mean 50",
     {"labels": "labels", "images": "images"}, {"label_names": "1=liver\n2=spleen"},
     {"volumes": {"file": "expected.csv", "key": "label", "columns": ["name", "voxels", "volume_ml", "mean_intensity", "sd_intensity"], "rtol": 1e-6}},
     {"labels/scan1.nii": nifti(labels, (2.0, 2.0, 2.0)), "images/scan1.nii": nifti(ct, (2.0, 2.0, 2.0)),
      "expected.csv": pd.DataFrame([{"label": 1, "name": "liver", "voxels": 125, "volume_ml": 1.0, "mean_intensity": 100.0, "sd_intensity": 0.0},
                                    {"label": 2, "name": "spleen", "voxels": 1000, "volume_ml": 8.0, "mean_intensity": 50.0, "sd_intensity": 0.0}])})
case("slice_preview", "three_planes", "One scan with a mask: axial, coronal and sagittal previews",
     {"volumes": "volumes", "masks": "masks"}, {"window": "soft_tissue"},
     {"previews": {"count": 3}},
     {"volumes/scan1.nii": nifti(ct, (2.0, 2.0, 2.0)), "masks/scan1.nii": nifti(labels, (2.0, 2.0, 2.0))})

print("fixtures written; log-rank", round(chi2, 3), "| Cox coef", round(coef, 4), "| DL", round(est, 4), round(tau2, 4))
