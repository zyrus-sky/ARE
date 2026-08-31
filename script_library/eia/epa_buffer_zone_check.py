"""
ARE Script Library — EIA / EPA Buffer Zone Compliance Checker
Checks each hotspot's EPA buffer status and classifies breach severity.
Generates a compliance report with recommended actions.
"""
import pandas as pd

# @param status_col {type: "text"}
status_col = "epa_buffer_status"
# @param name_col {type: "text"}
name_col = "region_name"
# @param loss_col {type: "text"}
loss_col = "canopy_loss_sqkm"


def epa_buffer_zone_check(df: pd.DataFrame) -> pd.DataFrame:
    """Classify EPA buffer zone breach severity and add recommended actions."""
    severity_map = {
        "Breached (Critical)": ("CRITICAL",  "Immediate intervention required. Coordinate with national enforcement."),
        "Breached (Severe)":   ("SEVERE",    "Escalate to regional EPA authority within 48 hours."),
        "Critical Anomaly":    ("ANOMALY",   "Flag for satellite re-pass and field verification."),
        "Warning (Elevated)":  ("WARNING",   "Increase monitoring frequency to daily cadence."),
        "Watchlist":           ("WATCHLIST", "Add to quarterly review queue."),
    }

    def classify(status: str):
        for key, (sev, action) in severity_map.items():
            if key.lower() in str(status).lower():
                return pd.Series({"breach_severity": sev, "recommended_action": action})
        return pd.Series({"breach_severity": "COMPLIANT", "recommended_action": "No action required."})

    if status_col in df.columns:
        df[["breach_severity", "recommended_action"]] = df[status_col].apply(classify)

    print(f"[EPA Buffer Check] {len(df)} hotspots evaluated:")
    if "breach_severity" in df.columns:
        print(df["breach_severity"].value_counts().to_string())
    return df


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        df = pd.read_csv(sys.argv[1])
        result = epa_buffer_zone_check(df)
        print(result[[name_col, status_col, "breach_severity", "recommended_action"]].to_string())
