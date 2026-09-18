"""One-off codemod (2026-10-04, docs/DESIGN.md): replace hard-coded colours in the frontend with design tokens.

The meaning of a colour depends on the CSS property it sets: white at 50% opacity is secondary text in `color`, a
faint fill in `background` and a hairline in `border`. Each literal is mapped by its property (found on the same line
for literals inside ternaries); `${x}66`-style hex-alpha suffixes become color-mix(); card shadows are dropped and only
large floating shadows are kept as --shadow-float. Category palettes (flowApi.ts) are set by hand.

Usage: python scripts/tokenize_colors.py [--dry]   (from apps/desktop)
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
SKIP = {"flowApi.ts", "styles.ts", "theme.ts"}

SEMANTIC = {
    "var(--success)": ["#34d399", "#6ee7b7", "#86efac", "#10b981", "#a3e635", "#22c55e", "#4ade80", "#059669"],
    "var(--warning)": ["#fbbf24", "#fcd34d", "#f59e0b", "#fb923c", "#f97316", "#eab308", "#facc15"],
    "var(--danger)": ["#fca5a5", "#f87171", "#ef4444", "#dc2626", "#f43f5e", "#e11d48", "#fb7185"],
    "var(--accent)": ["#38bdf8", "#7dd3fc", "#60a5fa", "#93c5fd", "#3b82f6", "#22d3ee", "#3b93f7", "#2563eb", "#06b6d4", "#1a3f6b", "#6366f1", "#ea580c"],
    "var(--text-2)": ["#a78bfa", "#c4b5fd", "#c084fc", "#e879f9", "#9b5cf5", "#8b5cf6", "#cbd5e1"],
    "var(--viz-5)": ["#f472b6", "#ec4899"],
    "var(--text)": ["#fff", "#ffffff", "#f1f5f9", "#e2e8f0", "#f8fafc"],
    "var(--text-3)": ["#94a3b8", "#64748b"],
    "var(--bg)": ["#07090e", "#080810", "#05070c", "#0a0a0f", "#04060c", "#060912", "#0a0c12", "#090a0f", "#090b10", "#021810", "#060913"],
    "var(--surface)": ["#0b0f19", "#0d1220", "#0b1020", "#0f172a", "#12121c", "#111520", "#0d1017", "#1e2538", "#111827"],
    "var(--success-soft)": ["#064e3b"],
    "var(--danger-soft)": ["#7f1d1d"],
}
HEX = {h: tok for tok, hs in SEMANTIC.items() for h in hs}
SOFT = {"var(--success)": "var(--success-soft)", "var(--warning)": "var(--warning-soft)", "var(--danger)": "var(--danger-soft)",
        "var(--accent)": "var(--accent-soft)"}
# coloured rgba bases -> semantic token
RGB = {
    (34, 211, 238): "var(--accent)", (59, 147, 247): "var(--accent)", (56, 189, 248): "var(--accent)", (96, 165, 250): "var(--accent)",
    (59, 130, 246): "var(--accent)", (252, 211, 77): "var(--warning)", (234, 179, 8): "var(--warning)", (251, 191, 36): "var(--warning)",
    (127, 29, 29): "var(--danger)", (248, 113, 113): "var(--danger)", (239, 68, 68): "var(--danger)", (52, 211, 153): "var(--success)",
    (16, 185, 129): "var(--success)", (245, 158, 11): "var(--warning)", (99, 102, 241): "var(--accent)",
    (196, 181, 253): "var(--accent)", (234, 88, 12): "var(--accent)", (167, 139, 250): "var(--text-2)", (148, 163, 184): "var(--line-control)",
}
DARK_BASES = {(15, 23, 42), (8, 8, 24), (7, 9, 14), (18, 18, 28), (15, 17, 26), (18, 18, 26), (13, 16, 23), (15, 16, 24), (12, 12, 20),
              (10, 12, 18), (11, 15, 25), (9, 12, 22), (8, 8, 16), (10, 10, 15)}

TEXT = {"color", "fill", "caretColor", "stopColor"}
BG = {"background", "backgroundColor"}
BORDER = {"border", "borderTop", "borderBottom", "borderLeft", "borderRight", "borderColor", "outline"}
COLOR_RE = re.compile(r"#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b|rgba?\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*(?:,\s*[0-9.]+\s*)?\)")


def mix(token: str, pct: int) -> str:
    return f"color-mix(in srgb, {token} {pct}%, transparent)"


def map_color(c: str, kind: str) -> str | None:
    c0 = c.replace(" ", "").lower()
    if c0.startswith("#"):
        if len(c0) == 9:                                    # #rrggbbaa
            base = HEX.get(c0[:7])
            return mix(base, round(int(c0[7:], 16) / 255 * 100)) if base else None
        tok = HEX.get(c0)
        if tok is None:
            return None
        if kind == "bg" and tok in ("var(--text)",):
            return "var(--surface)"
        if kind == "border" and tok in ("var(--bg)", "var(--surface)"):
            return "var(--line)"
        return tok
    m = re.match(r"rgba?\((\d+),(\d+),(\d+)(?:,([0-9.]+))?\)", c0)
    if not m:
        return None
    rgb = tuple(int(x) for x in m.group(1, 2, 3))
    a = float(m.group(4)) if m.group(4) else 1.0
    if rgb == (255, 255, 255):
        if kind == "bg":
            return "var(--surface)" if a <= 0.035 else "var(--surface-2)" if a <= 0.07 else "var(--surface-3)"
        if kind == "border":
            return "var(--line)" if a <= 0.08 else "var(--line-strong)"
        return "var(--text)" if a >= 0.82 else "var(--text-2)" if a >= 0.58 else "var(--text-3)"
    if rgb == (0, 0, 0):
        return "var(--scrim)" if kind == "bg" else "var(--line)"
    if rgb in DARK_BASES:
        return "var(--surface)" if kind != "border" else "var(--line)"
    tok = RGB.get(rgb)
    if tok is None:
        return None
    if kind == "bg":
        return SOFT.get(tok, mix(tok, 12))
    if kind == "border":
        return mix(tok, 40)
    return tok


def kind_of(prop: str | None) -> str:
    if prop in TEXT:
        return "text"
    if prop in BG:
        return "bg"
    if prop in BORDER:
        return "border"
    return "other"


SHADOW_RE = re.compile(r"(boxShadow\s*:\s*)(['\"`])([^'\"`]*rgba\(\s*0\s*,\s*0\s*,\s*0[^'\"`]*)\2")
HEXALPHA_RE = re.compile(r"\$\{([^{}]+)\}([0-9a-fA-F]{2})(?=[`'\" ])")
KEY_RE = re.compile(r"([A-Za-z]+)\s*:\s*")


def shadow(m: re.Match) -> str:
    blurs = [int(b) for b in re.findall(r"\b\d+px\s+(\d+)px", m.group(3))] or [0]
    return f"{m.group(1)}'{'var(--shadow-float)' if max(blurs) >= 20 else 'none'}'"


def convert(text: str) -> tuple[str, int]:
    n = 0
    text, k = SHADOW_RE.subn(shadow, text)
    n += k
    text, k = HEXALPHA_RE.subn(lambda m: f"color-mix(in srgb, ${{{m.group(1)}}} {round(int(m.group(2), 16) / 255 * 100)}%, transparent)", text)
    n += k
    out_lines = []
    for line in text.split("\n"):
        pieces, last = [], 0
        for m in COLOR_RE.finditer(line):
            before = line[:m.start()]
            keys = list(KEY_RE.finditer(before))
            prop = None
            if keys:
                between = before[keys[-1].end():]
                if not re.search(r"['\"`]\s*,|\}\s*,", between):
                    prop = keys[-1].group(1)
            new = map_color(m.group(0), kind_of(prop))
            if new is None:
                continue
            pieces.append(line[last:m.start()] + new)
            last = m.end()
            n += 1
        out_lines.append("".join(pieces) + line[last:])
    return "\n".join(out_lines), n


def main() -> None:
    dry = "--dry" in sys.argv
    total = 0
    for f in sorted(SRC.rglob("*.ts*")):
        if f.suffix not in (".ts", ".tsx") or f.name.endswith(".d.ts") or f.name in SKIP:
            continue
        before = f.read_text(encoding="utf-8")
        after, n = convert(before)
        if n:
            total += n
            print(f"{n:4}  {f.relative_to(SRC)}")
            if not dry:
                f.write_text(after, encoding="utf-8")
    print(f"{total} replacements{' (dry run)' if dry else ''}")


if __name__ == "__main__":
    main()
