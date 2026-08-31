"""arXiv LaTeX source → one flattened .tex text (exact wording and equations, no OCR).

The e-print is a gzipped tarball, a gzipped single .tex file, or (when no source was uploaded) a
PDF. Archives are read in memory only — nothing is extracted to disk or executed — with caps on
decompressed size, member count and member size.
"""

from __future__ import annotations

import gzip
import io
import posixpath
import re
import tarfile

MAX_DECOMPRESSED = 200 * 1024 * 1024
MAX_TEX_BYTES = 5 * 1024 * 1024
MAX_MEMBERS = 5000
BEGIN_DOCUMENT = "\\begin{document}"
_INPUT_RE = re.compile(r"\\(?:input|include|subfile)\s*\{([^}]+)\}")


def _gunzip(data: bytes) -> bytes:
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
        while chunk := gz.read(1 << 20):
            out.write(chunk)
            if out.tell() > MAX_DECOMPRESSED:
                raise ValueError("e-print expands beyond the size limit")
    return out.getvalue()


def strip_comments(tex: str) -> str:
    return re.sub(r"(?<!\\)%.*", "", tex)


def tex_files(data: bytes) -> dict[str, str]:
    """All .tex members of an arXiv e-print, keyed by normalised path."""
    if data[:4] == b"%PDF":
        return {}
    raw = _gunzip(data) if data[:2] == b"\x1f\x8b" else data
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tar:
            files: dict[str, str] = {}
            for i, m in enumerate(tar):
                if i >= MAX_MEMBERS:
                    break
                if not m.isfile() or not m.name.lower().endswith(".tex") or m.size > MAX_TEX_BYTES:
                    continue
                f = tar.extractfile(m)
                if f is not None:
                    files[posixpath.normpath(m.name.lstrip("./"))] = f.read().decode("utf-8", errors="replace")
            return files
    except tarfile.TarError:
        text = raw.decode("utf-8", errors="replace")
        return {"main.tex": text} if "\\begin{document}" in text or "\\documentclass" in text else {}


def flatten(files: dict[str, str]) -> str | None:
    """Main document with \\input/\\include inlined (depth-limited), comments removed."""
    mains = [p for p, t in files.items() if "\\documentclass" in t and "\\begin{document}" in t]
    if not mains:
        mains = [p for p, t in files.items() if "\\begin{document}" in t]
    if not mains:
        return None
    main = max(mains, key=lambda p: len(files[p]))

    def resolve(ref: str, base: str) -> str | None:
        ref = ref.strip()
        for cand in (ref, ref + ".tex"):
            for path in (posixpath.normpath(posixpath.join(posixpath.dirname(base), cand)), posixpath.normpath(cand)):
                if path in files:
                    return path
        return None

    def inline(path: str, depth: int, seen: set[str]) -> str:
        text = strip_comments(files[path])
        if depth >= 6:
            return text

        def sub(m: re.Match) -> str:
            target = resolve(m.group(1), path)
            if not target or target in seen:
                return ""
            return inline(target, depth + 1, seen | {target})
        return _INPUT_RE.sub(sub, text)

    return inline(main, 0, {main})


_DROP_CMDS = re.compile(r"\\(?:cite[a-z]*|ref|eqref|autoref|cref|Cref|label|url|href|footnotemark)\*?(\[[^\]]*\])*\{[^}]*\}")
_CMD = re.compile(r"\\[A-Za-z]+\*?")


def plain_text(tex: str) -> str:
    """Rough de-LaTeXed text for quote verification: citations/labels dropped, command names removed,
    their arguments and all maths kept (so '\\textbf{SegModel} reaches' matches 'SegModel reaches')."""
    body = tex.split(BEGIN_DOCUMENT, 1)[-1]
    body = _DROP_CMDS.sub("", body)
    body = _CMD.sub(" ", body)
    return re.sub(r"[{}~]", " ", body)
