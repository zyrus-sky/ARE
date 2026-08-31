"""Writes the template files of the first-party packs (packs/<pack>/templates/*.json).

A template is a ready-made canvas graph plus the inputs the user fills in (a dataset, a folder, columns, numbers);
the Templates gallery asks for those and opens the graph on the Canvas. Run from the repository root:
python packs/make_templates.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).parent


def node(id: str, type: str, px: int, py: int, label: str, **params) -> dict:
    return {"id": id, "type": type, "position": {"x": px, "y": py}, "data": {"label": label, "params": params}}


def edge(s: str, t: str, sh: str = "out", th: str = "in") -> dict:
    return {"id": f"e_{s}_{sh}_{t}_{th}", "source": s, "sourceHandle": sh, "target": t, "targetHandle": th}


def inp(key: str, label: str, kind: str, targets: list[tuple], **extra) -> dict:
    return {"key": key, "label": label, "kind": kind,
            "targets": [{"node": t[0], "param": t[1], **({"as_list": True} if len(t) > 2 and t[2] else {})} for t in targets], **extra}


def write(pack: str, tid: str, name: str, description: str, category: str, inputs: list, nodes: list, edges: list,
          answer: list, references: list | None = None) -> None:
    d = ROOT / pack / "templates"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{tid.split('.', 1)[1]}.json").write_text(json.dumps({
        "id": tid, "name": name, "description": description, "category": category, "inputs": inputs,
        "graph": {"nodes": nodes, "edges": edges}, "answer": answer, "references": references or []}, indent=1), encoding="utf-8")


DATASET = lambda node_id="data": inp("dataset", "Dataset", "dataset", [(node_id, "dataset")])  # noqa: E731
T = "tool:medical."

# ─── medical: statistics ─────────────────────────────────────────────────────────────────────────────────
write("medical", "medical.survival_by_group", "Survival by group",
      "Kaplan-Meier curves per group with the log-rank test, plus a Cox model giving the hazard ratio between groups, in one report.",
      "Survival",
      [DATASET(), inp("time", "Follow-up time column", "column", [("km", "time"), ("cox", "time")], from_input="dataset"),
       inp("event", "Event column (1 = event)", "column", [("km", "event"), ("cox", "event")], from_input="dataset"),
       inp("group", "Group column (e.g. treatment arm)", "column", [("km", "group"), ("cox", "covariates", True)], from_input="dataset")],
      [node("data", "dataset_source", 0, 80, "Patients"),
       node("km", T + "km_survival", 330, 0, "Kaplan-Meier"),
       node("cox", T + "cox_regression", 330, 220, "Cox model"),
       node("curve", "chart", 660, -60, "Survival curves", mark="line", x="time", y=["survival"], agg="none", color="group",
            title="Kaplan-Meier survival"),
       node("report", "report", 990, 80, "Report", title="Survival by group",
            headings="Survival curves\nMedian survival and log-rank test\nHazard ratios\nProportional-hazards check")],
      [edge("data", "km", "out", "data"), edge("data", "cox", "out", "data"), edge("km", "curve", "curves", "in"),
       edge("curve", "report", "chart", "a"), edge("km", "report", "summary", "b"), edge("cox", "report", "hazard_ratios", "c"),
       edge("cox", "report", "ph_test", "d")],
      ["report", "curve", "km"])

write("medical", "medical.diagnostic_accuracy_study", "Diagnostic accuracy study (STARD)",
      "ROC curve and AUC with its DeLong interval for a test score, then sensitivity, specificity, predictive values and likelihood ratios at a chosen cut-off.",
      "Diagnostic accuracy",
      [DATASET(), inp("score", "Test score column", "column", [("roc", "score"), ("acc", "test")], from_input="dataset"),
       inp("truth", "Reference-standard column (1 = diseased)", "column", [("roc", "truth"), ("acc", "truth")], from_input="dataset"),
       inp("threshold", "Cut-off for a positive test", "number", [("acc", "threshold")], default=0.5,
           help="Use the Youden threshold reported by the ROC node, or a clinically chosen cut-off")],
      [node("data", "dataset_source", 0, 80, "Study data"),
       node("roc", T + "roc_analysis", 330, 0, "ROC analysis"),
       node("acc", T + "diagnostic_accuracy", 330, 220, "Accuracy at cut-off"),
       node("curve", "chart", 660, -60, "ROC curve", mark="line", x="fpr", y=["sensitivity"], agg="none", title="ROC curve"),
       node("report", "report", 990, 80, "Report", title="Diagnostic accuracy",
            headings="ROC curve\nAUC and Youden threshold\nAccuracy at the cut-off\n2x2 table")],
      [edge("data", "roc", "out", "data"), edge("data", "acc", "out", "data"), edge("roc", "curve", "curve", "in"),
       edge("curve", "report", "chart", "a"), edge("roc", "report", "summary", "b"), edge("acc", "report", "metrics", "c"),
       edge("acc", "report", "confusion", "d")],
      ["report", "roc", "acc"])

write("medical", "medical.risk_model_calibration", "Calibration of a risk model (TRIPOD+AI)",
      "Predicted versus observed risk per risk group, Brier score, calibration slope and intercept, O/E ratio and discrimination (AUC).",
      "Prediction models",
      [DATASET(), inp("probability", "Predicted probability column", "column", [("cal", "probability"), ("roc", "score")], from_input="dataset"),
       inp("outcome", "Observed outcome column", "column", [("cal", "outcome"), ("roc", "truth")], from_input="dataset")],
      [node("data", "dataset_source", 0, 80, "Predictions"),
       node("cal", T + "calibration", 330, 0, "Calibration"),
       node("roc", T + "roc_analysis", 330, 220, "Discrimination"),
       node("plot", "chart", 660, -60, "Calibration plot", mark="scatter", x="mean_predicted", y=["observed_rate"], agg="none",
            title="Observed vs predicted risk"),
       node("report", "report", 990, 80, "Report", title="Model performance", headings="Calibration plot\nCalibration measures\nDiscrimination")],
      [edge("data", "cal", "out", "data"), edge("data", "roc", "out", "data"), edge("cal", "plot", "groups", "in"),
       edge("plot", "report", "chart", "a"), edge("cal", "report", "summary", "b"), edge("roc", "report", "summary", "c")],
      ["report", "cal", "roc"])

write("medical", "medical.table_one", "Table 1 (baseline characteristics)",
      "The baseline table of a clinical study by group, with p-values and standardised mean differences.",
      "Descriptive",
      [DATASET(), inp("columns", "Variables", "columns", [("t1", "columns")], from_input="dataset"),
       inp("group", "Group column (e.g. trial arm)", "column", [("t1", "group")], from_input="dataset", required=False)],
      [node("data", "dataset_source", 0, 0, "Patients"), node("t1", T + "table_one", 330, 0, "Table 1"),
       node("report", "report", 660, 0, "Report", title="Baseline characteristics", headings="Table 1")],
      [edge("data", "t1", "out", "data"), edge("t1", "report", "table", "a")],
      ["report", "t1"])

write("medical", "medical.inter_rater_agreement", "Inter-rater agreement",
      "Agreement between raters or measurement methods: kappa for categories, ICC (and Bland-Altman for two methods) for measurements.",
      "Reliability",
      [DATASET(), inp("raters", "Rater / method columns", "columns", [("agr", "raters")], from_input="dataset"),
       inp("method", "Measure", "select", [("agr", "method")], default="auto",
           choices=["auto", "kappa", "weighted_kappa_linear", "weighted_kappa_quadratic", "fleiss_kappa", "icc", "bland_altman"])],
      [node("data", "dataset_source", 0, 0, "Ratings"), node("agr", T + "agreement", 330, 0, "Agreement"),
       node("report", "report", 660, 0, "Report", title="Agreement", headings="Agreement and reliability")],
      [edge("data", "agr", "out", "data"), edge("agr", "report", "results", "a")],
      ["report", "agr"])

write("medical", "medical.meta_analysis_counts", "Meta-analysis of trials (event counts)",
      "Pools 2x2 trial results as risk ratios, odds ratios or risk differences: fixed and random effects, heterogeneity, prediction interval, study weights.",
      "Evidence synthesis",
      [DATASET(), inp("study", "Study name column", "column", [("meta", "study")], from_input="dataset"),
       inp("events_treatment", "Events, treatment", "column", [("meta", "events_treatment")], from_input="dataset"),
       inp("n_treatment", "Total, treatment", "column", [("meta", "n_treatment")], from_input="dataset"),
       inp("events_control", "Events, control", "column", [("meta", "events_control")], from_input="dataset"),
       inp("n_control", "Total, control", "column", [("meta", "n_control")], from_input="dataset"),
       inp("measure", "Measure", "select", [("meta", "measure")], default="RR", choices=["RR", "OR", "RD"])],
      [node("data", "dataset_source", 0, 0, "Trials"),
       node("meta", T + "meta_analysis", 330, 0, "Meta-analysis", input="counts", tau_method="REML"),
       node("weights", "chart", 660, -60, "Study weights", mark="bar", x="study", y=["weight_random"], agg="sum", title="Random-effects weights"),
       node("report", "report", 990, 0, "Report", title="Meta-analysis", headings="Study weights\nPooled estimates and heterogeneity\nStudies")],
      [edge("data", "meta", "out", "studies"), edge("meta", "weights", "forest", "in"), edge("weights", "report", "chart", "a"),
       edge("meta", "report", "pooled", "b"), edge("meta", "report", "forest", "c")],
      ["report", "meta"])

write("medical", "medical.trial_sample_size", "Sample size for a trial",
      "Participants (or events) needed to detect the difference you expect, with a power curve. No data needed.",
      "Trial design",
      [inp("design", "Comparison", "select", [("ss", "design")], default="two_proportions",
           choices=["two_proportions", "two_means", "paired_means", "survival_logrank"]),
       inp("p1", "Proportion in group 1 (proportions)", "number", [("ss", "p1")], default=0.6, required=False),
       inp("p2", "Proportion in group 2 (proportions)", "number", [("ss", "p2")], default=0.4, required=False),
       inp("difference", "Mean difference (means)", "number", [("ss", "difference")], default=5, required=False),
       inp("sd", "Standard deviation (means)", "number", [("ss", "sd")], default=10, required=False),
       inp("hazard_ratio", "Hazard ratio (survival)", "number", [("ss", "hazard_ratio")], default=0.7, required=False),
       inp("power", "Power", "number", [("ss", "power")], default=0.8),
       inp("dropout", "Expected dropout", "number", [("ss", "dropout")], default=0.1)],
      [node("ss", T + "sample_size", 0, 0, "Sample size"),
       node("curve", "chart", 330, -60, "Power curve", mark="line", x="n_per_group", y=["power"], agg="none", title="Power"),
       node("report", "report", 660, 0, "Report", title="Sample size", headings="Power curve\nResult")],
      [edge("ss", "curve", "power_curve", "in"), edge("curve", "report", "chart", "a"), edge("ss", "report", "result", "b")],
      ["report", "ss"])

write("medical", "medical.scan_previews", "Scan previews (quality check)",
      "Middle axial, coronal and sagittal slices of every scan in a folder, windowed for CT, with masks overlaid when given.",
      "Imaging",
      [inp("folder", "Folder of NIfTI scans", "folder", [("scans", "folder")], data_type="Volume"),
       inp("window", "Window", "select", [("prev", "window")], default="auto", choices=["auto", "soft_tissue", "lung", "bone", "brain"])],
      [node("scans", "file_source", 0, 0, "Scans", pattern="*.nii,*.nii.gz", data_type="Volume"),
       node("prev", T + "slice_preview", 330, 0, "Previews")],
      [edge("scans", "prev", "out", "volumes")],
      ["prev"])

write("medical", "medical.dicom_to_nifti", "DICOM folder to NIfTI volumes",
      "Converts a folder of DICOM files into one NIfTI volume per series, lists the series, and previews every volume.",
      "Imaging",
      [inp("folder", "Folder of DICOM files", "folder", [("dicom", "folder")], data_type="Volume")],
      [node("dicom", "file_source", 0, 0, "DICOM files", pattern="*", data_type="Volume", recursive=True),
       node("conv", T + "dicom_to_nifti", 330, 0, "Convert"),
       node("prev", T + "slice_preview", 660, -40, "Previews"),
       node("report", "report", 660, 160, "Report", title="DICOM series", headings="Series")],
      [edge("dicom", "conv", "out", "dicom"), edge("conv", "prev", "volumes", "volumes"), edge("conv", "report", "series", "a")],
      ["conv", "prev"])

# ─── core: general analyses ──────────────────────────────────────────────────────────────────────────────
write("core", "core.compare_groups", "Compare groups",
      "Average and count of a measure per group as a bar chart, with the right significance test (Welch t-test, Mann-Whitney, ANOVA or Kruskal-Wallis).",
      "Statistics",
      [DATASET(), inp("group", "Group column", "column", [("agg", "group_by", True), ("test", "group"), ("bar", "x")], from_input="dataset"),
       inp("measure", "Measure column", "column", [("test", "value")], from_input="dataset"),
       inp("test", "Test", "select", [("test", "test")], default="welch_t_test",
           choices=["welch_t_test", "t_test", "mann_whitney", "anova", "kruskal"])],
      [node("data", "dataset_source", 0, 80, "Data"),
       node("agg", "aggregate", 330, 0, "Per group", aggregations=[{"fn": "count", "field": None, "alias": "n"}]),
       node("test", "hypothesis_test", 330, 220, "Significance test"),
       node("bar", "chart", 660, 0, "Chart", mark="bar", y=["n"], agg="sum", title="Group sizes"),
       node("report", "report", 990, 80, "Report", title="Group comparison", headings="Group sizes\nSignificance test")],
      [edge("data", "agg"), edge("data", "test"), edge("agg", "bar"), edge("bar", "report", "chart", "a"), edge("test", "report", "out", "b")],
      ["report", "test"])

write("core", "core.forecast", "Forecast a time series",
      "Fits exponential smoothing to a measure over time and forecasts ahead, with a line chart.",
      "Time series",
      [DATASET(), inp("time", "Date/time column", "column", [("fc", "time"), ("line", "x")], from_input="dataset"),
       inp("value", "Value column", "column", [("fc", "value"), ("line", "y", True)], from_input="dataset"),
       inp("frequency", "Frequency", "select", [("fc", "frequency")], default="D", choices=["h", "D", "W", "MS", "QS", "YS"]),
       inp("horizon", "Periods to forecast", "number", [("fc", "horizon")], default=12)],
      [node("data", "dataset_source", 0, 0, "Data"), node("fc", "time_series", 330, 0, "Forecast", operation="forecast"),
       node("line", "chart", 660, 0, "Chart", mark="line", agg="none", title="Forecast"),
       node("report", "report", 990, 0, "Report", title="Forecast", headings="Forecast\nValues")],
      [edge("data", "fc"), edge("fc", "line"), edge("line", "report", "chart", "a"), edge("fc", "report", "out", "b")],
      ["report", "line"])

write("core", "core.find_outliers", "Find unusual records",
      "Isolation forest over the numeric columns you choose; lists the most unusual records first.",
      "Quality",
      [DATASET(), inp("columns", "Numeric columns", "columns", [("detect", "columns")], from_input="dataset")],
      [node("data", "dataset_source", 0, 0, "Data"), node("detect", "anomaly_detection", 330, 0, "Detect", method="isolation_forest", threshold=0.05),
       node("keep", "filter_rows", 660, 0, "Unusual only", conditions=[{"field": "anomaly", "op": "eq", "value": True}]),
       node("rank", "sort_rows", 990, 0, "Most unusual first", columns=["anomaly_score"], descending=True)],
      [edge("data", "detect"), edge("detect", "keep"), edge("keep", "rank")],
      ["rank"])

write("core", "core.segments", "Find natural segments",
      "k-means clustering on the columns you choose, with each segment's averages and size.",
      "Machine learning",
      [DATASET(), inp("columns", "Numeric columns", "columns", [("cl", "columns")], from_input="dataset"),
       inp("k", "Number of segments", "number", [("cl", "k")], default=3)],
      [node("data", "dataset_source", 0, 0, "Data"), node("cl", "clustering", 330, 0, "Clusters", method="kmeans"),
       node("report", "report", 660, 0, "Report", title="Segments", headings="Segment profiles")],
      [edge("data", "cl"), edge("cl", "report", "summary", "a")],
      ["report", "cl"])

write("core", "core.predict_target", "Predict an outcome",
      "Trains a model (random forest by default) to predict a column from others; reports held-out metrics and which features matter.",
      "Machine learning",
      [DATASET(), inp("target", "Column to predict", "column", [("train", "target")], from_input="dataset"),
       inp("features", "Predictor columns", "columns", [("train", "features")], from_input="dataset"),
       inp("task", "Task", "select", [("train", "task")], default="classification", choices=["classification", "regression"])],
      [node("data", "dataset_source", 0, 0, "Data"), node("train", "train_model", 330, 0, "Train"),
       node("imp", "chart", 660, -60, "Feature importance", mark="bar", x="feature", y=["importance"], agg="sum", title="Feature importance"),
       node("report", "report", 990, 0, "Report", title="Prediction model", headings="Feature importance\nHeld-out metrics")],
      [edge("data", "train"), edge("train", "imp", "importance", "in"), edge("imp", "report", "chart", "a"), edge("train", "report", "metrics", "b")],
      ["report", "train"])

write("core", "core.text_topics", "Topics in text",
      "Cleans a text column and finds its main topics (NMF) with their top words, plus the most distinctive keywords.",
      "Text",
      [DATASET(), inp("column", "Text column", "column", [("clean", "column")], from_input="dataset"),
       inp("n_topics", "Number of topics", "number", [("topics", "n_topics")], default=5)],
      [node("data", "dataset_source", 0, 0, "Texts"), node("clean", "text_clean", 330, 0, "Clean", output="clean_text", stopwords=True),
       node("topics", "topics", 660, -60, "Topics", column="clean_text"), node("kw", "keywords", 660, 160, "Keywords", column="clean_text"),
       node("report", "report", 990, 0, "Report", title="Topics", headings="Topics\nKeywords")],
      [edge("data", "clean"), edge("clean", "topics"), edge("clean", "kw"), edge("topics", "report", "topics", "a"), edge("kw", "report", "terms", "b")],
      ["report", "topics"])

write("core", "core.data_quality", "Data quality overview",
      "Summary statistics, missing values and value distributions for every column you choose.",
      "Quality",
      [DATASET(), inp("columns", "Columns", "columns", [("desc", "columns")], from_input="dataset")],
      [node("data", "dataset_source", 0, 0, "Data"), node("desc", "describe", 330, 0, "Describe"),
       node("report", "report", 660, 0, "Report", title="Data quality", headings="Column summary")],
      [edge("data", "desc"), edge("desc", "report", "out", "a")],
      ["report", "desc"])

# ─── core: simulation fitted to real data (§14) ──────────────────────────────────────────────────────────
write("core", "core.synthetic_copy", "Synthetic copy of a dataset",
      "Generates a synthetic table with the same distributions and correlations as a real one (Gaussian copula), with fidelity and privacy reports, for sharing or testing without the real rows.",
      "Simulation",
      [DATASET(), inp("rows", "Rows to generate (0: same as the input)", "number", [("syn", "rows")], default=0, required=False)],
      [node("data", "dataset_source", 0, 0, "Real data"), node("syn", "synthesize_table", 330, 0, "Synthesise"),
       node("report", "report", 660, 0, "Report", title="Synthetic copy", headings="Fidelity per column\nPrivacy check")],
      [edge("data", "syn"), edge("syn", "report", "fidelity", "a"), edge("syn", "report", "privacy", "b")],
      ["report", "syn"])

write("core", "core.series_scenarios", "Scenarios for a time series",
      "Fits the series, simulates hundreds of possible futures (optionally with a shock), and backtests the model on the most recent data.",
      "Simulation",
      [DATASET(), inp("time", "Date/time column", "column", [("sim", "time"), ("fan", "x")], from_input="dataset"),
       inp("value", "Value column", "column", [("sim", "value")], from_input="dataset"),
       inp("frequency", "Frequency", "select", [("sim", "frequency")], default="D", choices=["h", "D", "W", "MS", "QS", "YS"]),
       inp("horizon", "Periods ahead", "number", [("sim", "horizon")], default=30),
       inp("shock_percent", "Shock to the level (%)", "number", [("sim", "shock_percent")], default=0, required=False)],
      [node("data", "dataset_source", 0, 0, "History"), node("sim", "simulate_series", 330, 0, "Simulate"),
       node("fan", "chart", 660, -60, "Fan chart", mark="line", y=["actual", "median", "p5", "p95"], agg="none", title="History and simulated futures"),
       node("report", "report", 990, 0, "Report", title="Scenarios", headings="Simulated futures\nBacktest")],
      [edge("data", "sim"), edge("sim", "fan", "fan", "in"), edge("fan", "report", "chart", "a"), edge("sim", "report", "backtest", "b")],
      ["report", "fan", "sim"])

write("core", "core.posts_spread", "Spread of posts and interventions",
      "Learns how posts trigger more posts from real timestamps (Hawkes process) and compares the spread with an intervention such as slower resharing.",
      "Simulation",
      [DATASET(), inp("time", "Post / reshare time column", "column", [("h", "time")], from_input="dataset"),
       inp("unit", "Time unit", "select", [("h", "unit")], default="hours", choices=["seconds", "minutes", "hours", "days"]),
       inp("intervention_percent", "Intervention: change follow-ups per post by %", "number", [("h", "intervention_percent")], default=-20)],
      [node("data", "dataset_source", 0, 0, "Posts"), node("h", "hawkes_spread", 330, 0, "Fit and simulate"),
       node("line", "chart", 660, -60, "Timeline", mark="line", x="time_start", y=["observed", "baseline_median", "intervention_median"],
            agg="none", title="Observed vs simulated"),
       node("report", "report", 990, 0, "Report", title="Spread", headings="Timeline\nFitted process")],
      [edge("data", "h"), edge("h", "line", "timeline", "in"), edge("line", "report", "chart", "a"), edge("h", "report", "fit", "b")],
      ["report", "line", "h"])

write("core", "core.vegetation_scenarios", "Vegetation scenarios from satellite data",
      "Fits the seasonal cycle and trend of an NDVI/EVI series per region (e.g. exported from Sentinel-2 or Landsat) and simulates drought and degradation scenarios.",
      "Simulation",
      [DATASET(), inp("time", "Date column", "column", [("v", "time"), ("line", "x")], from_input="dataset"),
       inp("value", "NDVI / EVI column", "column", [("v", "value")], from_input="dataset"),
       inp("region", "Region column", "column", [("v", "region")], from_input="dataset", required=False),
       inp("drought_percent", "Drought: seasonal peak lower by %", "number", [("v", "drought_percent")], default=30)],
      [node("data", "dataset_source", 0, 0, "Index series"), node("v", "vegetation_scenarios", 330, 0, "Fit and simulate"),
       node("line", "chart", 660, -60, "Scenarios", mark="line", y=["median"], agg="avg", color="scenario", title="Vegetation index scenarios"),
       node("report", "report", 990, 0, "Report", title="Vegetation scenarios", headings="Scenarios\nFit per region")],
      [edge("data", "v"), edge("v", "line", "scenarios", "in"), edge("line", "report", "chart", "a"), edge("v", "report", "fit", "b")],
      ["report", "line", "v"])

write("core", "core.fitted_monte_carlo", "Monte Carlo from fitted distributions",
      "Fits the best distribution to each numeric input from real data, then simulates an outcome formula over them.",
      "Simulation",
      [DATASET(), inp("columns", "Uncertain inputs (numeric columns)", "columns", [("fit", "columns")], from_input="dataset"),
       inp("formula", "Outcome formula (use the column names)", "text", [("mc", "formula")])],
      [node("data", "dataset_source", 0, 0, "Observations"), node("fit", "fit_distributions", 330, 0, "Fit distributions"),
       node("mc", "monte_carlo", 660, 0, "Monte Carlo", variables=[], trials=20000),
       node("report", "report", 990, 0, "Report", title="Simulation", headings="Fitted distributions\nOutcome")],
      [edge("data", "fit"), edge("fit", "mc", "out", "fitted"), edge("fit", "report", "out", "a"), edge("mc", "report", "summary", "b")],
      ["report", "mc"])

print("templates written")
