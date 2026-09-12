"""Writes the tool manifests of the psychology pack (packs/psychology/tools/<id>/tool.json).

Run from the repository root: python packs/psychology/make_tools.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).parent / "tools"
RUNTIME = "psych-r"


def col(name, label, port="data", required=False, doc=""):
    return {"name": name, "type": "column", "label": label, "port": port, "required": required, **({"doc": doc} if doc else {})}


def cols(name, label, port="data", required=False, doc=""):
    return {"name": name, "type": "columns", "label": label, "port": port, "required": required, **({"doc": doc} if doc else {})}


def num(name, label, typ="float", default=None, lo=None, hi=None, doc=""):
    return {"name": name, "type": typ, "label": label, **({"default": default} if default is not None else {}),
            **({"min": lo, "max": hi} if lo is not None else {}), **({"doc": doc} if doc else {})}


def enum(name, label, choices, default, doc=""):
    return {"name": name, "type": "enum", "label": label, "choices": choices, "default": default, **({"doc": doc} if doc else {})}


DATA = [{"name": "data", "type": "Table", "doc": "One row per participant (or per observation for mixed models)"}]
SCALE = [num("scale_min", "Lowest answer option", default=1, doc="Used to reverse-key items: reversed = min + max - answer"),
         num("scale_max", "Highest answer option", default=5)]
PSYCH = {"text": "Revelle W. psych: Procedures for Psychological, Psychometric, and Personality Research. R package.",
         "url": "https://CRAN.R-project.org/package=psych"}
LAVAAN = {"text": "Rosseel Y. lavaan: An R package for structural equation modeling. J Stat Softw. 2012;48(2):1-36.",
          "url": "https://doi.org/10.18637/jss.v048.i02"}

TOOLS = [
    {"id": "scale_scores", "name": "Scale scores",
     "description": "Scores a questionnaire scale for every participant: reverse-keys the chosen items, then takes the mean or the (prorated) sum of the answered items, leaving the score empty when too few items were answered. Answers outside the scale range count as missing.",
     "inputs": DATA,
     "outputs": [{"name": "scores", "type": "Table", "doc": "The input table with the score column added"},
                 {"name": "summary", "type": "Table", "doc": "items, reversed, method, n, n_scored, mean, sd, min, max"}],
     "params": [cols("items", "Items of the scale", required=True), cols("reverse", "Reverse-keyed items"), *SCALE,
                enum("method", "Score", ["mean", "sum"], "mean", "sum = mean of the answered items times the number of items (prorated)"),
                num("min_answered", "Minimum share of items answered", default=0.8, lo=0.01, hi=1,
                    doc="e.g. 0.8: a score needs at least 80% of the items"),
                {"name": "score_name", "type": "string", "label": "Name of the score column", "default": "score"}],
     "references": [{"text": "Schafer JL, Graham JW. Missing data: our view of the state of the art. Psychol Methods. 2002;7:147-177.",
                     "url": "https://doi.org/10.1037/1082-989X.7.2.147"}],
     "tags": ["questionnaire", "scale", "scoring", "reverse keying", "psychometrics"]},
    {"id": "reliability", "name": "Scale reliability (α, ω)",
     "description": "Internal consistency of a scale: Cronbach's α with its Feldt confidence interval, standardised α, McDonald's ω (total) from a one-factor model, the average inter-item correlation, and per item the corrected item-total correlation, α if the item is dropped and its loading.",
     "inputs": DATA,
     "outputs": [{"name": "summary", "type": "Table", "doc": "n, items, alpha, alpha CI, std_alpha, omega_total, average_r, mean, sd"},
                 {"name": "items", "type": "Table", "doc": "item, mean, sd, r_drop (corrected item-total), alpha_if_dropped, loading"}],
     "params": [cols("items", "Items of the scale", required=True), cols("reverse", "Reverse-keyed items"), *SCALE],
     "references": [{"text": "Cronbach LJ. Coefficient alpha and the internal structure of tests. Psychometrika. 1951;16:297-334.",
                     "url": "https://doi.org/10.1007/BF02310555"},
                    {"text": "McNeish D. Thanks coefficient alpha, we'll take it from here. Psychol Methods. 2018;23:412-433.",
                     "url": "https://doi.org/10.1037/met0000144"}, PSYCH],
     "tags": ["reliability", "cronbach alpha", "omega", "internal consistency", "psychometrics", "questionnaire"]},
    {"id": "efa", "name": "Exploratory factor analysis",
     "description": "Exploratory factor analysis with the checks that come with it: KMO and Bartlett's test, parallel analysis for the number of factors (used when the number is 0), minres/ML/principal-axis extraction with an oblique or orthogonal rotation, loadings, communalities, factor correlations and fit (RMSEA, TLI, BIC). Factors are ordered by variance explained and signed so their loadings are mostly positive.",
     "inputs": DATA,
     "outputs": [{"name": "loadings", "type": "Table", "doc": "item, F1..Fk (pattern loadings), communality, uniqueness"},
                 {"name": "factor_correlations", "type": "Table", "doc": "factor, F1..Fk"},
                 {"name": "fit", "type": "Table", "doc": "n, items, n_factors, parallel_factors, kmo, Bartlett chi2/df/p, rmsea, tli, bic, variance explained"},
                 {"name": "eigen", "type": "Table", "doc": "factor, eigen_observed, eigen_simulated (parallel analysis)"}],
     "params": [cols("items", "Items", required=True),
                num("nfactors", "Number of factors", typ="int", default=0, lo=0, hi=20, doc="0: as suggested by parallel analysis"),
                enum("fm", "Extraction", ["minres", "ml", "pa"], "minres"),
                enum("rotate", "Rotation", ["oblimin", "promax", "varimax", "none"], "oblimin"),
                enum("correlation", "Correlations", ["pearson", "polychoric"], "pearson", "polychoric for ordinal items (few answer options)"),
                num("seed", "Random seed (parallel analysis)", typ="int", default=1)],
     "references": [{"text": "Horn JL. A rationale and test for the number of factors in factor analysis. Psychometrika. 1965;30:179-185.",
                     "url": "https://doi.org/10.1007/BF02289447"},
                    {"text": "Fabrigar LR, et al. Evaluating the use of exploratory factor analysis in psychological research. Psychol Methods. 1999;4:272-299.",
                     "url": "https://doi.org/10.1037/1082-989X.4.3.272"}, PSYCH],
     "tags": ["factor analysis", "EFA", "parallel analysis", "psychometrics", "dimensionality"]},
    {"id": "cfa", "name": "Confirmatory factor analysis",
     "description": "Fits a measurement model written in lavaan syntax (e.g. 'anxiety =~ q1 + q2 + q3'): chi-square test, CFI, TLI, RMSEA with its 90% interval, SRMR, AIC/BIC, and every parameter with its standard error, test and standardised value. ML, robust MLR or WLSMV for ordinal items; FIML for missing data.",
     "inputs": DATA,
     "outputs": [{"name": "fit", "type": "Table", "doc": "n, estimator, chisq, df, pvalue, cfi, tli, rmsea (+90% CI), srmr, aic, bic"},
                 {"name": "estimates", "type": "Table", "doc": "lhs, op, rhs, est, se, z, pvalue, ci_lower, ci_upper, std_all"}],
     "params": [{"name": "model", "type": "text", "label": "Model (lavaan syntax)", "required": True,
                 "doc": "One line per factor: factor =~ item1 + item2 + item3"},
                enum("estimator", "Estimator", ["ML", "MLR", "WLSMV"], "ML", "WLSMV treats every item as ordinal"),
                enum("missing", "Missing data", ["listwise", "fiml"], "listwise"),
                {"name": "std_lv", "type": "bool", "label": "Fix factor variances to 1", "default": False,
                 "doc": "Otherwise the first loading of each factor is fixed to 1"}],
     "references": [LAVAAN, {"text": "Hu L, Bentler PM. Cutoff criteria for fit indexes in covariance structure analysis. Struct Equ Modeling. 1999;6:1-55.",
                             "url": "https://doi.org/10.1080/10705519909540118"}],
     "tags": ["CFA", "SEM", "lavaan", "measurement model", "fit indices", "psychometrics"]},
    {"id": "measurement_invariance", "name": "Measurement invariance",
     "description": "Tests whether a measurement model means the same in every group: configural, metric (equal loadings), scalar (equal intercepts) and optionally strict (equal residuals) models, each with its fit, and the chi-square difference test, ΔCFI and ΔRMSEA between consecutive levels.",
     "inputs": DATA,
     "outputs": [{"name": "models", "type": "Table", "doc": "model, chisq, df, pvalue, cfi, tli, rmsea, srmr, aic, bic"},
                 {"name": "comparisons", "type": "Table", "doc": "comparison, chisq_diff, df_diff, p, delta_cfi, delta_rmsea"}],
     "params": [{"name": "model", "type": "text", "label": "Model (lavaan syntax)", "required": True},
                col("group", "Group column", required=True),
                enum("up_to", "Highest level", ["scalar", "strict"], "scalar"),
                enum("estimator", "Estimator", ["ML", "MLR"], "ML")],
     "references": [LAVAAN, {"text": "Putnick DL, Bornstein MH. Measurement invariance conventions and reporting. Dev Rev. 2016;41:71-90.",
                             "url": "https://doi.org/10.1016/j.dr.2016.06.004"},
                    {"text": "Chen FF. Sensitivity of goodness of fit indexes to lack of measurement invariance. Struct Equ Modeling. 2007;14:464-504.",
                     "url": "https://doi.org/10.1080/10705510701301834"}],
     "tags": ["measurement invariance", "multi-group CFA", "lavaan", "psychometrics", "cross-cultural"]},
    {"id": "mediation", "name": "Mediation analysis",
     "description": "Simple mediation X → M → Y with optional covariates, fitted as a path model: the a and b paths, the direct effect, the indirect effect a·b and the total effect, with percentile bootstrap confidence intervals (or delta-method intervals when bootstrapping is off).",
     "inputs": DATA,
     "outputs": [{"name": "effects", "type": "Table", "doc": "effect (a, b, direct, indirect, total), path, estimate, se, z, p, ci_lower, ci_upper"}],
     "params": [col("x", "Predictor (X)", required=True), col("m", "Mediator (M)", required=True), col("y", "Outcome (Y)", required=True),
                cols("covariates", "Covariates"),
                num("bootstrap", "Bootstrap samples", typ="int", default=1000, lo=0, hi=20000, doc="0: delta-method standard errors"),
                num("seed", "Random seed", typ="int", default=1),
                num("ci_level", "Confidence level", default=0.95, lo=0.5, hi=0.999)],
     "references": [{"text": "Preacher KJ, Hayes AF. Asymptotic and resampling strategies for assessing and comparing indirect effects. Behav Res Methods. 2008;40:879-891.",
                     "url": "https://doi.org/10.3758/BRM.40.3.879"}, LAVAAN],
     "tags": ["mediation", "indirect effect", "bootstrap", "path model", "lavaan"]},
    {"id": "mixed_model", "name": "Linear mixed model",
     "description": "Fits a linear mixed model written as an lme4 formula (e.g. 'rt ~ condition * session + (1 + condition | participant) + (1 | item)'): fixed effects with Satterthwaite degrees of freedom, t tests and confidence intervals; random-effect variances, SDs and correlations; AIC/BIC, the ICC for random-intercept models, and a singular-fit flag.",
     "inputs": DATA,
     "outputs": [{"name": "fixed", "type": "Table", "doc": "term, estimate, se, df, t, p, ci_lower, ci_upper"},
                 {"name": "random", "type": "Table", "doc": "group, term, variance, sd, correlation (between the group's terms)"},
                 {"name": "fit", "type": "Table", "doc": "n_obs, groups, estimation, reml_criterion, loglik, aic, bic, icc, singular"}],
     "params": [{"name": "formula", "type": "text", "label": "Model formula (lme4)", "required": True,
                 "doc": "outcome ~ fixed effects + (random effects | grouping factor)"},
                enum("estimation", "Estimation", ["REML", "ML"], "REML", "ML to compare models that differ in fixed effects")],
     "references": [{"text": "Bates D, Mächler M, Bolker B, Walker S. Fitting linear mixed-effects models using lme4. J Stat Softw. 2015;67(1):1-48.",
                     "url": "https://doi.org/10.18637/jss.v067.i01"},
                    {"text": "Kuznetsova A, Brockhoff PB, Christensen RHB. lmerTest package: tests in linear mixed effects models. J Stat Softw. 2017;82(13).",
                     "url": "https://doi.org/10.18637/jss.v082.i13"},
                    {"text": "Barr DJ, et al. Random effects structure for confirmatory hypothesis testing: keep it maximal. J Mem Lang. 2013;68:255-278.",
                     "url": "https://doi.org/10.1016/j.jml.2012.11.001"}],
     "tags": ["mixed model", "multilevel", "repeated measures", "lme4", "random effects", "longitudinal"]},
    {"id": "power_analysis", "name": "Power analysis",
     "description": "Sample size for a target power, or power for a given sample size, for the common designs: two-sample, paired and one-sample t-tests (Cohen's d), a correlation (r) and a one-way ANOVA (Cohen's f).",
     "inputs": [],
     "outputs": [{"name": "result", "type": "Table", "doc": "test, effect, alpha, power, n_per_group (exact and rounded up), n_total"}],
     "params": [enum("test", "Design", ["t_two_sample", "t_paired", "t_one_sample", "correlation", "anova_oneway"], "t_two_sample"),
                num("effect", "Effect size (d, r or f)", default=0.5, doc="Cohen's d for t-tests, r for a correlation, f for ANOVA (0.10 / 0.25 / 0.40 = small / medium / large)"),
                num("alpha", "Significance level", default=0.05, lo=0.0001, hi=0.5),
                num("power", "Target power (empty: compute it from n)", default=0.8, lo=0, hi=0.9999),
                num("n", "Sample size per group (to compute power)", typ="int", lo=2, hi=1000000),
                num("groups", "Groups (ANOVA)", typ="int", default=3, lo=2, hi=50),
                enum("alternative", "Alternative", ["two.sided", "greater", "less"], "two.sided")],
     "references": [{"text": "Cohen J. Statistical Power Analysis for the Behavioral Sciences. 2nd ed. Erlbaum; 1988.",
                     "url": "https://doi.org/10.4324/9780203771587"},
                    {"text": "Champely S. pwr: Basic Functions for Power Analysis. R package.", "url": "https://CRAN.R-project.org/package=pwr"}],
     "tags": ["power analysis", "sample size", "study planning", "preregistration", "effect size"]},
]

for t in TOOLS:
    d = ROOT / t["id"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "tool.json").write_text(json.dumps({"id": t["id"], "name": t["name"], "description": t["description"], "runtime": RUNTIME,
                                             "language": "r", "entry": "main.R", **{k: t[k] for k in ("inputs", "outputs", "params", "references", "tags")}},
                                            indent=1, ensure_ascii=False), encoding="utf-8")
print(len(TOOLS), "tools")
