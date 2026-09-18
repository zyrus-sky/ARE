"""Draws a chart output (a SheetResult: mark, encoding, result rows) as a PNG for reports, with matplotlib.

The chart's own result rows are drawn, not a screenshot of the app, so the picture matches the numbers in the run.
Marks without a picture (kpi, table) return None; the report shows them as text or a table instead.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

# Okabe-Ito, the light-theme --viz-1…7 tokens of apps/desktop/src/index.css
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9", "#8C8C8C"]
MAX_CATEGORIES = 30
MAX_SERIES = 7


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None             # NaN → None


def _groups(rows: list[dict], key: str | None) -> list[tuple[str | None, list[dict]]]:
    if not key:
        return [(None, rows)]
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(str(r.get(key)), []).append(r)
    return list(out.items())[:MAX_SERIES]


def draw(chart: dict, path: Path) -> tuple[Path | None, list[str]]:
    """Writes ``path`` (PNG) and returns it with notes on what was left out; (None, notes) when nothing can be drawn."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    mark = chart.get("mark") or "bar"
    enc = chart.get("encoding") or {}
    rows = list(((chart.get("result") or {}).get("rows")) or [])
    xs, ys, color = list(enc.get("x") or []), list(enc.get("y") or []), enc.get("color")
    notes: list[str] = []
    if mark in ("kpi", "table") or not rows:
        return None, notes
    x = xs[0] if xs else None
    rc = {"font.size": 9, "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#888888"}
    with plt.rc_context(rc):                  # never change matplotlib's global settings for other users of it
        return _draw(plt, chart, path, mark, enc, rows, x, ys, color, notes)


def _draw(plt, chart, path, mark, enc, rows, x, ys, color, notes):
    fig, ax = plt.subplots(figsize=(7.2, 3.8), dpi=150)
    try:
        if mark == "map":
            lat, lon = enc.get("lat"), enc.get("lon")
            if not (lat and lon):
                return None, notes
            for k, (name, grp) in enumerate(_groups(rows, color)):
                pts = [(_num(r.get(lon)), _num(r.get(lat))) for r in grp]
                pts = [p for p in pts if None not in p]
                ax.scatter([p[0] for p in pts], [p[1] for p in pts], s=10, label=name, color=PALETTE[k % 7])
            ax.set_xlabel("longitude")
            ax.set_ylabel("latitude")
            notes.append("Points by latitude and longitude, without a base map.")
        elif mark == "pie":
            label, value = (x or color), (ys[0] if ys else None)
            if not (label and value):
                return None, notes
            pairs = [(str(r.get(label)), _num(r.get(value)) or 0.0) for r in rows]
            pairs = [p for p in pairs if p[1] > 0]
            if len(pairs) > 8:
                notes.append(f"The smallest {len(pairs) - 7} slices are combined as “other”.")
                pairs.sort(key=lambda p: -p[1])
                pairs = pairs[:7] + [("other", sum(p[1] for p in pairs[7:]))]
            ax.pie([p[1] for p in pairs], labels=[p[0] for p in pairs], colors=PALETTE * 2, startangle=90, counterclock=False,
                   wedgeprops={"linewidth": 1, "edgecolor": "white"})
            ax.axis("equal")
        elif mark == "scatter":
            if not (x and ys):
                return None, notes
            for k, (name, grp) in enumerate(_groups(rows, color)):
                pts = [(_num(r.get(x)), _num(r.get(ys[0]))) for r in grp]
                pts = [p for p in pts if None not in p]
                ax.scatter([p[0] for p in pts], [p[1] for p in pts], s=12, alpha=0.8, label=name, color=PALETTE[k % 7])
            ax.set_xlabel(x)
            ax.set_ylabel(ys[0])
        else:                                   # bar, histogram, line, area
            if not (x and ys):
                return None, notes
            if color:
                series = [(name, ys[0], grp) for name, grp in _groups(rows, color)]
            else:
                series = [(y, y, rows) for y in ys[:MAX_SERIES]]
            cats: list[str] = []
            for _, _, grp in series:
                for r in grp:
                    c = str(r.get(x))
                    if c not in cats:
                        cats.append(c)
            if len(cats) > MAX_CATEGORIES and mark in ("bar", "histogram"):
                notes.append(f"The first {MAX_CATEGORIES} of {len(cats)} categories are shown.")
                cats = cats[:MAX_CATEGORIES]
            pos = {c: k for k, c in enumerate(cats)}
            width = 0.8 / max(len(series), 1) if mark in ("bar", "histogram") else 0
            for k, (name, y, grp) in enumerate(series):
                pts = sorted((pos[str(r.get(x))], _num(r.get(y))) for r in grp if str(r.get(x)) in pos and _num(r.get(y)) is not None)
                px, py = [p[0] for p in pts], [p[1] for p in pts]
                if mark in ("bar", "histogram"):
                    ax.bar([p - 0.4 + width * (k + 0.5) for p in px], py, width=width * 0.95, label=name, color=PALETTE[k % 7])
                else:
                    ax.plot(px, py, label=name, color=PALETTE[k % 7], linewidth=1.5)
                    if mark == "area":
                        ax.fill_between(px, py, alpha=0.2, color=PALETTE[k % 7])
            step = max(1, len(cats) // 12)
            ax.set_xticks(range(0, len(cats), step))
            ax.set_xticklabels([c[:18] for c in cats[::step]], rotation=30 if len(cats) > 6 else 0, ha="right" if len(cats) > 6 else "center")
            ax.set_xlabel(x)
            ax.set_ylabel(ys[0] if len(ys) == 1 or color else "value")
        handles, labels = ax.get_legend_handles_labels()
        if len(handles) > 1 and mark != "pie":
            ax.legend(frameon=False, fontsize=8)
        if chart.get("title"):
            ax.set_title(chart["title"], fontsize=10, loc="left")
        fig.tight_layout()
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, format="png")
        return path, notes
    finally:
        plt.close(fig)
