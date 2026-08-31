"""S2 Understand: build a Method Card where every value is backed by a verified quote.

Two layers:
  * static — entry points, CLI parameters, framework, GPU memory: read straight from the
    repo scan / README with file:line evidence (always available, no LLM);
  * extracted — task, modality, input/output contracts, reported metrics, training data,
    limitations: proposed by an LLM, then each quote is checked verbatim against the source
    text. A value with no verified quote is demoted to ``unverified_value`` (plan §4 G12).
"""

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any, get_args

from pydantic import ValidationError

from services.common.are_types import (
    EntryPoint, Evidence, Evidenced, HardwareNeeds, MethodCard, MetricClaim, PaperMeta, ParamSpec, PortContract,
)
from services.common.are_types.data import DataTypeName
from services.intake import latex
from services.intake.llm import ExtractionError, Extractor
from services.intake.repo_scan import SIDE_DIR_RE
from services.intake.resolver import TRAINING_RE, VRAM_RE, ResolvedBundle

log = logging.getLogger(__name__)

MIN_QUOTE_CHARS = 15
MAX_ENTRY_POINTS = 8
MAX_CODE_FILE_CHARS = 20_000
MAX_CLAUDE_SOURCE_CHARS = 600_000

# ─── quote verification ──────────────────────────────────────────────────────

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—−"), "-")
_QUOTES = {ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"'}


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").translate(_DASHES).translate(_QUOTES)
    t = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", t)  # re-join words hyphenated across PDF line breaks
    return re.sub(r"\s+", " ", t).strip().lower()


def compact(text: str) -> str:
    """Letters and digits only: tolerant of PDF hyphenation, spacing and punctuation differences."""
    return re.sub(r"[^0-9a-z]+", "", normalize(text))


class Sources:
    """Normalised source texts that quotes are verified against."""

    def __init__(self, bundle: ResolvedBundle):
        self.pages = [compact(p) for p in (bundle.paper_text.pages if bundle.paper_text else [])]
        self.all_pages = "".join(self.pages)
        paper = bundle.report.paper
        self.abstract = compact(paper.abstract or "") if paper else ""
        self.latex = compact(latex.plain_text(bundle.latex_text)) if bundle.latex_text else ""
        self.readme_name = (bundle.scan.readme_path if bundle.scan else None) or "README.md"
        self.readme = compact(bundle.scan.readme_text if bundle.scan else "")
        self.code = {p: t for p, t in bundle.repo_texts.items() if p != self.readme_name}
        self.code_norm = {p: compact(t) for p, t in self.code.items()}

    def locate(self, source: str, quote: str) -> Evidence:
        q = compact(quote)
        ev = Evidence(source=source if source in ("paper", "readme", "code") else "paper", loc="", quote=quote.strip())
        if len(normalize(quote)) < MIN_QUOTE_CHARS or len(q) < 10:
            ev.loc = "quote too short to verify"
            return ev
        if source == "paper":
            for i, page in enumerate(self.pages, 1):
                if q in page:
                    ev.loc, ev.verified = f"p.{i}", True
                    return ev
            if q in self.all_pages:
                ev.loc, ev.verified = "spans pages", True
            elif q in self.abstract:
                ev.loc, ev.verified = "abstract", True
            elif self.latex and (q in self.latex or compact(latex.plain_text(quote)) in self.latex):
                ev.loc, ev.verified = "LaTeX source", True
            else:
                ev.loc = "not found in paper text"
        elif source == "readme":
            ev.verified = q in self.readme
            ev.loc = self.readme_name if ev.verified else "not found in README"
        else:
            for path, text in self.code_norm.items():
                if q in text:
                    raw = self.code[path]
                    first = quote.strip().splitlines()[0][:60]
                    line = next((i for i, l in enumerate(raw.splitlines(), 1) if first and first in l), None)
                    ev.loc, ev.verified = (f"{path}:{line}" if line else path), True
                    return ev
            ev.loc = "not found in fetched code"
        return ev


def evidenced(value: Any, evidence: list[Evidence], *, deterministic: bool = False) -> Evidenced:
    verified = [e for e in evidence if e.verified]
    if value in (None, [], "", {}):
        return Evidenced(evidence=evidence)
    if not verified:
        return Evidenced(evidence=evidence, confidence="unknown", unverified_value=value)
    conf = "high" if deterministic or len(verified) >= 2 else "medium"
    return Evidenced(value=value, evidence=evidence, confidence=conf)


# ─── static layer ────────────────────────────────────────────────────────────

def static_card(bundle: ResolvedBundle) -> MethodCard:
    paper = bundle.report.paper or PaperMeta(title=bundle.report.query)
    card = MethodCard(paper=paper, extractor="static")
    scan = bundle.scan
    if not scan:
        return card

    entries = scan.entry_points[:MAX_ENTRY_POINTS]
    if entries:
        card.entry_points = evidenced([e for e, _ in entries], [ev for _, ev in entries], deterministic=True)
        primary = next((e for e, _ in entries if e.kind == "cli" and not SIDE_DIR_RE.search(e.path)), entries[0][0])
        params = [p for p in scan.params if p.path == primary.path] or [
            p for p in scan.params if re.search(r"infer|predict|demo", p.path, re.I) and not SIDE_DIR_RE.search(p.path)
        ]
        seen: dict[str, Any] = {}
        for p in params:
            seen.setdefault(p.spec.name, p)
        if seen:
            card.params = evidenced([p.spec for p in seen.values()], [p.evidence for p in seen.values()], deterministic=True)

    # Inference hardware: only README statements count; paper GPU figures usually describe training.
    hw_ev: list[Evidence] = []
    if scan.framework_evidence:
        hw_ev.append(scan.framework_evidence)
    readme_vram: float | None = None
    for i, line in enumerate((scan.readme_text or "").splitlines(), 1):
        if (m := VRAM_RE.search(line)) and not TRAINING_RE.search(line):
            readme_vram = float(m.group(1) or m.group(2))
            hw_ev.append(Evidence(source="readme", loc=f"{scan.readme_path}:{i}", quote=line.strip(), verified=True))
            break
    compute = bundle.report.compute
    if compute.gpu_likely is not None or readme_vram:
        notes = [f"framework: {compute.framework}"] if compute.framework else []
        if compute.est_vram_gb and not readme_vram:
            notes.append(f"paper mentions {compute.est_vram_gb:g} GB GPUs (likely training hardware)")
        card.hardware = evidenced(
            HardwareNeeds(gpu_required=compute.gpu_likely, min_vram_gb=readme_vram, notes="; ".join(notes) or None),
            hw_ev, deterministic=True,
        )
    return card


# ─── LLM layer ───────────────────────────────────────────────────────────────

_QUOTE = {
    "type": "object",
    "properties": {"source": {"type": "string", "enum": ["paper", "readme", "code"]}, "quote": {"type": "string"}},
    "required": ["source", "quote"],
    "additionalProperties": False,
}


def _nullable(schema: dict) -> dict:
    return {"anyOf": [schema, {"type": "null"}]}


def _field(value_schema: dict) -> dict:
    return {
        "type": "object",
        "properties": {"value": _nullable(value_schema), "quotes": {"type": "array", "items": _QUOTE}},
        "required": ["value", "quotes"],
        "additionalProperties": False,
    }


_STR = {"type": "string"}
_PORT = {
    "type": "object",
    "properties": {
        "name": _STR,
        "type": _nullable({"type": "string", "enum": list(get_args(DataTypeName))}),
        "format": _nullable(_STR),
        "constraints": {"type": "array", "items": {
            "type": "object", "properties": {"key": _STR, "value": _STR},
            "required": ["key", "value"], "additionalProperties": False}},
        "preprocessing": {"type": "array", "items": _STR},
    },
    "required": ["name", "type", "format", "constraints", "preprocessing"],
    "additionalProperties": False,
}
_METRIC = {
    "type": "object",
    "properties": {"name": _STR, "value": _STR, "dataset": _nullable(_STR), "reference": _nullable(_STR)},
    "required": ["name", "value", "dataset", "reference"],
    "additionalProperties": False,
}
_HARDWARE = {
    "type": "object",
    "properties": {"gpu_required": _nullable({"type": "boolean"}), "min_vram_gb": _nullable({"type": "number"}), "notes": _nullable(_STR)},
    "required": ["gpu_required", "min_vram_gb", "notes"],
    "additionalProperties": False,
}
_PARAM_DOC = {
    "type": "object",
    "properties": {"name": _STR, "doc": _STR},
    "required": ["name", "doc"],
    "additionalProperties": False,
}

CARD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "task": _field(_STR),
        "modality": _field(_STR),
        "inputs": _field({"type": "array", "items": _PORT}),
        "outputs": _field({"type": "array", "items": _PORT}),
        "reported_metrics": _field({"type": "array", "items": _METRIC}),
        "hardware": _field(_HARDWARE),
        "training_data": _field(_STR),
        "limitations": _field({"type": "array", "items": _STR}),
        "param_docs": _field({"type": "array", "items": _PARAM_DOC}),
        "preferred_entry_point": _nullable(_STR),
    },
    "required": ["task", "modality", "inputs", "outputs", "reported_metrics", "hardware",
                 "training_data", "limitations", "param_docs", "preferred_entry_point"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You extract a Method Card: a precise description of what a research method needs as input and produces as output, so software can run it on new data.

Rules:
- Use only the sources provided. If a field is not stated in them, set its value to null (or an empty list) and give no quotes.
- Every non-null value needs at least one supporting quote copied verbatim from a source: exact words, 15-300 characters, no paraphrase, no ellipses. Quotes are checked mechanically and unverifiable values are discarded.
- Mark each quote's source: "paper", "readme" or "code". Text in <paper_latex> is the paper's LaTeX source: its source is "paper"; quote the prose and numbers, avoiding LaTeX commands where you can.
- inputs/outputs describe running the released model or tool (inference), not training. Use the data type that fits best: Volume (3D medical scans), Raster (georeferenced satellite/aerial imagery), Image2D (ordinary images, microscopy), LabelMap (segmentation masks), Detections (boxes/points), Table, TimeSeries, Sequence (DNA/protein strings), Structure (3D molecular structures), Audio, Document, Geometry, EntityRef.
- constraints capture what the input must look like: file format, voxel spacing or resolution, orientation, spectral bands and their order, intensity units or normalisation, value ranges, patch/tile size. preprocessing lists steps the user must apply before calling the model.
- reported_metrics are headline numbers the paper reports for its own method, with the dataset and the table or figure they come from.
- hardware is what inference needs; do not report training hardware as an inference requirement.
- param_docs explains the listed command-line parameters in plain language, using the sources.
- preferred_entry_point is the path of the listed entry point to use for inference, or null."""


def _sources_prompt(bundle: ResolvedBundle, max_chars: int | None) -> tuple[str, bool]:
    parts: list[str] = []
    paper = bundle.report.paper
    if paper:
        parts.append(f"<metadata>\ntitle: {paper.title}\nauthors: {', '.join(paper.authors[:12])}\n"
                     f"year: {paper.year}\nabstract: {paper.abstract or ''}\n</metadata>")
    if bundle.latex_text:  # exact wording, tables and equations; preferred over PDF-extracted text
        body = bundle.latex_text.split(latex.BEGIN_DOCUMENT, 1)[-1].strip()
        parts.append(f"<paper_latex>\n{body}\n</paper_latex>")
    elif bundle.paper_text:
        parts.extend(f'<paper page="{i}">\n{p}\n</paper>' for i, p in enumerate(bundle.paper_text.pages, 1))
    scan = bundle.scan
    if scan and scan.readme_text:
        parts.append(f'<readme path="{scan.readme_path}">\n{scan.readme_text}\n</readme>')
    if scan:
        entry_paths = [e.path for e, _ in scan.entry_points[:MAX_ENTRY_POINTS]]
        listed = "\n".join(f"- {e.path} ({e.kind}{': ' + e.symbol if e.symbol else ''})" for e, _ in scan.entry_points[:MAX_ENTRY_POINTS])
        params = ", ".join(dict.fromkeys(p.spec.name for p in scan.params))[:2000]
        parts.append(f"<repo_scan>\nframework: {scan.framework}\nenvironment files: {', '.join(scan.env_files)}\n"
                     f"entry points:\n{listed}\ncommand-line parameters: {params}\n</repo_scan>")
        for path in entry_paths:
            text = bundle.repo_texts.get(path)
            if text and path.endswith(".py"):
                parts.append(f'<code path="{path}">\n{text[:MAX_CODE_FILE_CHARS]}\n</code>')
    text = "\n\n".join(parts)
    limit = max_chars if max_chars is not None else MAX_CLAUDE_SOURCE_CHARS
    return (text[:limit], True) if len(text) > limit else (text, False)


def _to_port(d: dict) -> PortContract:
    return PortContract(
        name=d.get("name") or "input", type=d.get("type"), format=d.get("format"),
        constraints={c["key"]: c["value"] for c in d.get("constraints") or [] if c.get("key")},
        preprocessing=list(d.get("preprocessing") or []),
    )


def apply_extraction(card: MethodCard, raw: dict[str, Any], src: Sources) -> MethodCard:
    def ev(field: dict | None) -> list[Evidence]:
        return [src.locate(q.get("source", "paper"), q.get("quote", "")) for q in (field or {}).get("quotes") or []]

    def val(name: str):
        return (raw.get(name) or {}).get("value")

    try:
        card.task = evidenced(val("task"), ev(raw.get("task")))
        card.modality = evidenced(val("modality"), ev(raw.get("modality")))
        card.inputs = evidenced([_to_port(p) for p in val("inputs") or []] or None, ev(raw.get("inputs")))
        card.outputs = evidenced([_to_port(p) for p in val("outputs") or []] or None, ev(raw.get("outputs")))
        card.reported_metrics = evidenced([MetricClaim(**m) for m in val("reported_metrics") or []] or None, ev(raw.get("reported_metrics")))
        card.training_data = evidenced(val("training_data"), ev(raw.get("training_data")))
        card.limitations = evidenced(val("limitations") or None, ev(raw.get("limitations")))
    except (ValidationError, TypeError, KeyError) as e:
        raise ExtractionError(f"Extractor output did not match the Method Card schema: {e}") from e

    # Hardware: keep the static (README/code-backed) value; add the LLM's view only if nothing static exists.
    if card.hardware.value is None and val("hardware"):
        try:
            card.hardware = evidenced(HardwareNeeds(**val("hardware")), ev(raw.get("hardware")))
        except (ValidationError, TypeError):
            pass

    # Parameter docs: only for parameters the code scan actually found, and only if the doc is quote-backed.
    docs_ev = ev(raw.get("param_docs"))
    if card.params.value and val("param_docs") and any(e.verified for e in docs_ev):
        docs = {d["name"].lstrip("-").replace("-", "_"): d["doc"] for d in val("param_docs") if d.get("name")}
        card.params.value = [p if p.doc else p.model_copy(update={"doc": docs.get(p.name)}) for p in card.params.value]
        card.params.evidence.extend(e for e in docs_ev if e.verified)

    preferred = raw.get("preferred_entry_point")
    if preferred and card.entry_points.value:
        eps: list[EntryPoint] = card.entry_points.value
        eps.sort(key=lambda e: e.path != preferred)
    return card


def build_method_card(bundle: ResolvedBundle, extractor: Extractor | None) -> MethodCard:
    card = static_card(bundle)
    if extractor is None:
        card.extractor = "static (no LLM configured: set ANTHROPIC_API_KEY or run a local model)"
        return card
    if not (bundle.paper_text or bundle.latex_text or (bundle.scan and bundle.scan.readme_text)
            or (bundle.report.paper and bundle.report.paper.abstract)):
        card.extractor = "static (no paper text or README to read)"
        return card
    user, truncated = _sources_prompt(bundle, extractor.max_source_chars)
    user += "\n\nFill in the Method Card for this method."
    try:
        if getattr(extractor, "reads_files", False) and bundle.pdf_bytes:
            raw = extractor.extract(SYSTEM_PROMPT, user, CARD_SCHEMA, files={"paper.pdf": bundle.pdf_bytes})
        else:
            raw = extractor.extract(SYSTEM_PROMPT, user, CARD_SCHEMA)
        card = apply_extraction(card, raw, Sources(bundle))
        card.extractor = extractor.name + (" (sources truncated to fit the model)" if truncated else "")
    except ExtractionError as e:
        log.warning("Method Card extraction failed: %s", e)
        card.extractor = f"static ({e})"
    return card
