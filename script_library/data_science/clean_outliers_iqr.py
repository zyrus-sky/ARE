"""
ARE Script Library — Data Science / IQR Outlier Filter & Cleaner
Removes statistical outliers from a DataFrame using the Interquartile Range (IQR) method.
"""
import pandas as pd

# @param threshold {type: "slider", min: 1.0, max: 3.0, step: 0.1}
threshold = 1.5
# @param columns {type: "text"}
columns = "all"


def clean_outliers_iqr(df: pd.DataFrame) -> pd.DataFrame:
    """Remove rows with IQR-detected outliers."""
    numeric_cols = (
        df.select_dtypes(include="number").columns.tolist()
        if columns == "all"
        else [c.strip() for c in columns.split(",")]
    )
    original_len = len(df)
    for col in numeric_cols:
        if col not in df.columns:
            continue
        Q1  = df[col].quantile(0.25)
        Q3  = df[col].quantile(0.75)
        IQR = Q3 - Q1
        lower = Q1 - threshold * IQR
        upper = Q3 + threshold * IQR
        df = df[(df[col] >= lower) & (df[col] <= upper)]
    print(f"[IQR Filter] Removed {original_len - len(df)} rows (threshold={threshold}). Remaining: {len(df)}")
    return df


if __name__ == "__main__":
    # Minimal test harness
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else None
    if path:
        df = pd.read_csv(path)
        result = clean_outliers_iqr(df)
        print(result.describe())
