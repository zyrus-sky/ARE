"""PDF → per-page text + embedded link URLs (text only; nothing is executed)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PaperText:
    pages: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)

    @property
    def full(self) -> str:
        return "\n".join(self.pages)


def extract_pdf(data: bytes) -> PaperText:
    """Prefer PyMuPDF (better layout + link annotations); fall back to pypdf."""
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(stream=data, filetype="pdf")
        pages, links = [], []
        for page in doc:
            pages.append(page.get_text("text"))
            links.extend(l["uri"] for l in page.get_links() if l.get("uri"))
        return PaperText(pages, list(dict.fromkeys(links)))
    except ImportError:
        pass
    import io

    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages, links = [], []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
        for annot in page.get("/Annots") or []:
            obj = annot.get_object()
            uri = (obj.get("/A") or {}).get("/URI")
            if uri:
                links.append(str(uri))
    return PaperText(pages, list(dict.fromkeys(links)))
