"""One-off codemod (2026-10-04, docs/DESIGN.md), second pass: shape and type.

- borderRadius numbers -> the radius scale (3 px tags, 4 px controls, 6 px panels); 50% and 0 stay
- fontWeight 700/800/900 -> 600 (the type scale stops at 600)
- font sizes below 11 px -> 11 px, 11-11.5 px -> 12 px (legibility at a 13 px base)
- backdropFilter / WebkitBackdropFilter entries removed (no glass)

Usage: python scripts/tokenize_shape.py [--dry]   (from apps/desktop)
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
SKIP = {"styles.ts", "theme.ts"}


def radius(m: re.Match) -> str:
    v = float(m.group(2))
    if v == 0:
        return m.group(0)
    tok = "var(--radius-tag)" if v <= 3 else "var(--radius-control)" if v <= 6 else "var(--radius-panel)"
    return f"{m.group(1)}'{tok}'"


def font_size(m: re.Match) -> str:
    v = float(m.group(2))
    new = 11 if v < 11 else 12 if v < 12 else v
    return f"{m.group(1)}{new:g}"


RULES = [
    (re.compile(r"(borderRadius:\s*)(\d+(?:\.\d+)?)\b(?!%)"), radius),
    (re.compile(r"(fontWeight:\s*)(?:700|800|900)\b"), lambda m: f"{m.group(1)}600"),
    (re.compile(r"(fontSize:\s*(?:\w+\s*\?\s*\d+(?:\.\d+)?\s*:\s*)?)(\d+(?:\.\d+)?)\b(?!px)"), font_size),
    (re.compile(r",?\s*(?:Webkit)?[bB]ackdropFilter:\s*'[^']*'"), lambda m: ""),
]


def main() -> None:
    dry = "--dry" in sys.argv
    total = 0
    for f in sorted(SRC.rglob("*.tsx")):
        if f.name in SKIP:
            continue
        s = f.read_text(encoding="utf-8")
        n = 0
        for rx, fn in RULES:
            s, k = rx.subn(fn, s)
            n += k
        if n:
            total += n
            print(f"{n:4}  {f.relative_to(SRC)}")
            if not dry:
                f.write_text(s, encoding="utf-8")
    print(f"{total} replacements{' (dry run)' if dry else ''}")


if __name__ == "__main__":
    main()
