"""Report exports (implementation_plan.md §20): the rendered Markdown as HTML (charts embedded, prints to PDF) or Word.

Both walk markdown-it's tokens, so built-in and plugin templates export the same way. Raw HTML in a template is not
passed through, and images load only from the report's own folder.
"""

from __future__ import annotations

import base64
import html
from pathlib import Path

from markdown_it import MarkdownIt
from markdown_it.token import Token


def _parser() -> MarkdownIt:
    return MarkdownIt("commonmark", {"html": False}).enable("table")


def _local(folder: Path, src: str) -> Path | None:
    f = (folder / src).resolve()
    return f if folder.resolve() in f.parents and f.is_file() else None


CSS = """
:root { color-scheme: light; }
body { font: 15px/1.6 Georgia, 'Times New Roman', serif; color: #1f1d1a; max-width: 820px; margin: 40px auto; padding: 0 24px; background: #fff; }
h1, h2, h3 { font-weight: 600; line-height: 1.25; }
h1 { font-size: 26px; margin: 0 0 6px; }
h2 { font-size: 19px; margin: 32px 0 8px; padding-bottom: 4px; border-bottom: 1px solid #ddd8cf; }
h3 { font-size: 16px; margin: 22px 0 6px; }
p, li { margin: 6px 0; }
table { border-collapse: collapse; margin: 10px 0 16px; font: 12.5px/1.4 system-ui, sans-serif; font-variant-numeric: tabular-nums; }
th, td { border: 1px solid #ddd8cf; padding: 4px 8px; text-align: left; vertical-align: top; }
th { background: #f5f2ec; font-weight: 600; }
code { font: 12.5px ui-monospace, Consolas, monospace; background: #f5f2ec; padding: 1px 4px; border-radius: 3px; }
pre { background: #f5f2ec; padding: 10px 12px; overflow-x: auto; border-radius: 4px; }
pre code { background: none; padding: 0; }
img { max-width: 100%; height: auto; }
blockquote { margin: 8px 0; padding: 2px 14px; border-left: 3px solid #ddd8cf; color: #57534c; }
hr { border: 0; border-top: 1px solid #ddd8cf; margin: 24px 0; }
@media print { body { margin: 0; max-width: none; } h2 { break-after: avoid; } img, table { break-inside: avoid; } }
"""


# The page needs nothing but its own styles and embedded charts, wherever it is opened.
CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"


def to_html(markdown: str, folder: Path, title: str) -> str:
    md = _parser()
    tokens = md.parse(markdown)
    for tok in tokens:
        for child in tok.children or []:
            if child.type == "image":
                f = _local(folder, child.attrGet("src") or "")
                child.attrSet("src", f"data:image/png;base64,{base64.b64encode(f.read_bytes()).decode()}" if f else "")
    body = md.renderer.render(tokens, md.options, {})
    return (f"<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<meta http-equiv=\"Content-Security-Policy\" content=\"{CSP}\"><title>{html.escape(title)}</title><style>{CSS}</style></head><body>\n{body}</body></html>\n")


# ─── Word ───

def to_docx(markdown: str, folder: Path, out: Path, title: str) -> Path:
    from docx import Document
    from docx.shared import Inches, Pt

    doc = Document()
    doc.core_properties.title = title
    doc.styles["Normal"].font.size = Pt(10.5)
    tokens = _parser().parse(markdown)
    i, lists = 0, []                        # stack of "bullet" | "ordered"
    while i < len(tokens):
        t = tokens[i]
        if t.type == "heading_open":
            level = int(t.tag[1])
            p = doc.add_heading(level=min(level, 4) if level > 1 else 0)
            _inline(p, tokens[i + 1], folder, Inches)
            i += 3
            continue
        if t.type in ("bullet_list_open", "ordered_list_open"):
            lists.append("bullet" if t.type == "bullet_list_open" else "ordered")
        elif t.type in ("bullet_list_close", "ordered_list_close"):
            lists.pop()
        elif t.type == "paragraph_open":
            style = None
            if lists:
                style = "List Bullet" if lists[-1] == "bullet" else "List Number"
                if len(lists) > 1:
                    style += " 2"
            p = doc.add_paragraph(style=style)
            _inline(p, tokens[i + 1], folder, Inches)
            i += 3
            continue
        elif t.type in ("fence", "code_block"):
            p = doc.add_paragraph()
            run = p.add_run(t.content.rstrip("\n"))
            run.font.name = "Consolas"
            run.font.size = Pt(9)
        elif t.type == "hr":
            doc.add_paragraph("")
        elif t.type == "table_open":
            i = _table(doc, tokens, i, folder, Inches)
            continue
        i += 1
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


def _inline(p, tok: Token, folder: Path, Inches) -> None:
    bold = italic = False
    link = None
    for c in tok.children or []:
        if c.type == "strong_open":
            bold = True
        elif c.type == "strong_close":
            bold = False
        elif c.type == "em_open":
            italic = True
        elif c.type == "em_close":
            italic = False
        elif c.type == "link_open":
            link = c.attrGet("href")
        elif c.type == "link_close":
            if link and link.startswith(("http://", "https://")):
                p.add_run(f" ({link})")
            link = None
        elif c.type in ("text", "code_inline"):
            run = p.add_run(c.content)
            run.bold, run.italic = bold, italic
            if c.type == "code_inline":
                run.font.name = "Consolas"
        elif c.type in ("softbreak",):
            p.add_run(" ")
        elif c.type == "hardbreak":
            p.add_run().add_break()
        elif c.type == "image":
            f = _local(folder, c.attrGet("src") or "")
            if f:
                p.add_run().add_picture(str(f), width=Inches(6.2))


def _table(doc, tokens: list[Token], i: int, folder: Path, Inches) -> int:
    rows: list[list[Token]] = []
    header_rows = 0
    in_head = False
    while tokens[i].type != "table_close":
        t = tokens[i]
        if t.type == "thead_open":
            in_head = True
        elif t.type == "thead_close":
            in_head = False
        elif t.type == "tr_open":
            rows.append([])
            header_rows += in_head
        elif t.type == "inline":
            rows[-1].append(t)
        i += 1
    if rows:
        ncols = max(len(r) for r in rows)
        table = doc.add_table(rows=len(rows), cols=ncols)
        table.style = "Table Grid"
        for r, cells in enumerate(rows):
            for c, tok in enumerate(cells):
                para = table.cell(r, c).paragraphs[0]
                _inline(para, tok, folder, Inches)
                if r < header_rows:
                    for run in para.runs:
                        run.bold = True
        doc.add_paragraph("")
    return i + 1
