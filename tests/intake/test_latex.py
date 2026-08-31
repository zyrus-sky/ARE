"""arXiv LaTeX source: in-memory parsing, flattening, and its use for quote verification and prompts."""

from __future__ import annotations

import gzip
import io
import tarfile

import pytest
from test_intake import ARXIV_ID, FakeHttp, full_routes

from services.intake import latex
from services.intake.method_card import Sources, _sources_prompt
from services.intake.resolver import Resolver

MAIN = r"""\documentclass{article}
\usepackage{amsmath}
\begin{document}
\title{SegModel}
\input{sections/intro}
\include{results.tex}
% A comment that must not reach the model
\end{document}
"""
INTRO = r"We present \textbf{SegModel}, which segments 12 organs~\cite{ref1} in CT (see Fig.~\ref{fig:a})."
RESULTS = r"SegModel reaches a Dice of $0.91$ on 50\% of cases: $\mathcal{L} = \lambda \sum_i x_i$."


def _tar_gz(members: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, text in members.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


EPRINT = _tar_gz({"main.tex": MAIN, "sections/intro.tex": INTRO, "results.tex": RESULTS, "fig.png": "x"})


def test_tex_files_reads_tarball_in_memory():
    files = latex.tex_files(EPRINT)
    assert set(files) == {"main.tex", "sections/intro.tex", "results.tex"}


def test_tex_files_single_gzipped_file_and_pdf():
    assert latex.tex_files(gzip.compress(MAIN.encode())) == {"main.tex": MAIN}
    assert latex.tex_files(b"%PDF-1.7 ...") == {}


def test_tex_files_rejects_decompression_bomb(monkeypatch):
    monkeypatch.setattr(latex, "MAX_DECOMPRESSED", 1000)
    with pytest.raises(ValueError):
        latex.tex_files(gzip.compress(b"0" * 10_000))


def test_flatten_inlines_inputs_and_strips_comments():
    flat = latex.flatten(latex.tex_files(EPRINT))
    assert "which segments 12 organs" in flat and "Dice of $0.91$" in flat
    assert "\\input" not in flat and "A comment" not in flat
    assert "50\\%" in flat  # escaped percent is not a comment


def test_flatten_ignores_cycles_and_missing_files():
    files = {"a.tex": "\\documentclass{x}\\begin{document}A \\input{b} \\input{missing}\\end{document}",
             "b.tex": "B \\input{a}"}
    assert latex.flatten(files).replace(" ", "").startswith("\\documentclass{x}\\begin{document}AB")
    assert latex.flatten({"x.tex": "no document here"}) is None


def test_plain_text_drops_markup_keeps_words_and_maths():
    text = latex.plain_text(latex.flatten(latex.tex_files(EPRINT)))
    assert "cite" not in text and "fig:a" not in text and "textbf" not in text
    assert "SegModel" in text and "0.91" in text and "lambda" not in text


def _latex_bundle():
    routes = full_routes(**{f"https://arxiv.org/e-print/{ARXIV_ID}": EPRINT})
    return Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID)


def test_resolver_fetches_latex_and_keeps_pdf_bytes():
    bundle = _latex_bundle()
    assert bundle.latex_text and "which segments 12 organs" in bundle.latex_text
    assert bundle.pdf_bytes


def test_resolver_without_latex_source_is_fine():
    bundle = Resolver(http=FakeHttp(full_routes())).resolve(ARXIV_ID)
    assert bundle.latex_text is None
    assert not any("LaTeX" in n for n in bundle.report.notes)  # 404 is silent


def test_quotes_verify_against_latex_source():
    src = Sources(_latex_bundle())
    ev = src.locate("paper", "SegModel reaches a Dice of 0.91 on 50% of cases")
    assert ev.verified and ev.loc == "LaTeX source"
    ev = src.locate("paper", r"We present \textbf{SegModel}, which segments 12 organs")
    assert ev.verified
    assert not src.locate("paper", "SegModel reaches a Dice of 0.99 on all cases").verified


def test_prompt_prefers_latex_body():
    prompt, _ = _sources_prompt(_latex_bundle(), None)
    assert "<paper_latex>" in prompt and "<paper page=" not in prompt
    assert "\\usepackage" not in prompt
