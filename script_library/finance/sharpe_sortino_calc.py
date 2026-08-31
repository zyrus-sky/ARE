"""
ARE Script Library — Finance / Sharpe & Sortino Ratio Calculator
Computes annualized Sharpe and Sortino ratios from a daily return column.
Risk-free rate is configurable (default: 5% annualized / US T-bill rate).
"""
import pandas as pd
import numpy as np

# @param return_col {type: "text"}
return_col = "daily_return_pct"
# @param risk_free_annual_pct {type: "slider", min: 0.0, max: 8.0, step: 0.25}
risk_free_annual_pct = 5.0
# @param ticker_col {type: "text"}
ticker_col = "ticker"


def sharpe_sortino_calc(df: pd.DataFrame) -> pd.DataFrame:
    """Compute Sharpe and Sortino ratios per ticker or for the whole dataset."""
    rf_daily = risk_free_annual_pct / 100 / 252  # convert to daily

    def calc_ratios(returns: pd.Series) -> dict:
        excess    = returns - rf_daily
        sharpe    = (excess.mean() / returns.std()) * np.sqrt(252) if returns.std() > 0 else 0
        downside  = returns[returns < 0].std()
        sortino   = (excess.mean() / downside) * np.sqrt(252) if downside > 0 else 0
        return {"sharpe_ratio": round(sharpe, 4), "sortino_ratio": round(sortino, 4)}

    if ticker_col in df.columns and return_col in df.columns:
        ratios = df.groupby(ticker_col)[return_col].apply(lambda s: pd.Series(calc_ratios(s))).reset_index()
        result = df.merge(ratios, on=ticker_col, how="left")
    else:
        r = calc_ratios(df[return_col])
        result = df.copy()
        result["sharpe_ratio"]  = r["sharpe_ratio"]
        result["sortino_ratio"] = r["sortino_ratio"]

    print(f"[Sharpe/Sortino] rf={risk_free_annual_pct}% Computed for {df[ticker_col].nunique() if ticker_col in df.columns else 1} asset(s)")
    return result


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        df = pd.read_csv(sys.argv[1])
        print(sharpe_sortino_calc(df)[["ticker", "sharpe_ratio", "sortino_ratio"]].drop_duplicates().to_string())
