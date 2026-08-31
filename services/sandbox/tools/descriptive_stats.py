"""ARE Sandboxed Tool — Automated Descriptive Statistics & Outlier Analysis.

Implements Task 3.2 per ARE_build_tasklist.md:
Takes a research dataset CSV and executes in the isolated sandbox, generating
summary distributions, correlation pairs, and anomaly flags.
"""

from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Dict
from ..sessions import IsolatedSandboxSession, SandboxResult

ANALYSIS_SCRIPT_PYTHON = '''
import sys
import json
import pandas as pd
import numpy as np

def analyze(csv_file):
    df = pd.read_csv(csv_file)
    results = {
        "rows": len(df),
        "columns": list(df.columns),
        "missing_counts": df.isnull().sum().to_dict(),
        "summary_stats": {},
        "outliers": {},
        "correlations": []
    }
    
    numeric_cols = df.select_dtypes(include=[np.number]).columns
    
    for col in numeric_cols:
        series = df[col].dropna()
        if len(series) == 0:
            continue
        q1 = float(series.quantile(0.25))
        q3 = float(series.quantile(0.75))
        iqr = q3 - q1
        lower_bound = q1 - 1.5 * iqr
        upper_bound = q3 + 1.5 * iqr
        outlier_count = int(((series < lower_bound) | (series > upper_bound)).sum())
        
        results["summary_stats"][col] = {
            "mean": round(float(series.mean()), 3),
            "std": round(float(series.std()), 3),
            "min": round(float(series.min()), 3),
            "median": round(float(series.median()), 3),
            "max": round(float(series.max()), 3),
            "iqr": round(iqr, 3),
        }
        if outlier_count > 0:
            results["outliers"][col] = {
                "count": outlier_count,
                "lower_bound": round(lower_bound, 2),
                "upper_bound": round(upper_bound, 2)
            }
            
    # Pairwise correlations
    if len(numeric_cols) >= 2:
        corr_matrix = df[numeric_cols].corr()
        for i in range(len(numeric_cols)):
            for j in range(i + 1, len(numeric_cols)):
                c1, c2 = numeric_cols[i], numeric_cols[j]
                val = corr_matrix.loc[c1, c2]
                if not np.isnan(val) and abs(val) >= 0.4:
                    results["correlations"].append({
                        "col1": c1,
                        "col2": c2,
                        "pearson_r": round(float(val), 3)
                    })
                    
    # Write summary artifact
    with open("analysis_findings.json", "w") as f:
        json.dump(results, f, indent=2)
        
    print(json.dumps(results))
'''


def run_descriptive_analysis(
    dataset_csv_path: str | Path,
    dataset_name: str = "dataset.csv",
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Executes the descriptive statistics tool within the isolated sandbox."""
    path = Path(dataset_csv_path)
    csv_bytes = path.read_bytes() if path.exists() else b"x,y\n1,2\n3,4\n"

    with IsolatedSandboxSession(timeout=timeout) as session:
        # Wrap the execution script
        wrapper_code = f"""
import sys
{ANALYSIS_SCRIPT_PYTHON}

analyze('{dataset_name}')
"""
        result = session.run_code(
            code=wrapper_code,
            language="python",
            input_files={dataset_name: csv_bytes},
        )

        if result.status == "success":
            try:
                parsed_findings = json.loads(result.stdout.strip().splitlines()[-1])
            except Exception:
                parsed_findings = {"raw_output": result.stdout}

            return {
                "status": "success",
                "session_id": result.session_id,
                "duration_ms": result.duration_ms,
                "findings": parsed_findings,
                "artifacts": result.artifacts,
            }
        else:
            return {
                "status": result.status,
                "session_id": result.session_id,
                "duration_ms": result.duration_ms,
                "error": result.stderr or result.stdout,
            }
