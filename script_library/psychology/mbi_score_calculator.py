"""
ARE Script Library — Psychology / Maslach Burnout Inventory (MBI) Score Calculator
Computes exhaustion, depersonalization, and personal accomplishment subscale scores
from questionnaire response columns. Classifies burnout severity per Maslach et al. norms.
"""
import pandas as pd

# @param exhaustion_cols {type: "text"}
exhaustion_cols = "mbi_1,mbi_2,mbi_3,mbi_6,mbi_8,mbi_13,mbi_14,mbi_16,mbi_20"
# @param depersonalization_cols {type: "text"}
depersonalization_cols = "mbi_5,mbi_10,mbi_11,mbi_15,mbi_22"
# @param accomplishment_cols {type: "text"}
accomplishment_cols = "mbi_4,mbi_7,mbi_9,mbi_12,mbi_17,mbi_18,mbi_19,mbi_21"
# @param id_col {type: "text"}
id_col = "participant_id"


def _parse_cols(col_str: str) -> list[str]:
    return [c.strip() for c in col_str.split(",") if c.strip()]


def _classify(score: float, subscale: str) -> str:
    # Maslach & Jackson (1981) norms
    thresholds = {
        "exhaustion":       [(0, 17, "Low"), (17, 26, "Moderate"), (26, 54, "High")],
        "depersonalization": [(0, 5, "Low"), (5, 9, "Moderate"), (9, 30, "High")],
        "accomplishment":   [(0, 33, "High Burnout"), (33, 39, "Moderate"), (39, 48, "Low")],
    }
    for lo, hi, label in thresholds.get(subscale, []):
        if lo <= score < hi:
            return label
    return "Unknown"


def mbi_score_calculator(df: pd.DataFrame) -> pd.DataFrame:
    """Add MBI subscale scores and burnout severity columns to the DataFrame."""
    ex_cols  = [c for c in _parse_cols(exhaustion_cols)       if c in df.columns]
    dp_cols  = [c for c in _parse_cols(depersonalization_cols) if c in df.columns]
    pa_cols  = [c for c in _parse_cols(accomplishment_cols)    if c in df.columns]

    if ex_cols:  df["mbi_exhaustion_score"]        = df[ex_cols].mean(axis=1)
    if dp_cols:  df["mbi_depersonalization_score"] = df[dp_cols].mean(axis=1)
    if pa_cols:  df["mbi_accomplishment_score"]    = df[pa_cols].mean(axis=1)

    if "mbi_exhaustion_score" in df.columns:
        df["burnout_severity"] = df["mbi_exhaustion_score"].apply(
            lambda s: _classify(s, "exhaustion")
        )
    print(f"[MBI] Scored {len(df)} participants. Severity distribution:\n{df['burnout_severity'].value_counts().to_string() if 'burnout_severity' in df.columns else 'N/A'}")
    return df


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        df = pd.read_csv(sys.argv[1])
        print(mbi_score_calculator(df).head())
