"""Table 1 with the tableone package, flattened to a plain table."""

import pandas as pd
from are_io import column, need, params, run, table, write_table
from tableone import TableOne


def main() -> None:
    p = params()
    df = table("data")
    cols = need(p, "columns", "variables")
    cols = [cols] if isinstance(cols, str) else list(cols)
    for c in cols:
        column(df, c, "variable")
    group = p.get("group") or None
    if group:
        column(df, group, "group column")
        cols = [c for c in cols if c != group]
    categorical = [c for c in (p.get("categorical") or []) if c in cols]
    categorical += [c for c in cols if c not in categorical and not pd.api.types.is_numeric_dtype(df[c])]
    nonnormal = [c for c in (p.get("nonnormal") or []) if c in cols and c not in categorical]
    t1 = TableOne(df, columns=cols, categorical=categorical, nonnormal=nonnormal, groupby=group,
                  pval=bool(group and p.get("pvalues", True)), smd=bool(group and p.get("smd", True)),
                  decimals=int(p.get("decimals") if p.get("decimals") is not None else 1), missing=True,
                  htest_name=bool(group and p.get("pvalues", True)))
    flat = t1.tableone.copy()
    flat.columns = [c[1] if isinstance(c, tuple) else str(c) for c in flat.columns]
    flat = flat.reset_index()
    flat.columns = ["variable", "level", *flat.columns[2:]]
    flat["level"] = flat["level"].replace("", None)
    write_table("table", flat)
    print(f"Table 1: {len(cols)} variables" + (f" by {group}" if group else ""))


if __name__ == "__main__":
    run(main)
