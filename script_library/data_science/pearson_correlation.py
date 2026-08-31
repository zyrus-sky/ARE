"""
ARE Script Library — Data Science / Pearson Correlation Matrix
Computes a correlation matrix between numeric columns and returns it as a long-form DataFrame.
"""
import pandas as pd

# @param method {type: "dropdown", options: ["pearson", "spearman", "kendall"]}
method = "pearson"
# @param min_corr {type: "slider", min: 0.0, max: 1.0, step: 0.05}
min_corr = 0.0


def pearson_correlation(df: pd.DataFrame) -> pd.DataFrame:
    """Return correlation matrix as long-form dataframe."""
    numeric = df.select_dtypes(include="number")
    corr = numeric.corr(method=method)
    # Melt to long form for visualization
    long = (
        corr.abs()
        .where(corr.abs() >= min_corr)
        .stack()
        .reset_index()
    )
    long.columns = ["var_a", "var_b", "correlation"]
    long = long[long["var_a"] != long["var_b"]].sort_values("correlation", ascending=False)
    print(f"[Correlation] Top pair: {long.iloc[0].to_dict() if len(long) else 'None'}")
    return long


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        df = pd.read_csv(sys.argv[1])
        print(pearson_correlation(df).head(20))
