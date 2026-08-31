"""ARE Qualitative Data Analysis (QDA) Core Data Model.

Implements Task 7.2 per ARE_build_tasklist.md and ARE_architecture_v2.md §7.6:
- Sources: Transcripts, field notes, or audio interview files with timestamps.
- Codes: Semantic tags applied to precise character/time ranges of sources.
- Codebook: Hierarchical tree of categories (open -> axial -> selective).
- Memos: Reflective research notes attached to codes, sources, or canvas nodes.
"""

from __future__ import annotations
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional


@dataclass
class TextSpan:
    start_char: int
    end_char: int
    start_time_s: Optional[float] = None
    end_time_s: Optional[float] = None
    text_snippet: str = ""


@dataclass
class CodeAttachment:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    code_id: str = ""
    source_id: str = ""
    span: TextSpan = field(default_factory=lambda: TextSpan(0, 0))
    created_by: Literal["researcher", "llm_proposed"] = "researcher"
    confidence: float = 1.0


@dataclass
class CodeDefinition:
    id: str
    label: str
    category: str  # e.g., 'open_code', 'axial_theme', 'selective_core'
    description: str
    color_hex: str = "#9b5cf5"
    parent_id: Optional[str] = None


@dataclass
class ResearchMemo:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    title: str = ""
    content: str = ""
    attached_to_id: str = ""
    attached_to_type: Literal["source", "code", "node"] = "source"


class QualitativeCodebook:
    """Manages the evolving qualitative codebook and section-level source annotations."""

    def __init__(self):
        self.codes: dict[str, CodeDefinition] = {}
        self.attachments: list[CodeAttachment] = []
        self.memos: list[ResearchMemo] = []

    def register_code(
        self,
        code_id: str,
        label: str,
        category: str = "open_code",
        description: str = "",
        color_hex: str = "#9b5cf5",
        parent_id: Optional[str] = None,
    ) -> CodeDefinition:
        code = CodeDefinition(
            id=code_id,
            label=label,
            category=category,
            description=description,
            color_hex=color_hex,
            parent_id=parent_id,
        )
        self.codes[code_id] = code
        return code

    def attach_code_to_span(
        self,
        code_id: str,
        source_id: str,
        start_char: int,
        end_char: int,
        text_snippet: str,
        created_by: Literal["researcher", "llm_proposed"] = "researcher",
    ) -> CodeAttachment:
        """Applies a code to a specific section/span within a source transcript."""
        if code_id not in self.codes:
            raise KeyError(f"Code '{code_id}' must be registered before attachment.")

        attachment = CodeAttachment(
            code_id=code_id,
            source_id=source_id,
            span=TextSpan(start_char=start_char, end_char=end_char, text_snippet=text_snippet),
            created_by=created_by,
        )
        self.attachments.append(attachment)
        return attachment

    def add_memo(self, title: str, content: str, attached_to_id: str, attached_to_type: str = "source") -> ResearchMemo:
        memo = ResearchMemo(
            title=title,
            content=content,
            attached_to_id=attached_to_id,
            attached_to_type=attached_to_type,  # type: ignore
        )
        self.memos.append(memo)
        return memo

    def get_source_codes(self, source_id: str) -> list[dict[str, Any]]:
        """Returns all code annotations for a given transcript source."""
        results = []
        for att in self.attachments:
            if att.source_id == source_id:
                code_def = self.codes.get(att.code_id)
                results.append({
                    "attachment_id": att.id,
                    "code_id": att.code_id,
                    "label": code_def.label if code_def else att.code_id,
                    "snippet": att.span.text_snippet,
                    "start": att.span.start_char,
                    "end": att.span.end_char,
                    "created_by": att.created_by,
                })
        return results
